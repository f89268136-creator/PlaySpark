from contextlib import ExitStack
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import configure_preview_logs, log
from app.db.models import Base
from app.db.session import Database
from scripts import preview


def test_preview_shares_oss_storage_between_api_worker_and_gateway(monkeypatch, tmp_path):
    settings = Settings(oss_region="cn-beijing", oss_bucket="test-preview")
    storage = SimpleNamespace(validate_config=lambda: None)
    database = SimpleNamespace(engine=SimpleNamespace(dispose=lambda: None))
    calls = []

    def record(name):
        def use_storage(_settings, db, store):
            assert db is database
            assert store is storage
            calls.append(name)
            return SimpleNamespace(mount=lambda *_: None, get=lambda *_, **_kw: lambda function: function)
        return use_storage

    class ThreadStub:
        def __init__(self, target, args=(), daemon=False):
            self.target = target
            self.args = args

        def start(self):
            if self.target is preview.run_worker:
                db, store, *_ = self.args
                record("worker")(settings, db, store)

        def join(self, timeout):
            pass

    monkeypatch.setattr(preview, "ObjectStorage", lambda supplied: storage if supplied is settings else None)
    monkeypatch.setattr(preview, "Database", lambda url: database if url == settings.database_url else None)
    monkeypatch.setattr(preview, "create_preview_app", lambda _dist, db_settings, db, store:
                        record("api")(db_settings, db, store))
    monkeypatch.setattr(preview, "create_runtime", record("gateway"))
    monkeypatch.setattr(preview, "seed", lambda db, store: record("seed")(settings, db, store))

    monkeypatch.setattr(preview, "Settings", lambda **_kwargs: settings)
    monkeypatch.setattr(preview, "load_dotenv", lambda _path: None)
    monkeypatch.setattr(preview, "command", SimpleNamespace(upgrade=lambda *_: calls.append("migrate")))
    monkeypatch.setattr(preview, "Thread", ThreadStub)
    monkeypatch.setattr(preview, "StaticFiles", lambda **_kwargs: None)
    monkeypatch.setattr(preview, "PROJECT_ROOT", tmp_path)
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").touch()
    monkeypatch.setattr(preview.uvicorn, "run", lambda *_args, **_kwargs: None)

    preview.main()

    assert calls == ["migrate", "seed", "api", "gateway", "worker"]


def test_preview_logs_are_readable_correlated_and_redacted(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "assets").mkdir()
    (dist / "index.html").write_text("<title>PlaySpark</title>", encoding="utf-8")
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'preview.sqlite'}")
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    app = preview.create_preview_app(dist, settings, database, object())
    log_dir = tmp_path / "logs"

    with ExitStack() as stack:
        stack.enter_context(configure_preview_logs(log_dir))
        client = stack.enter_context(TestClient(app, base_url=settings.app_origin))
        assert client.get("/play?code=private-query").status_code == 200
        assert client.get("/assets/missing.js?token=private-asset").status_code == 404
        response = client.post(
            "/api/v1/create/jobs?token=private-api",
            headers={"Origin": settings.app_origin, "Idempotency-Key": "private-header"},
            json={"prompt": "private-prompt"},
        )
        assert response.status_code == 401
        log("worker", "job.step", stage="development", result="started", jobId="demo-job")
        log("runtime", "resource", result="missing", gameId="demo-game")

    frontend = (log_dir / "frontend.log").read_text(encoding="utf-8")
    backend = (log_dir / "backend.log").read_text(encoding="utf-8")
    request_id = response.headers["x-request-id"]
    assert f"requestId={request_id}" in frontend and f"requestId={request_id}" in backend
    assert "前端请求" in frontend and "route=页面" in frontend and "route=静态资源" in frontend
    assert "WARN" in backend and "errorCode=AUTH_REQUIRED" in backend and "durationMs=" in backend
    assert "创作任务步骤" in backend and "游戏资源" in backend
    assert "private-" not in frontend + backend
