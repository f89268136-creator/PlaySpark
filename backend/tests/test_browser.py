from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from io import BytesIO
import os
from pathlib import Path
import re
import socket
from threading import Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from playwright.sync_api import expect, sync_playwright
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema
import uvicorn

from app.agents.inspect import inspect
from app.api.main import create_app
from app.core.config import Settings
from app.db.models import Base
from app.db.session import Database
from app.runtime.main import create_runtime
from app.storage.oss import ObjectMissing
from app.worker.main import claim, execute
from scripts.seed import seed
from test_workflow import ModelStub


class StorageFixture:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, _content_type):
        self.objects[key] = data

    def get(self, key):
        if key not in self.objects:
            raise ObjectMissing(key)
        return self.objects[key]


@contextmanager
def live(app, listener):
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 10
        while not server.started:
            if monotonic() >= deadline:
                raise RuntimeError("Browser test server did not start")
            sleep(0.05)
        yield
    finally:
        server.should_exit = True
        thread.join(8)


@pytest.mark.skipif(not os.getenv("INSPECTION_BROWSER_EXECUTABLE"), reason="Configure an installed Chromium browser")
def test_creator_to_guest_browser_flow(tmp_path, request):
    executable = os.environ["INSPECTION_BROWSER_EXECUTABLE"]
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    assert (dist / "index.html").is_file(), "Build the frontend before running browser acceptance"
    database_url = os.getenv("PLAYSPARK_BROWSER_DB_URL", f"sqlite:///{tmp_path / 'browser.db'}")
    if database_url.startswith("postgresql"):
        admin_database = Database(database_url)
        schema = f"test_{uuid4().hex}"
        with admin_database.engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        database_url = make_url(database_url).update_query_dict(
            {"options": f"-csearch_path={schema}"}
        ).render_as_string(hide_password=False)

        def cleanup():
            with admin_database.engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            admin_database.engine.dispose()

        request.addfinalizer(cleanup)
    database = Database(database_url)
    Base.metadata.create_all(database.engine)
    storage = StorageFixture()
    seed(database, storage)
    with socket.socket() as website, socket.socket() as runtime:
        website.bind(("127.0.0.1", 0))
        runtime.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{website.getsockname()[1]}"
        runtime_origin = f"http://localhost:{runtime.getsockname()[1]}"
        settings = Settings(database_url=database_url, app_origin=origin, runtime_origin=runtime_origin)
        api = create_app(settings, database, storage)
        api.mount("/assets", StaticFiles(directory=dist / "assets"))
        api.add_api_route("/{path:path}", lambda: FileResponse(dist / "index.html"), include_in_schema=False)
        gateway = create_runtime(settings, database, storage)
        with live(api, website), live(gateway, runtime), sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            page = browser.new_page()
            page.goto(origin)
            expect(page.get_by_role("heading", name="发现游戏")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            library = page.get_by_role("region", name="已发布游戏")
            search = page.get_by_role("searchbox", name="搜索游戏")
            expect(library.get_by_role("link")).to_have_count(2)
            page.get_by_role("button", name="解谜", exact=True).click()
            expect(library.get_by_role("link")).to_have_count(1)
            expect(library.get_by_role("heading", name="回声接力")).to_be_visible()
            page.reload()
            expect(page.get_by_role("button", name="解谜", exact=True)).to_have_attribute("aria-pressed", "true")
            search.fill("轨道")
            expect(library.get_by_text("没有找到匹配的游戏")).to_be_visible()
            page.get_by_role("button", name="清除筛选").click()
            expect(library.get_by_role("link")).to_have_count(2)
            assert page.evaluate("document.documentElement.scrollWidth") == 390
            page.set_viewport_size({"width": 1280, "height": 720})
            page.get_by_role("link", name=re.compile("轨道拾星")).last.click()
            expect(page.get_by_role("heading", name="轨道拾星")).to_be_visible()
            expect(page.frame_locator("iframe").locator("canvas")).to_be_visible()
            expect(page.get_by_text("正在启动游戏…")).not_to_be_visible()
            expect(page.get_by_role("alert")).to_have_count(0)

            page.get_by_role("link", name="创作游戏").first.click()
            expect(page.get_by_role("heading", name="登录游念")).to_be_visible()
            page.get_by_role("link", name="还没有账号，去注册").click()
            email = f"demo{os.urandom(4).hex()}@example.com"
            for action in ("注册", "登录"):
                expect(page.get_by_role("heading", name=f"{action}游念")).to_be_visible()
                page.get_by_label("邮箱").fill(email)
                page.get_by_label("密码").fill("local-testing-password")
                page.get_by_role("button", name=action, exact=True).click()
            expect(page.get_by_role("heading", name="创作游戏")).to_be_visible()

            reference = BytesIO()
            Image.new("RGB", (24, 24), "#7655b2").save(reference, format="PNG")
            page.get_by_label("参考图片").set_input_files(
                {"name": "reference.png", "mimeType": "image/png", "buffer": reference.getvalue()}
            )
            expect(page.get_by_text("reference.png")).to_be_visible()
            page.get_by_label("游戏创意").fill("A silent maze with no animation")
            page.get_by_role("button", name="开始生成").click()
            page.wait_for_url(re.compile("jobId="))
            job_id = UUID(parse_qs(urlsplit(page.url).query)["jobId"][0])
            task = None
            deadline = monotonic() + 5
            while task is None and monotonic() < deadline:
                task = claim(database)
                if task is None:
                    sleep(0.05)
            assert task and task[0] == job_id
            with ThreadPoolExecutor(max_workers=1) as worker:
                worker.submit(execute, database, storage, ModelStub(), partial(inspect, executable=executable), *task).result()
            expect(page.get_by_role("button", name="试玩", exact=True)).to_be_visible(timeout=15000)
            snapshots = "**/api/v1/create/jobs/" + str(job_id)
            page.route(snapshots, lambda route: route.fulfill(
                status=503, json={"code": "SERVICE_UNAVAILABLE", "message": "暂时无法读取任务"},
            ), times=1)
            page.reload()
            expect(page.get_by_role("button", name="试玩", exact=True)).to_be_visible(timeout=12000)
            page.get_by_role("button", name="试玩", exact=True).click()
            expect(page.frame_locator("iframe").locator("canvas")).to_be_visible()
            page.get_by_role("button", name="发布", exact=True).click()
            expect(page.get_by_role("link", name="查看已发布游戏 ↗")).to_be_visible()
            page.get_by_role("button", name="退出").click()
            expect(page.get_by_role("link", name="登录")).to_be_visible()
            page.goto(origin)
            page.get_by_role("link", name=re.compile("Neon Maze")).last.click()
            expect(page.get_by_role("heading", name="Neon Maze")).to_be_visible()
            expect(page.frame_locator("iframe").locator("canvas")).to_be_visible()
            expect(page.get_by_text("正在启动游戏…")).not_to_be_visible()
            expect(page.get_by_role("alert")).to_have_count(0)
            browser.close()
