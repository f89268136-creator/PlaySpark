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
    mailbox = {}
    app = create_app(settings, database, storage, send_email=lambda email, code: mailbox.update({email: code}))
    app.state.test_mailbox = mailbox
    return (
        TestClient(app, base_url=ORIGIN),
        TestClient(create_runtime(settings, database, storage)),
        database,
        storage,
    )


def login(client, email="player@example.com"):
    credentials = {"email": email, "password": "comfortable-password"}
    headers = {"Origin": ORIGIN}
    assert client.post("/api/v1/auth/email/verification", json={"email": email},
                       headers=headers).status_code == 202
    code = client.app.state.test_mailbox[email]
    assert client.post("/api/v1/auth/register", json={**credentials, "code": code}, headers=headers).status_code == 201
    response = client.post("/api/v1/auth/login", json=credentials, headers={"Origin": ORIGIN})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    return response.json()["user"]["id"]


def test_email_code_required_only_for_registration(project):
    from datetime import timedelta

    from sqlalchemy import select

    from app.api.auth import hasher
    from app.db.models import EmailVerification, User, now

    client, _, database, _ = project
    headers = {"Origin": ORIGIN}
    register = "/api/v1/auth/register"
    send = "/api/v1/auth/email/verification"
    sign_in = "/api/v1/auth/login"
    email = "verified@example.com"
    credentials = {"email": email, "password": "comfortable-password"}
    assert client.post(register, json=credentials, headers=headers).status_code == 422
    assert client.post(send, json={"email": email}, headers=headers).status_code == 202
    assert client.post(send, json={"email": email}, headers=headers).status_code == 429
    code = client.app.state.test_mailbox[email]
    assert client.post(register, json={**credentials, "email": "other@example.com", "code": code},
                       headers=headers).status_code == 422
    wrong = "000000" if code != "000000" else "000001"
    for _ in range(5):
        assert client.post(register, json={**credentials, "code": wrong}, headers=headers).status_code == 422
    assert client.post(register, json={**credentials, "code": code}, headers=headers).status_code == 422
    with database.session.begin() as db:
        challenge = db.get(EmailVerification, email)
        assert challenge.code_hash != code
        challenge.sent_at -= timedelta(seconds=61)
    assert client.post(send, json={"email": email}, headers=headers).status_code == 202
    code = client.app.state.test_mailbox[email]
    with database.session.begin() as db:
        challenge = db.get(EmailVerification, email)
        challenge.expires_at = now() - timedelta(seconds=1)
        challenge.sent_at -= timedelta(seconds=61)
    assert client.post(register, json={**credentials, "code": code}, headers=headers).status_code == 422
    assert client.post(send, json={"email": email}, headers=headers).status_code == 202
    code = client.app.state.test_mailbox[email]
    assert client.post(register, json={**credentials, "code": code}, headers=headers).status_code == 201
    assert client.post(register, json={**credentials, "code": code}, headers=headers).status_code == 409
    assert client.post(sign_in, json=credentials, headers=headers).status_code == 200

    legacy = {**credentials, "email": "legacy@example.com"}
    with database.session.begin() as db:
        db.add(User(email_normalized=legacy["email"], display_name="Legacy", password_hash=hasher.hash(legacy["password"])))
    assert client.post(sign_in, json=legacy, headers=headers).status_code == 200
    with database.session() as db:
        assert db.scalar(select(User).where(User.email_normalized == legacy["email"])).email_verified_at is None
        assert db.scalar(select(User).where(User.email_normalized == email)).email_verified_at is not None
        assert db.get(EmailVerification, email) is None


def test_email_delivery_failure_does_not_activate_a_challenge(project):
    from functools import partial

    from app.api.email_verification import send_smtp_code
    from app.core.config import Settings
    from app.db.models import EmailVerification

    client, _, database, _ = project
    client.app.state.send_verification_email = partial(send_smtp_code, Settings(smtp_host="", smtp_from=""))
    email = "undelivered@example.com"
    response = client.post("/api/v1/auth/email/verification", headers={"Origin": ORIGIN},
                           json={"email": email})
    assert response.status_code == 503
    assert response.json()["code"] == "EMAIL_DELIVERY_UNAVAILABLE"
    with database.session() as db:
        assert db.get(EmailVerification, email) is None


