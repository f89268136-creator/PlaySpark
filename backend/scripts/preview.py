"""Run the local web app and Worker with PostgreSQL and Alibaba Cloud OSS."""

from functools import partial
from pathlib import Path
from threading import Event, Thread
from time import perf_counter

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from app.agents.inspect import inspect
from app.agents.model import Model
from app.api.main import create_app
from app.core.config import Settings
from app.core.logging import configure_preview_logs, log
from app.db.session import Database
from app.runtime.main import create_runtime
from app.storage.oss import ObjectStorage
from app.worker.main import run_worker
from scripts.seed import seed


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def create_preview_app(dist, settings, database, storage):
    app = create_app(settings, database, storage)
    app.mount("/assets", StaticFiles(directory=dist / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    def index(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        return FileResponse(dist / "index.html")

    @app.middleware("http")
    async def web_request(request, call_next):
        started = perf_counter()
        path = request.url.path
        if path.startswith("/assets/"):
            route = "静态资源"
        elif path.startswith("/api/") or path == "/openapi.json":
            route = "接口"
        else:
            route = "页面"
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            log("web", "request", method=request.method, route=route, result=status,
                durationMs=round((perf_counter() - started) * 1000, 1),
                requestId=getattr(request.state, "request_id", None))

    return app


def main():
    dist = PROJECT_ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("Run npm run build in frontend before starting the preview.")

    load_dotenv(PROJECT_ROOT / ".env")
    with configure_preview_logs(PROJECT_ROOT / "logs"):
        run_preview(dist)


def run_preview(dist):
    settings = Settings(app_origin="http://127.0.0.1:4173", runtime_origin="http://localhost:4174")
    storage = ObjectStorage(settings)
    storage.validate_config()
    database = Database(settings.database_url)
    command.upgrade(Config(str(PROJECT_ROOT / "backend" / "alembic.ini")), "head")
    seed(database, storage)

    app = create_preview_app(dist, settings, database, storage)

    gateway = uvicorn.Server(uvicorn.Config(
        create_runtime(settings, database, storage),
        host="127.0.0.1", port=4174, access_log=False,
    ))
    gateway_thread = Thread(target=gateway.run, daemon=True)
    stopped = Event()
    inspect_game = partial(inspect, executable=settings.inspection_browser_executable)
    worker_thread = Thread(
        target=run_worker, args=(database, storage, Model(settings), inspect_game, stopped), daemon=True,
    )
    gateway_thread.start()
    worker_thread.start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=4173, access_log=False)
    finally:
        stopped.set()
        gateway.should_exit = True
        gateway_thread.join(timeout=5)
        worker_thread.join(timeout=5)
        database.engine.dispose()


if __name__ == "__main__":
    main()
