"""Run a guest preview with the bundled games and a temporary local database."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from app.api.main import create_app
from app.core.config import Settings
from app.db.models import Base
from app.db.session import Database
from app.runtime.main import create_runtime
from app.storage.oss import ObjectMissing
from scripts.seed import seed


class PreviewStorage:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, _content_type):
        self.objects[key] = data

    def get(self, key):
        if key not in self.objects:
            raise ObjectMissing(key)
        return self.objects[key]


def main():
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("Run npm run build in frontend before starting the preview.")

    with TemporaryDirectory(prefix="playspark-preview-") as directory:
        path = (Path(directory) / "preview.sqlite").as_posix()
        settings = Settings(
            database_url=f"sqlite:///{path}",
            app_origin="http://127.0.0.1:4173",
            runtime_origin="http://localhost:4174",
        )
        database = Database(settings.database_url)
        Base.metadata.create_all(database.engine)
        storage = PreviewStorage()
        seed(database, storage)

        app = create_app(settings, database, storage)
        app.mount("/assets", StaticFiles(directory=dist / "assets"))

        @app.get("/{path:path}", include_in_schema=False)
        def index(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(status_code=404)
            return FileResponse(dist / "index.html")

        gateway = uvicorn.Server(uvicorn.Config(
            create_runtime(settings, database, storage),
            host="127.0.0.1", port=4174, access_log=False,
        ))
        thread = Thread(target=gateway.run, daemon=True)
        thread.start()
        try:
            uvicorn.run(app, host="127.0.0.1", port=4173, access_log=False)
        finally:
            gateway.should_exit = True
            thread.join(timeout=5)
            database.engine.dispose()


if __name__ == "__main__":
    main()