def test_scaffold():
    for path in (".env.example", ".gitignore", "README.md", "compose.yaml", "deploy/Caddyfile",
                 "backend/pyproject.toml", "frontend/package.json"):
        assert (ROOT / path).is_file(), path


def test_openapi_follows_documented_routes(project):
    client, _, _, _ = project
    documented = {(path, method.lower()) for method, path in re.findall(
        r"^\| `(GET|POST|PUT|DELETE) (/api/v1/[^`]+)`", (ROOT / "docs/API.md").read_text(encoding="utf-8"), re.M
    )}
    paths = client.get("/openapi.json").json()["paths"]
    assert {(path, method) for path, operations in paths.items() for method in operations} == documented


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


def test_creator_quotas_and_owned_costs(project, monkeypatch):
    from io import BytesIO

    import httpx
    from PIL import Image

    from app.agents.model import Model
    from app.core.config import Settings
    from app.worker.main import claim, execute

    client, _, database, storage = project
    endpoint = "/api/v1/create"
    assert client.get(f"{endpoint}/usage").status_code == 401
    login(client)
    headers = {"Origin": ORIGIN, "Idempotency-Key": "only-job"}
    image = BytesIO()
    Image.new("RGBA", (1, 1), "blue").save(image, format="PNG")
    png = image.getvalue()
    settings = Settings(creator_daily_job_limit=1, creator_storage_limit_bytes=len(png),
                        model_base_url="https://model.example/v1", model_name="priced-test", model_api_key="test",
                        model_input_price_per_million="2", model_output_price_per_million="8")
    client.app.state.settings = settings
    assert client.post(f"{endpoint}/assets/images", headers=headers, files={"file": ("a.png", png)}).status_code == 201
    blocked_upload = client.post(f"{endpoint}/assets/images", headers=headers, files={"file": ("b.png", png)})
    assert (blocked_upload.status_code, blocked_upload.json()["code"], len(storage.objects)) == (409, "STORAGE_QUOTA_EXCEEDED", 1)
    body = {"prompt": "A maze"}
    first = client.post(f"{endpoint}/jobs", json=body, headers=headers)
    assert first.status_code == 202
    job_id = first.json()["jobId"]
    assert client.post(f"{endpoint}/jobs", json=body, headers=headers).json()["jobId"] == job_id
    blocked_job = client.post(f"{endpoint}/jobs", json=body, headers={**headers, "Idempotency-Key": "new-job"})
    assert (blocked_job.status_code, blocked_job.json()["code"]) == (429, "JOB_QUOTA_EXCEEDED")

    def post(url, **_kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": '{"allowed":false,"reason":"fixture"}'}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 250},
        })

    monkeypatch.setattr(httpx, "post", post)
    execute(database, storage, Model(settings), None, *claim(database))
    job = client.get(f"{endpoint}/jobs/{job_id}").json()
    assert job["status"] == "rejected"
    usage = job["modelUsage"]
    assert (usage["calls"], usage["reportedCalls"], usage["pricedCalls"]) == (1, 1, 1)
    assert (usage["inputTokens"], usage["outputTokens"]) == (1000, 250)
    assert usage["estimatedCosts"] == [{"currency": "CNY", "amount": "0.004"}]
    quota = client.get(f"{endpoint}/usage").json()
    assert quota["dailyJobs"] == {"used": 1, "limit": 1}
    assert quota["storageBytes"] == {"used": len(png), "limit": len(png)}
    assert quota["modelUsage"] == usage
    login(client, "cost-other@example.com")
    assert client.get(f"{endpoint}/jobs/{job_id}").status_code == 404
    assert client.get(f"{endpoint}/usage").json()["modelUsage"]["calls"] == 0


