from functools import lru_cache
from hashlib import sha256
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response

from app.core.config import Settings
from app.core.logging import log
from app.db.models import GamePublication, GameVersion
from app.db.session import Database
from app.runtime.manifest import Manifest, safe_type
from app.runtime.tickets import permits
from app.storage.oss import ObjectMissing, ObjectStorage, StorageUnavailable


def create_runtime(settings=None, database=None, storage=None):
    settings = settings or Settings()
    database = database or Database(settings.database_url)
    storage = storage or ObjectStorage(settings)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    policy = (f"default-src 'none'; script-src {settings.runtime_origin}; style-src 'unsafe-inline'; "
              f"img-src {settings.runtime_origin}; media-src {settings.runtime_origin}; "
              f"frame-ancestors {settings.app_origin}; connect-src 'none'; base-uri 'none'; "
              "form-action 'none'; sandbox allow-scripts")

    @lru_cache(maxsize=128)
    def version_files(manifest_key, game_id, version_id):
        manifest = Manifest.model_validate_json(storage.get(manifest_key))
        if manifest.versionId != version_id or manifest.gameId != game_id:
            raise ValueError("Unexpected manifest version")
        return {file.path: file for file in manifest.files}

    def get_file(version, path, private, if_none_match=""):
        try:
            mime = safe_type(path)
            record = version_files(version.manifest_key, version.game_id, version.id).get(path)
            if not record or mime != record.contentType:
                raise ValueError("Undeclared artifact")
            key = version.object_prefix + path
            headers = {
                "Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "private, no-store" if private else "no-cache",
            }
            if not private:
                tag = f'"{record.sha256}"'
                headers["ETag"] = tag
                validators = {value.strip().removeprefix("W/") for value in if_none_match.split(",")}
                if tag in validators or "*" in validators:
                    log("runtime", "resource", gameId=version.game_id, versionId=version.id,
                        objectKey=key, result="not_modified")
                    return Response(status_code=304, headers=headers)
            data = storage.get(key)
            if len(data) != record.byteSize or sha256(data).hexdigest() != record.sha256:
                raise ValueError("Invalid artifact integrity")
        except (ValueError, ObjectMissing):
            log("runtime", "resource", gameId=version.game_id, versionId=version.id, result="missing")
            raise HTTPException(404) from None
        except StorageUnavailable:
            log("runtime", "resource", gameId=version.game_id, versionId=version.id, result="unavailable")
            raise HTTPException(503) from None
        log("runtime", "resource", gameId=version.game_id, versionId=version.id, objectKey=key, result="ok")
        return Response(data, media_type=mime, headers=headers)

    @app.get("/public/{game_id}/{version_id}/{path:path}")
    def public(game_id: UUID, version_id: UUID, path: str, request: Request):
        with database.session() as db:
            publication = db.get(GamePublication, game_id)
            if not publication or publication.version_id != version_id:
                raise HTTPException(404)
            version = db.get(GameVersion, version_id)
        return get_file(version, path, False, request.headers.get("if-none-match", ""))

    @app.get("/preview/{ticket}/{version_id}/{path:path}")
    def preview(ticket: str, version_id: UUID, path: str):
        if not permits(settings, ticket, version_id):
            raise HTTPException(404)
        with database.session() as db:
            version = db.get(GameVersion, version_id)
            if not version:
                raise HTTPException(404)
        return get_file(version, path, True)

    return app


app = create_runtime()
