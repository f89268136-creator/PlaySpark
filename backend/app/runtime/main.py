from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from PIL import Image
from sqlalchemy import select

from app.core.config import Settings
from app.core.logging import log
from app.db.models import Game, GamePublication, GameVersion
from app.db.session import Database
from app.runtime.manifest import LEGACY_OPENING_PAGE, OPENING_PAGE, Manifest, safe_type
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
        return manifest.entry, {file.path: file for file in manifest.files}

    def read_verified(key, byte_size, digest):
        data = storage.get(key)
        if len(data) != byte_size or sha256(data).hexdigest() != digest:
            raise ValueError("Invalid artifact integrity")
        return data

    @lru_cache(maxsize=64)
    def card_cover(key, byte_size, digest, media_type):
        original = read_verified(key, byte_size, digest)
        try:
            with Image.open(BytesIO(original)) as source:
                image = source.convert("RGBA" if source.has_transparency_data else "RGB")
                image.thumbnail((640, 400), Image.Resampling.LANCZOS)
                result = BytesIO()
                image.save(result, format="WEBP", quality=82)
                data = result.getvalue()
                if len(data) < len(original):
                    return data, "image/webp", sha256(data).hexdigest()
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
        return original, media_type, digest

    def get_file(version, path, private, if_none_match="", *, thumbnail=False):
        try:
            mime = safe_type(path)
            entry, files = version_files(version.manifest_key, version.game_id, version.id)
            if entry == OPENING_PAGE and entry in files and path in ("index.html", LEGACY_OPENING_PAGE):
                return RedirectResponse(entry, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
            record = files.get(path)
            if not record or mime != record.contentType:
                raise ValueError("Undeclared artifact")
            key = version.object_prefix + path
            data, digest = None, record.sha256
            if thumbnail and path == version.cover_path and mime.startswith("image/"):
                data, mime, digest = card_cover(key, record.byteSize, digest, mime)
            headers = {
                "Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "private, no-store" if private else "no-cache",
            }
            if not private:
                tag = f'"{digest}"'
                headers["ETag"] = tag
                validators = {value.strip().removeprefix("W/") for value in if_none_match.split(",")}
                if tag in validators or "*" in validators:
                    log("runtime", "resource", gameId=version.game_id, versionId=version.id,
                        objectKey=key, result="not_modified")
                    return Response(status_code=304, headers=headers)
            if data is None:
                data = read_verified(key, record.byteSize, record.sha256)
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
            version = db.scalar(
                select(GameVersion).join(GamePublication, GamePublication.version_id == GameVersion.id)
                .join(Game, Game.id == GameVersion.game_id)
                .where(GamePublication.game_id == game_id, GameVersion.id == version_id, Game.deleted_at.is_(None))
            )
            if version is None:
                raise HTTPException(404)
        return get_file(version, path, False, request.headers.get("if-none-match", ""),
                        thumbnail=request.query_params.get("size") == "card")

    @app.get("/preview/{ticket}/{version_id}/{path:path}")
    def preview(ticket: str, version_id: UUID, path: str):
        if not permits(settings, ticket, version_id):
            raise HTTPException(404)
        with database.session() as db:
            version = db.scalar(select(GameVersion).join(Game, Game.id == GameVersion.game_id)
                                .where(GameVersion.id == version_id, Game.deleted_at.is_(None)))
            if not version:
                raise HTTPException(404)
        return get_file(version, path, True)

    return app


app = create_runtime()
