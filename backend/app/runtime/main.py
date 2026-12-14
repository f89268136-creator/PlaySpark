from hashlib import sha256
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response
from pydantic import ValidationError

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

    def get_file(version, path, private):
        try:
            mime = safe_type(path)
            manifest = Manifest.model_validate_json(storage.get(version.manifest_key))
            record = next((file for file in manifest.files if file.path == path), None)
            if not record or manifest.versionId != version.id or manifest.gameId != version.game_id or mime != record.contentType:
                raise ValueError("Undeclared artifact")
            key = version.object_prefix + path
            data = storage.get(key)
            if len(data) != record.byteSize or sha256(data).hexdigest() != record.sha256:
                raise ValueError("Invalid artifact integrity")
        except (ValueError, ObjectMissing, ValidationError):
            log("runtime", "resource", gameId=version.game_id, versionId=version.id, result="missing")
            raise HTTPException(404) from None
        except StorageUnavailable:
            log("runtime", "resource", gameId=version.game_id, versionId=version.id, result="unavailable")
            raise HTTPException(503) from None
        log("runtime", "resource", gameId=version.game_id, versionId=version.id, objectKey=key, result="ok")
        policy = (f"default-src 'none'; script-src {settings.runtime_origin}; style-src 'unsafe-inline'; "
                  f"img-src {settings.runtime_origin}; media-src {settings.runtime_origin}; "
                  f"frame-ancestors {settings.app_origin}; connect-src 'none'; base-uri 'none'; "
                  "form-action 'none'; sandbox allow-scripts")
        return Response(data, media_type=mime, headers={
            "Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, no-store" if private else "no-cache",
        })

    @app.get("/public/{game_id}/{version_id}/{path:path}")
    def public(game_id: UUID, version_id: UUID, path: str):
        with database.session() as db:
            publication = db.get(GamePublication, game_id)
            if not publication or publication.version_id != version_id:
                raise HTTPException(404)
            version = db.get(GameVersion, version_id)
        return get_file(version, path, False)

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
