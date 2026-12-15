from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID
import re

from fastapi.testclient import TestClient
import pytest


ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://app.localhost:8080"


@pytest.fixture
def project(tmp_path):
    from app.api.main import create_app
    from app.core.config import Settings
    from app.db.models import Base
    from app.db.session import Database
    from app.runtime.main import create_runtime

    class TestStorage:
        def __init__(self):
            self.objects = {}
            self.reads = []

        def put(self, key, data, content_type):
            self.objects[key] = data

        def get(self, key):
            from app.storage.oss import ObjectMissing

            self.reads.append(key)
            if key not in self.objects:
                raise ObjectMissing(key)
            return self.objects[key]

    settings = Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}")
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    storage = TestStorage()
    return (
        TestClient(create_app(settings, database, storage), base_url=ORIGIN),
        TestClient(create_runtime(settings, database, storage)),
        database,
        storage,
    )


def login(client, email="player@example.com"):
    credentials = {"email": email, "password": "comfortable-password"}
    assert client.post("/api/v1/auth/register", json=credentials, headers={"Origin": ORIGIN}).status_code == 201
    response = client.post("/api/v1/auth/login", json=credentials, headers={"Origin": ORIGIN})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    return response.json()["user"]["id"]


def test_scaffold():
    for path in (".env.example", ".gitignore", "README.md", "compose.yaml", "deploy/Caddyfile",
                 "backend/pyproject.toml", "frontend/package.json"):
        assert (ROOT / path).is_file(), path


def test_openapi_follows_documented_routes(project):
    client, _, _, _ = project
    documented = dict((path, method.lower()) for method, path in re.findall(
        r"^\| `(GET|POST|PUT) (/api/v1/[^`]+)`", (ROOT / "docs/API.md").read_text(encoding="utf-8"), re.M
    ))
    paths = client.get("/openapi.json").json()["paths"]
    assert {path: next(iter(operations)) for path, operations in paths.items()} == documented


def test_guest_and_authentication(project):
    client, _, _, _ = project
    assert client.get("/api/v1/home/games").json() == {"items": []}
    assert client.get("/api/v1/auth/session").json() == {"authenticated": False, "user": None}
    assert client.post("/api/v1/create/jobs", json={"prompt": "cat"}, headers={"Origin": ORIGIN, "Idempotency-Key": "test"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "x@example.test", "password": "bad"}, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    user_id = login(client)
    assert client.get("/api/v1/auth/session").json()["user"]["id"] == user_id
    assert client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_job_owner_and_idempotency(project):
    client, _, _, _ = project
    login(client)
    headers = {"Origin": ORIGIN, "Idempotency-Key": "same-job"}
    request = {"prompt": "Create a game about a flying cat", "imageAssetIds": []}
    first = client.post("/api/v1/create/jobs", json=request, headers=headers)
    assert first.status_code == 202
    assert client.post("/api/v1/create/jobs", json=request, headers=headers).json() == first.json()
    assert client.post("/api/v1/create/jobs", json={"prompt": "A different game"}, headers=headers).status_code == 409
    url = f"/api/v1/create/jobs/{first.json()['jobId']}"
    assert client.get(url).json()["events"][0]["stage"] == "queued"
    login(client, "second@example.com")
    assert client.get(url).status_code == 404


def test_worker_expired_lease_is_recorded(project):
    from datetime import timedelta
    from app.db.models import GenerationJob, now
    from app.worker.main import claim

    client, _, database, _ = project
    login(client)
    job = client.post("/api/v1/create/jobs", json={"prompt": "A maze"},
                      headers={"Origin": ORIGIN, "Idempotency-Key": "lease-job"}).json()
    job_id = UUID(job["jobId"])
    assert claim(database)[0] == job_id
    with database.session.begin() as db:
        db.get(GenerationJob, job_id).lease_expires_at = now() - timedelta(seconds=5)
    assert claim(database) is None
    snapshot = client.get(f"/api/v1/create/jobs/{job_id}").json()
    assert snapshot["status"] == "failed"
    assert snapshot["failure"]["code"] == "WORKER_TIMEOUT"
    assert snapshot["events"][-1]["outcome"] == "failed"


def test_preview_then_public_play(project):
    from app.db.models import GameVersion, GenerationJob
    from app.runtime.manifest import pack

    client, runtime, database, storage = project
    login(client)
    headers = {"Origin": ORIGIN, "Idempotency-Key": "publish-job"}
    response = client.post("/api/v1/create/jobs", json={"prompt": "A maze"}, headers=headers)
    job_id = UUID(response.json()["jobId"])
    with database.session.begin() as db:
        job = db.get(GenerationJob, job_id)
        game_id, version_id = job.game_id, job.planned_version_id
        prefix, key = pack(storage, game_id, version_id, {"index.html": b"Playable sample"})
        job.status = "succeeded"
        db.add(GameVersion(id=version_id, game_id=game_id, job_id=job.id, source_type="generated",
                           title="Maze", description="Find the exit", tags=["maze"], instructions="Arrows",
                           cover_path="index.html", manifest_key=key, object_prefix=prefix))
    play = f"/api/v1/play/games/{game_id}"
    assert client.get(play).status_code == 404
    response = client.post(f"/api/v1/create/games/{game_id}/versions/{version_id}/preview", headers=headers)
    path = urlsplit(response.json()["entryUrl"]).path
    assert runtime.get(path).headers["cache-control"] == "private, no-store"
    publication = f"/api/v1/create/games/{game_id}/publication"
    payload = {"versionId": str(version_id)}
    published = client.put(publication, json=payload, headers=headers).json()
    assert client.put(publication, json=payload, headers=headers).json() == published
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/home/games").json()["items"][0]["title"] == "Maze"
    game = client.get(play).json()
    assert game["versionId"] == str(version_id)
    assert runtime.get(urlsplit(game["entryUrl"]).path).content == b"Playable sample"
    assert runtime.get(f"/public/{game_id}/{version_id}/undeclared.js").status_code == 404


def test_runtime_revalidates_public_assets_without_another_storage_read(project):
    from app.db.models import GamePublication
    from scripts.seed import seed

    client, runtime, database, storage = project
    seed(database, storage)
    game = client.get("/api/v1/home/games").json()["items"][0]
    game_id = UUID(game["gameId"])
    play = client.get(f"/api/v1/play/games/{game_id}").json()
    version_id = play["versionId"]
    prefix = f"games/{game_id}/{version_id}/"
    path = urlsplit(play["entryUrl"]).path
    storage.reads.clear()

    first = runtime.get(path)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-cache"
    stale = runtime.get(path, headers={"If-None-Match": '"previous-version"'})
    assert stale.content == first.content
    assert runtime.get(f"/public/{game_id}/{version_id}/game.js").status_code == 200
    assert storage.reads.count(prefix + "manifest.json") == 1

    storage.reads.clear()
    tag = first.headers["etag"]
    cached = runtime.get(path, headers={"If-None-Match": f'W/{tag}, "older"'})
    assert cached.status_code == 304
    assert cached.headers["etag"] == tag
    assert cached.content == b""
    assert storage.reads == []

    with database.session.begin() as db:
        db.delete(db.get(GamePublication, game_id))
    assert runtime.get(path, headers={"If-None-Match": tag}).status_code == 404
    assert storage.reads == []
