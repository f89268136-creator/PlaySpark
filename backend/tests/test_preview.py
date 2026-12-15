from types import SimpleNamespace

from app.core.config import Settings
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
    monkeypatch.setattr(preview, "create_app", record("api"))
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
