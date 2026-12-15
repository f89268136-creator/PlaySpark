"""Capture opening covers for game versions that still use the legacy cover."""

from functools import partial
from hashlib import sha256
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select, update

from app.agents.bundle import cover_webp
from app.agents.inspect import InspectionUnavailable, inspect
from app.core.config import Settings
from app.core.logging import log
from app.db.models import Game, GameVersion
from app.db.session import Database
from app.runtime.manifest import Manifest, ManifestFile
from app.storage.oss import ObjectStorage, StorageUnavailable


LEGACY_COVER_PATH = "assets/cover.webp"


def capture_cover(version, storage, inspect_game):
    manifest = Manifest.model_validate_json(storage.get(version.manifest_key))
    if (manifest.gameId, manifest.versionId) != (version.game_id, version.id):
        raise ValueError("Manifest belongs to a different version")
    files = {}
    for entry in manifest.files:
        content = storage.get(version.object_prefix + entry.path)
        if len(content) != entry.byteSize or sha256(content).hexdigest() != entry.sha256:
            raise ValueError("Game resource hash did not match the manifest")
        files[entry.path] = content

    sample = inspect_game(files, [])
    if sample.errors or not sample.images:
        raise InspectionUnavailable()
    image = cover_webp(sample.images[0])
    digest = sha256(image).hexdigest()
    path = f"assets/opening-cover-{digest}.webp"
    cover_file = ManifestFile(path=path, contentType="image/webp", byteSize=len(image), sha256=digest)
    updated = manifest.model_copy(update={"files": [*manifest.files, cover_file]})
    metadata = updated.model_dump_json().encode()
    manifest_key = f"{version.object_prefix}manifest-{sha256(metadata).hexdigest()}.json"
    image_key = version.object_prefix + path
    storage.put(image_key, image, cover_file.contentType)
    storage.put(manifest_key, metadata, "application/json")
    if storage.get(image_key) != image or storage.get(manifest_key) != metadata:
        raise StorageUnavailable("Cover write verification failed")
    return path, manifest_key


def refresh_covers(database, storage, inspect_game):
    with database.session() as db:
        versions = db.scalars(
            select(GameVersion).join(Game)
            .where(GameVersion.cover_path == LEGACY_COVER_PATH, Game.deleted_at.is_(None))
        ).all()

    failures = 0
    for version in versions:
        try:
            path, manifest_key = capture_cover(version, storage, inspect_game)
            with database.session.begin() as db:
                db.execute(
                    update(GameVersion)
                    .where(GameVersion.id == version.id, GameVersion.cover_path == LEGACY_COVER_PATH,
                           GameVersion.manifest_key == version.manifest_key)
                    .values(cover_path=path, manifest_key=manifest_key)
                )
            log("initialize", "cover.refresh", versionId=version.id, result="ok")
        except (StorageUnavailable, InspectionUnavailable, ValueError, OSError) as error:
            failures += 1
            log("initialize", "cover.refresh", versionId=version.id, result="failed", reason=type(error).__name__)
    return len(versions), failures


def main():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    settings = Settings()
    database = Database(settings.database_url)
    try:
        total, failures = refresh_covers(database, ObjectStorage(settings),
                                         partial(inspect, executable=settings.inspection_browser_executable))
        if failures:
            raise SystemExit(f"{failures} of {total} legacy covers could not be refreshed")
    finally:
        database.engine.dispose()


if __name__ == "__main__":
    main()