def test_home_details_engagement_and_play_count(project):
    from uuid import uuid4

    from scripts.seed import seed

    client, _, database, storage = project
    seed(database, storage)
    game_id = client.get("/api/v1/home/games").json()["items"][0]["gameId"]
    details = f"/api/v1/home/games/{game_id}"
    play = f"/api/v1/play/games/{game_id}"
    favorites = "/api/v1/home/favorites"
    assert client.get(details).json()["playCount"] == 0
    assert client.get(f"/api/v1/home/games/{uuid4()}").status_code == 404
    assert client.get(favorites).status_code == 401
    headers = {"Origin": ORIGIN}
    assert client.put(f"{details}/like", json={"enabled": True}, headers=headers).status_code == 401

    login(client)
    assert client.put(f"{details}/favorite", json={"enabled": True}, headers={"Origin": "https://example.org"}).status_code == 403
    for _ in range(2):
        assert client.put(f"{details}/like", json={"enabled": True}, headers=headers).status_code == 204
        assert client.put(f"{details}/favorite", json={"enabled": True}, headers=headers).status_code == 204
    detail = client.get(details)
    assert "no-store" in detail.headers["cache-control"]
    assert {key: detail.json()[key] for key in ("likeCount", "liked", "favorited")} == {
        "likeCount": 1, "liked": True, "favorited": True,
    }
    assert [item["gameId"] for item in client.get(favorites).json()["items"]] == [game_id]
    for path in ("/api/v1/home/games", favorites, play):
        result = client.get(path)
        assert "no-store" in result.headers["cache-control"]
        body = result.json()
        card = next(item for item in body["items"] if item["gameId"] == game_id) if "items" in body else body
        assert card["liked"] and card["favorited"]
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert not client.get(details).json()["favorited"]
    assert not client.get(play).json()["liked"]

    version = client.get(play).json()["versionId"]
    event = {"stage": "initialize", "outcome": "succeeded", "versionId": version, "attemptId": str(uuid4())}
    assert client.post(f"{play}/events", json={**event, "outcome": "failed"}, headers=headers).status_code == 204
    assert client.get(details).json()["playCount"] == 0
    for _ in range(2):
        assert client.post(f"{play}/events", json=event, headers=headers).status_code == 204
    assert client.get(details).json()["playCount"] == 1
    assert client.post(f"{play}/events", json={**event, "attemptId": str(uuid4())}, headers=headers).status_code == 204
    assert client.get(details).json()["playCount"] == 2

    login(client, "other@example.com")
    assert not client.get(details).json()["liked"]
    assert client.get(favorites).json()["items"] == []
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.post("/api/v1/auth/login", json={"email": "player@example.com", "password": "comfortable-password"},
                       headers=headers).status_code == 200
    assert client.put(f"{details}/favorite", json={"enabled": False}, headers=headers).status_code == 204
    assert client.put(f"{details}/like", json={"enabled": False}, headers=headers).status_code == 204
    assert client.get(favorites).json()["items"] == []
    assert client.get(details).json()["likeCount"] == 0

    from app.db.models import GamePublication
    from uuid import UUID
    with database.session.begin() as db:
        db.delete(db.get(GamePublication, UUID(game_id)))
    assert client.get(details).status_code == 404
    assert client.put(f"{details}/favorite", json={"enabled": True}, headers=headers).status_code == 404


def test_job_event_exposes_agent_duration_and_error(project):
    from uuid import UUID

    from app.db.events import append_event
    from app.db.models import GenerationJob

    client, _, database, _ = project
    login(client)
    job_id = client.post("/api/v1/create/jobs", json={"prompt": "彩色贪吃蛇"},
                         headers={"Origin": ORIGIN, "Idempotency-Key": "agent-details"}).json()["jobId"]
    with database.session.begin() as db:
        job = db.get(GenerationJob, UUID(job_id))
        append_event(db, job, "quality_review", "failed", "试玩时游戏脚本报错",
                     agent="quality_review", duration=825, error_code="QUALITY_RUNTIME_ERROR")
    event = client.get(f"/api/v1/create/jobs/{job_id}").json()["events"][-1]
    assert (event["agentName"], event["durationMs"], event["errorCode"]) == (
        "quality_review", 825, "QUALITY_RUNTIME_ERROR",
    )


