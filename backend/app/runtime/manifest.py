from hashlib import sha256
from pathlib import PurePosixPath
from uuid import UUID

from pydantic import BaseModel, Field


SAFE_TYPES = {
    ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png",
    ".jpg": "image/jpeg", ".webp": "image/webp", ".wav": "audio/wav", ".json": "application/json",
}
OPENING_PAGE = "opening.html"
PLAY_PAGE = "play.html"
LEGACY_OPENING_PAGE = "start.html"


def safe_type(path):
    file = PurePosixPath(path)
    if (file.is_absolute() or str(file) != path or any(part in (".", "..") for part in file.parts)
            or any(character in path for character in "\\%?#:") or file.suffix not in SAFE_TYPES):
        raise ValueError("Invalid resource path")
    return SAFE_TYPES[file.suffix]


class ManifestFile(BaseModel):
    path: str
    contentType: str
    byteSize: int = Field(ge=0, le=12_000_000)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Manifest(BaseModel):
    schemaVersion: int = 1
    gameId: UUID
    versionId: UUID
    entry: str = "index.html"
    files: list[ManifestFile] = Field(max_length=64)


def pack(storage, game_id, version_id, files):
    prefix = f"games/{game_id}/{version_id}/"
    entry = OPENING_PAGE if OPENING_PAGE in files else (
        LEGACY_OPENING_PAGE if LEGACY_OPENING_PAGE in files else "index.html"
    )
    manifest = Manifest(gameId=game_id, versionId=version_id, entry=entry, files=[
        ManifestFile(path=path, contentType=safe_type(path), byteSize=len(data),
                     sha256=sha256(data).hexdigest())
        for path, data in files.items()
    ])
    for file in manifest.files:
        storage.put(prefix + file.path, files[file.path], file.contentType)
    key = prefix + "manifest.json"
    storage.put(key, manifest.model_dump_json().encode(), "application/json")
    return prefix, key