def test_github_oauth_registration_login_and_link(project, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    from app.api import oauth
    from app.core.config import Settings

    client, _, _, _ = project
    start = "/api/v1/auth/oauth/github/start"
    callback = "/api/v1/auth/oauth/github/callback"
    link = "/api/v1/auth/oauth/github/link/start"
    headers = {"Origin": ORIGIN}
    assert client.get("/api/v1/auth/oauth/providers").json() == {"providers": []}
    assert client.get(start, follow_redirects=False).status_code == 404
    client.app.state.settings = Settings(app_origin=ORIGIN, github_oauth_client_id="example",
                                        github_oauth_client_secret="mock")
    assert client.get("/api/v1/auth/oauth/providers").json() == {"providers": ["github"]}
    assert client.post(link, headers=headers).status_code == 401

    def authorize(code="first", *, bind=False):
        if bind:
            started = client.post(link, headers=headers)
            location = started.json()["authorizationUrl"]
        else:
            started = client.get(start, params={"returnTo": "/create"}, follow_redirects=False)
            assert started.status_code == 302
            location = started.headers["location"]
        parsed = urlparse(location)
        parameters = parse_qs(parsed.query)
        assert parsed.netloc == "github.com"
        assert parameters["code_challenge_method"] == ["S256"]
        assert parameters["redirect_uri"] == [ORIGIN + callback]
        params = {"code": code, "state": parameters["state"][0]}
        return client.get(callback, params=params, follow_redirects=False), params

    def identity(_settings, code, verifier, include_email):
        assert len(verifier) >= 43
        if code == "first":
            return "100", "new@example.com" if include_email else None
        return "200", "existing@example.com" if include_email else None

    monkeypatch.setattr(oauth, "github_identity", identity)
    result, params = authorize()
    assert result.status_code == 303 and result.headers["location"] == "/profile/username?returnTo=%2Fcreate"
    first = client.get("/api/v1/auth/session").json()["user"]
    assert first["email"] == "new@example.com"
    replay = client.get(callback, params=params, follow_redirects=False)
    assert replay.headers["location"] == "/login?authError=OAUTH_INVALID_STATE"
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    result, _ = authorize()
    assert result.status_code == 303
    assert client.get("/api/v1/auth/session").json()["user"]["id"] == first["id"]
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    existing = login(client, "existing@example.com")
    result, _ = authorize("existing")
    assert result.headers["location"] == "/login?authError=OAUTH_LINK_REQUIRED"
    result, _ = authorize("existing", bind=True)
    assert result.headers["location"] == "/profile/username?oauthLinked=github"
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    result, _ = authorize("existing")
    assert client.get("/api/v1/auth/session").json()["user"]["id"] == existing


def test_github_oauth_exchange_uses_pkce_and_verified_primary_email(monkeypatch):
    from urllib.parse import parse_qs

    import httpx

    from app.api import oauth
    from app.core.config import Settings

    client_type = httpx.Client
    received = []

    def github(request):
        received.append(request.url.path)
        if request.url.path == "/login/oauth/access_token":
            assert request.url.host == "github.com"
            assert parse_qs(request.content.decode())["code_verifier"] == ["test-verifier"]
            return httpx.Response(200, json={"access_token": "test-token"})
        assert request.headers["authorization"] == "Bearer test-token"
        if request.url.path == "/user":
            return httpx.Response(200, json={"id": 123})
        return httpx.Response(200, json=[
            {"email": "unverified@example.com", "primary": True, "verified": False},
            {"email": "verified@example.com", "primary": True, "verified": True},
        ])

    transport = httpx.MockTransport(github)
    monkeypatch.setattr(oauth.httpx, "Client", lambda **kwargs: client_type(transport=transport, **kwargs))
    settings = Settings(app_origin=ORIGIN, github_oauth_client_id="test-client", github_oauth_client_secret="fixture")
    assert oauth.github_identity(settings, "test-code", "test-verifier", True) == ("123", "verified@example.com")
    assert received == ["/login/oauth/access_token", "/user", "/user/emails"]


def test_username_and_account_survive_new_session_and_app_restart(project):
    from argon2 import PasswordHasher
    from sqlalchemy import select
    from app.api.main import create_app
    from app.db.models import Session, User
    from app.db.session import Database

    client, _, database, storage = project
    route = "/api/v1/auth/profile/username"
    origin = {"Origin": ORIGIN}
    assert client.put(route, json={"username": "松鼠Nova"}, headers=origin).status_code == 401
    owner = login(client)
    renamed = client.put(route, json={"username": " 松鼠Nova "}, headers=origin)
    assert renamed.status_code == 200
    assert renamed.json()["user"]["username"] == "松鼠Nova"
    assert renamed.json()["user"]["displayName"] == "松鼠Nova"
    assert client.post("/api/v1/auth/logout", headers=origin).status_code == 204

    login(client, "second@example.com")
    duplicate = client.put(route, json={"username": "松鼠ＮＯＶＡ"}, headers=origin)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "USERNAME_IN_USE"
    assert client.get("/api/v1/auth/session").json()["user"]["username"] is None

    database_after_restart = Database(database.engine.url)
    try:
        with database_after_restart.session() as db:
            user = db.get(User, UUID(owner))
            assert user.username_normalized == "松鼠nova"
            assert PasswordHasher().verify(user.password_hash, "comfortable-password")
            signed_in = db.scalar(select(Session).where(Session.user_id == user.id))
            assert signed_in.revoked_at is not None
            assert user.last_login_at == signed_in.created_at
        with TestClient(create_app(client.app.state.settings, database_after_restart, storage), base_url=ORIGIN) as reopened:
            authenticated = reopened.post("/api/v1/auth/login", headers=origin, json={
                "email": "player@example.com", "password": "comfortable-password",
            })
            assert authenticated.status_code == 200
            assert authenticated.json()["user"]["id"] == owner
            assert reopened.get("/api/v1/auth/session").json()["user"]["username"] == "松鼠Nova"
    finally:
        database_after_restart.engine.dispose()


def test_creator_library_restores_all_own_jobs_after_sign_in(project):
    from app.db.models import GenerationJob

    client, _, database, _ = project
    library = "/api/v1/create/games"
    origin = {"Origin": ORIGIN}
    assert client.get(library).status_code == 401
    assert client.get("/api/v1/home/games").status_code == 200
    login(client)
    assert client.get(library).json() == {"items": []}
    created = {}
    for status in ("running", "pending", "failed", "rejected"):
        created[status] = client.post("/api/v1/create/jobs", json={"prompt": f"{status} puzzle"},
                                      headers={**origin, "Idempotency-Key": status}).json()["jobId"]
    with database.session.begin() as db:
        for status, job_id in created.items():
            db.get(GenerationJob, UUID(job_id)).status = status
    client.post("/api/v1/auth/logout", headers=origin)

    login(client, "another@example.com")
    assert client.get(library).json() == {"items": []}
    assert client.get(f"/api/v1/create/jobs/{created['running']}").status_code == 404
    assert client.post("/api/v1/auth/login", headers=origin, json={
        "email": "player@example.com", "password": "comfortable-password",
    }).status_code == 200
    response = client.get(library)
    assert response.headers["cache-control"] == "no-store"
    works = response.json()["items"]
    assert [work["status"] for work in works] == list(reversed(created))
    assert all(work["jobId"] == created[work["status"]] and not work["published"] for work in works)
    assert all(work["title"] == f'{work["status"]} puzzle' for work in works)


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


def test_custom_cover_is_owned_and_persisted_without_changing_existing_job_hashes(project):
    from hashlib import sha256
    from io import BytesIO
    from PIL import Image
    from app.db.models import GenerationJob

    client, _, database, _ = project
    login(client)
    image = BytesIO()
    Image.new("RGB", (20, 20), "#123456").save(image, "PNG")
    upload = client.post("/api/v1/create/assets/images", files={"file": ("cover.png", image.getvalue(), "image/png")},
                         headers={"Origin": ORIGIN})
    cover_id = upload.json()["assetId"]
    route = "/api/v1/create/jobs"
    headers = {"Origin": ORIGIN, "Idempotency-Key": "cover"}
    payload = {"prompt": "A maze", "coverAssetId": cover_id}
    job = client.post(route, json=payload, headers=headers)
    assert job.status_code == 202
    with database.session() as db:
        assert db.get(GenerationJob, UUID(job.json()["jobId"])).cover_asset_id == UUID(cover_id)
    assert client.post(route, json={"prompt": "A maze"}, headers=headers).status_code == 409

    old_headers = {"Origin": ORIGIN, "Idempotency-Key": "before-cover"}
    old_job = client.post(route, json={"prompt": "A maze"}, headers=old_headers).json()
    with database.session() as db:
        job = db.get(GenerationJob, UUID(old_job["jobId"]))
        assert job.request_hash == sha256(b'{"prompt":"A maze","imageAssetIds":[]}').hexdigest()
    assert client.post(route, json={"prompt": "A maze", "coverAssetId": None}, headers=old_headers).json() == old_job

    login(client, "other@example.com")
    assert client.post(route, json=payload, headers=headers).status_code == 404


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


def test_worker_heartbeat_renews_the_same_running_lease(project):
    from datetime import timedelta
    from types import SimpleNamespace

    from app.db.models import GenerationJob, as_utc, now
    from app.worker.main import claim, keep_lease_alive

    client, _, database, _ = project
    login(client)
    job = client.post("/api/v1/create/jobs", json={"prompt": "A maze"},
                      headers={"Origin": ORIGIN, "Idempotency-Key": "heartbeat"}).json()
    job_id = UUID(job["jobId"])
    _, token = claim(database)
    old_expiry = now() + timedelta(seconds=10)
    with database.session.begin() as db:
        db.get(GenerationJob, job_id).lease_expires_at = old_expiry

    ticks = iter((False, True))
    keep_lease_alive(database, job_id, token, SimpleNamespace(wait=lambda _: next(ticks)))
    with database.session() as db:
        job = db.get(GenerationJob, job_id)
        assert job.lease_token == token
        assert as_utc(job.lease_expires_at) > old_expiry


def test_preview_then_public_play(project):
    from app.db.models import GameVersion, GenerationJob
    from app.runtime.manifest import pack

    client, runtime, database, storage = project
    login(client)
    headers = {"Origin": ORIGIN, "Idempotency-Key": "publish-job"}
    assert client.put("/api/v1/auth/profile/username", json={"username": "MazeMaker"}, headers=headers).status_code == 200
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
    draft = client.get("/api/v1/create/games").json()["items"][0]
    assert (draft["title"], draft["status"], draft["published"]) == ("Maze", "succeeded", False)
    response = client.post(f"/api/v1/create/games/{game_id}/versions/{version_id}/preview", headers=headers)
    assert response.json()["instructions"] == "Arrows"
    path = urlsplit(response.json()["entryUrl"]).path
    assert runtime.get(path).headers["cache-control"] == "private, no-store"
    publication = f"/api/v1/create/games/{game_id}/publication"
    payload = {"versionId": str(version_id)}
    published = client.put(publication, json=payload, headers=headers).json()
    assert client.put(publication, json=payload, headers=headers).json() == published
    assert client.get("/api/v1/create/games").json()["items"][0]["published"]
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    card = client.get("/api/v1/home/games").json()["items"][0]
    assert (card["title"], card["authorName"]) == ("Maze", "MazeMaker")
    game = client.get(play).json()
    assert game["versionId"] == str(version_id)
    assert runtime.get(urlsplit(game["entryUrl"]).path).content == b"Playable sample"
    assert runtime.get(f"/public/{game_id}/{version_id}/undeclared.js").status_code == 404

    resource = f"/api/v1/create/games/{game_id}"
    public_path = urlsplit(game["entryUrl"]).path
    tag = runtime.get(public_path).headers["etag"]
    assert client.post(resource + "/unpublish", headers=headers).status_code == 401
    assert client.delete(resource, headers=headers).status_code == 401
    login(client, "other@example.com")
    assert client.post(resource + "/unpublish", headers=headers).status_code == 404
    assert client.delete(resource, headers=headers).status_code == 404
    assert client.get(play).status_code == 200
    assert client.post("/api/v1/auth/login", headers=headers, json={
        "email": "player@example.com", "password": "comfortable-password",
    }).status_code == 200

    for _ in range(2):
        assert client.post(resource + "/unpublish", headers=headers).status_code == 204
    offline = client.get("/api/v1/create/games").json()["items"][0]
    assert offline["offline"] and not offline["published"]
    assert client.get("/api/v1/home/games").json()["items"] == []
    assert client.get(play).status_code == 404
    assert runtime.get(public_path, headers={"If-None-Match": tag}).status_code == 404
    assert runtime.get(path).status_code == 200
    assert client.put(publication, json=payload, headers=headers).status_code == 200
    assert runtime.get(public_path).status_code == 200
    assert not client.get("/api/v1/create/games").json()["items"][0]["offline"]

    for _ in range(2):
        assert client.delete(resource, headers=headers).status_code == 204
    assert client.get("/api/v1/create/games").json()["items"] == []
    assert client.get(f"/api/v1/create/jobs/{job_id}").status_code == 404
    assert client.get("/api/v1/home/games").json()["items"] == []
    assert client.get(play).status_code == 404
    assert runtime.get(public_path, headers={"If-None-Match": tag}).status_code == 404
    assert runtime.get(path).status_code == 404
    assert client.put(publication, json=payload, headers=headers).status_code == 404
    assert client.post(f"{resource}/versions/{version_id}/preview", headers=headers).status_code == 404


def test_deleting_pending_and_running_games_clears_worker_lease(project):
    from app.db.models import GenerationJob
    from app.worker.main import LeaseLost, claim, leased

    client, _, database, _ = project
    login(client)
    for status in ("pending", "running"):
        headers = {"Origin": ORIGIN, "Idempotency-Key": status}
        payload = {"prompt": "A maze"}
        request = client.post("/api/v1/create/jobs", json=payload, headers=headers)
        job_id = UUID(request.json()["jobId"])
        if status == "running":
            assert (lease := claim(database))[0] == job_id
        with database.session() as db:
            game_id = db.get(GenerationJob, job_id).game_id
        assert client.delete(f"/api/v1/create/games/{game_id}", headers=headers).status_code == 204
        with database.session() as db:
            job = db.get(GenerationJob, job_id)
            assert job.status == "failed" and job.error_code == "GAME_DELETED"
            assert job.lease_token is None
            if status == "running":
                with pytest.raises(LeaseLost):
                    leased(db, *lease)
        assert claim(database) is None
        assert client.post("/api/v1/create/jobs", json=payload, headers=headers).status_code == 404
        assert client.get("/api/v1/create/games").json()["items"] == []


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


def test_card_cover_is_smaller_and_revalidates_only_while_published(project):
    from io import BytesIO
    from PIL import Image
    from app.db.models import GamePublication, GameVersion
    from app.runtime.manifest import Manifest, pack
    from scripts.seed import seed

    client, runtime, database, storage = project
    seed(database, storage)
    game = client.get("/api/v1/home/games").json()["items"][0]
    game_id = UUID(game["gameId"])
    with database.session.begin() as db:
        version = db.get(GameVersion, db.get(GamePublication, game_id).version_id)
        manifest = Manifest.model_validate_json(storage.get(version.manifest_key))
        files = {item.path: storage.get(version.object_prefix + item.path) for item in manifest.files}
        full = BytesIO()
        Image.effect_noise((800, 500), 38).convert("RGB").save(full, "WEBP", lossless=True)
        files[version.cover_path] = full.getvalue()
        pack(storage, game_id, version.id, files)

    cover_path = urlsplit(game["coverUrl"]).path
    original = runtime.get(cover_path)
    thumbnail = runtime.get(cover_path, params={"size": "card"})
    assert original.content == full.getvalue()
    assert thumbnail.status_code == 200 and thumbnail.headers["content-type"] == "image/webp"
    assert thumbnail.headers["etag"] != original.headers["etag"]
    with Image.open(BytesIO(thumbnail.content)) as image:
        assert image.size == (640, 400)
    assert len(thumbnail.content) < len(original.content)
    storage.reads.clear()
    conditional = {"If-None-Match": thumbnail.headers["etag"]}
    assert runtime.get(cover_path, params={"size": "card"}, headers=conditional).status_code == 304
    assert not storage.reads

    with database.session.begin() as db:
        db.delete(db.get(GamePublication, game_id))
    assert runtime.get(cover_path, params={"size": "card"}, headers=conditional).status_code == 404
    assert not storage.reads
