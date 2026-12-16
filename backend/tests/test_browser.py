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
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema
import uvicorn

from app.agents.bundle import build
from app.agents.inspect import inspect
from app.api.main import create_app
from app.core.config import Settings
from app.db.events import finish_job
from app.db.models import Base, GameVersion, GenerationJob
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


@pytest.mark.skipif(not os.getenv("INSPECTION_BROWSER_EXECUTABLE"), reason="Configure an installed Chromium browser")
def test_inspection_skips_unknown_key_and_waits_for_initial_render():
    from types import SimpleNamespace

    script = """
    const canvas = document.querySelector("canvas");
    const context = canvas.getContext("2d");
    requestAnimationFrame(() => {
        context.fillStyle = "#101421";
        context.fillRect(0, 0, 800, 500);
    });
    addEventListener("keydown", event => {
        if (event.key === "Enter") {
            context.fillStyle = "#87c046";
            context.fillRect(0, 0, 800, 500);
        }
    });
    """
    candidate = build(SimpleNamespace(title="Inspection fixture", instructions="Press Enter"), script, {})
    assert b"Press Enter" in candidate["opening.html"]
    assert b"Press Enter" in candidate["play.html"]
    sample = inspect(candidate, ["not_a_playwright_key", "Enter"], os.environ["INSPECTION_BROWSER_EXECUTABLE"])

    assert sample.errors == []
    assert sample.tested_keys == ["Enter"]
    assert [Image.open(BytesIO(frame)).getpixel((50, 50))[:3] for frame in sample.images] == [
        (16, 20, 33), (135, 192, 70),
    ]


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
    long_description = "驾驶飞船拾取星光，沿着轨道规划路线并绕开迎面而来的碎片。" * 14 + "这是完整简介的最后一句。"
    with database.session.begin() as db:
        orbit = db.scalar(select(GameVersion).where(GameVersion.title == "轨道拾星"))
        orbit.description = long_description
        orbit.tags = ["动作", "太空", "飞行", "收集", "探索"]
    with socket.socket() as website, socket.socket() as runtime:
        website.bind(("127.0.0.1", 0))
        runtime.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{website.getsockname()[1]}"
        runtime_origin = f"http://localhost:{runtime.getsockname()[1]}"
        settings = Settings(database_url=database_url, app_origin=origin, runtime_origin=runtime_origin)
        mailbox = {}
        api = create_app(settings, database, storage, send_email=lambda email, code: mailbox.update({email: code}))
        api.mount("/assets", StaticFiles(directory=dist / "assets"))
        api.add_api_route("/{path:path}", lambda: FileResponse(dist / "index.html"), include_in_schema=False)
        gateway = create_runtime(settings, database, storage)
        with live(api, website), live(gateway, runtime), sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            page = browser.new_page(reduced_motion="reduce")
            page.goto(origin)
            expect(page.get_by_role("heading", name="创造你的游戏世界")).to_be_visible()
            expect(page.get_by_text("把脑海里的世界做成一款能玩的游戏。")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            showcase = page.get_by_role("region", name="精选游戏")
            featured_game = showcase.get_by_role("link")
            first_game_link = featured_game.get_attribute("href")
            first_cover = featured_game.locator("img").get_attribute("src")
            expect(showcase.get_by_role("button", name="开启自动轮播")).to_be_visible()
            previous_slide = showcase.get_by_role("button", name="上一款游戏")
            next_slide = showcase.get_by_role("button", name="下一款游戏")
            cover_box, previous_box, next_box = (node.bounding_box() for node in (showcase, previous_slide, next_slide))
            assert cover_box and previous_box and next_box
            assert previous_box["x"] - cover_box["x"] < 24
            assert cover_box["x"] + cover_box["width"] - next_box["x"] - next_box["width"] < 24
            assert abs(previous_box["y"] - next_box["y"]) < 1
            next_slide.click()
            expect(featured_game).not_to_have_attribute("href", first_game_link)
            expect(featured_game.locator("img")).not_to_have_attribute("src", first_cover)
            previous_slide.click()
            expect(featured_game).to_have_attribute("href", first_game_link)
            library = page.get_by_role("region", name="已发布游戏")
            search = page.get_by_role("searchbox", name="搜索游戏")
            cards = library.locator(".game-card")
            expect(cards).to_have_count(2)
            sizes = """cards => cards.map(card => {
                const { width, height } = card.getBoundingClientRect();
                return [width, height];
            })"""
            first, second = cards.evaluate_all(sizes)
            assert all(abs(a - b) < 1 for a, b in zip(first, second, strict=True))
            orbit_card = cards.filter(has=page.get_by_role("heading", name="轨道拾星"))
            expect(orbit_card.locator("img")).to_be_visible()
            expect(orbit_card.get_by_text("游念示例", exact=True)).to_be_visible()
            expect(orbit_card.get_by_text("动作", exact=True)).to_be_visible()
            expect(orbit_card.locator("time")).to_be_visible()
            assert orbit_card.locator(".game-card-description").evaluate(
                "description => description.scrollHeight > description.clientHeight"
            )
            tag_filters = library.get_by_role("group", name="按标签筛选")
            assert tag_filters.evaluate("el => el.scrollWidth > el.clientWidth")
            assert tag_filters.get_by_role("button").evaluate_all(
                "buttons => new Set(buttons.map(button => button.offsetTop)).size === 1"
            )
            tag_filters.get_by_role("button").last.scroll_into_view_if_needed()
            assert tag_filters.evaluate("el => el.scrollLeft > 0")
            tag_filters.get_by_role("button", name="解谜", exact=True).click()
            expect(cards).to_have_count(1)
            expect(library.get_by_role("heading", name="回声接力")).to_be_visible()
            page.reload()
            expect(page.get_by_role("button", name="解谜", exact=True)).to_have_attribute("aria-pressed", "true")
            search.fill("轨道")
            expect(library.get_by_text("没有找到匹配的游戏")).to_be_visible()
            page.get_by_role("button", name="清除筛选").click()
            expect(cards).to_have_count(2)
            assert page.evaluate("document.documentElement.scrollWidth") == 390
            page.set_viewport_size({"width": 1280, "height": 720})
            first, second = cards.evaluate_all(sizes)
            assert all(abs(a - b) < 1 for a, b in zip(first, second, strict=True))
            page.get_by_role("link", name="查看详情：轨道拾星").click()
            expect(page.get_by_role("heading", name="轨道拾星")).to_be_visible()
            expect(page.locator(".game-detail-copy")).to_contain_text(long_description)
            expect(page.get_by_role("button", name="点赞", exact=True)).to_be_visible()
            page.get_by_role("link", name="开始游玩").click()
            expect(page.get_by_role("heading", name="轨道拾星")).to_be_visible()
            expect(page.get_by_role("button", name="点赞", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="收藏", exact=True)).to_be_visible()
            play_url = page.url
            page.get_by_role("button", name="点赞", exact=True).click()
            expect(page.get_by_role("heading", name="登录游念")).to_be_visible()
            page.go_back()
            expect(page).to_have_url(play_url)
            expect(page.locator(".game-details")).to_contain_text(long_description)
            expect(page.locator(".game-details").get_by_text("探索", exact=True)).to_be_visible()
            game_frame = page.frame_locator("iframe")
            expect(game_frame.get_by_role("heading", name="玩法提示")).to_be_visible()
            expect(game_frame.get_by_text("方向键控制飞船", exact=False)).to_be_visible()
            expect(game_frame.locator("canvas")).to_have_count(0)
            game_frame.get_by_role("link", name="开始游戏", exact=True).click()
            expect(game_frame.locator("canvas")).to_be_visible()
            expect(page.get_by_text("正在启动游戏…")).not_to_be_visible()
            expect(page.get_by_role("alert")).to_have_count(0)
            page.get_by_role("link", name="所有游戏").click()
            expect(page.get_by_role("heading", name="轨道拾星").locator("xpath=ancestor::article")).to_contain_text("1 次游玩")

            page.get_by_role("link", name="创意工坊").first.click()
            expect(page.get_by_role("heading", name="登录游念")).to_be_visible()
            page.get_by_role("link", name="还没有账号，去注册").click()
            email = f"demo{os.urandom(4).hex()}@example.com"
            for action in ("注册", "登录"):
                expect(page.get_by_role("heading", name=f"{action}游念")).to_be_visible()
                page.get_by_label("邮箱", exact=True).fill(email)
                page.get_by_label("密码").fill("local-testing-password")
                if action == "注册":
                    with page.expect_response(f"{origin}/api/v1/auth/email/verification") as sent:
                        page.get_by_role("button", name="发送验证码").click()
                    assert sent.value.status == 202
                    page.get_by_label("邮箱验证码").fill(mailbox[email])
                else:
                    expect(page.get_by_label("邮箱验证码")).to_have_count(0)
                page.get_by_role("button", name=action, exact=True).click()
            expect(page.get_by_role("heading", name="设置用户名")).to_be_visible()
            page.get_by_label("用户名").fill("星空创作者")
            page.get_by_role("button", name="保存用户名").click()
            expect(page.get_by_role("heading", name="创意工坊")).to_be_visible()
            page.get_by_role("link", name="发现", exact=True).click()
            orbit_card.get_by_role("button", name="点赞", exact=True).click()
            expect(orbit_card.get_by_role("button", name="已点赞")).to_have_attribute("aria-pressed", "true")
            orbit_card.get_by_role("link", name="游玩 轨道拾星", exact=True).click()
            expect(page.get_by_role("button", name="已点赞")).to_have_attribute("aria-pressed", "true")
            page.get_by_role("button", name="收藏", exact=True).click()
            expect(page.get_by_role("button", name="已收藏")).to_have_attribute("aria-pressed", "true")
            page.reload()
            expect(page.get_by_role("button", name="已收藏")).to_have_attribute("aria-pressed", "true")
            page.get_by_role("link", name="所有游戏").click()
            page.get_by_role("button", name="我的收藏").click()
            expect(page.get_by_role("region", name="已发布游戏").locator(".game-card")).to_have_count(1)
            expect(page.get_by_role("heading", name="轨道拾星")).to_be_visible()
            page.get_by_role("navigation", name="主导航").get_by_role("link", name="创意工坊").click()
            library = page.get_by_role("region", name="我的作品")
            expect(library.get_by_text("暂无作品")).to_be_visible()
            creator_usage = page.get_by_role("region", name="资源与成本")
            expect(creator_usage).to_contain_text("0 / 10")
            expect(creator_usage).to_contain_text("0 MiB / 256 MiB")

            reference = BytesIO()
            Image.new("RGB", (24, 24), "#7655b2").save(reference, format="PNG")
            pending_uploads = []

            def release_uploads(route):
                pending_uploads.append(route)
                if len(pending_uploads) == 2:
                    pending_uploads[1].fulfill(status=503, json={"message": "资源暂时无法上传"})
                    pending_uploads[0].continue_()

            page.route("**/api/v1/create/assets/images", release_uploads, times=2)
            page.get_by_label("参考图片").set_input_files([
                {"name": "reference.png", "mimeType": "image/png", "buffer": reference.getvalue()},
                {"name": "second.png", "mimeType": "image/png", "buffer": reference.getvalue()},
            ])
            resources = page.get_by_role("region", name="已上传资源")
            expect(resources.get_by_role("img", name="reference.png")).to_be_visible()
            expect(resources.get_by_role("img", name="reference.png")).to_have_js_property("naturalWidth", 24)
            expect(page.get_by_role("alert")).to_contain_text("second.png")
            cover_image = BytesIO()
            Image.new("RGB", (32, 20), "#de451c").save(cover_image, format="PNG")
            page.get_by_label("封面图片").set_input_files(
                {"name": "creator-cover.png", "mimeType": "image/png", "buffer": cover_image.getvalue()}
            )
            expect(resources.get_by_role("img", name="creator-cover.png")).to_be_visible()
            expect(resources.get_by_role("img", name="creator-cover.png")).to_have_js_property("naturalWidth", 32)
            page.get_by_label("游戏创意").fill("A silent maze with no animation")
            page.get_by_role("button", name="开始生成").click()
            page.wait_for_url(re.compile("jobId="))
            job_id = UUID(parse_qs(urlsplit(page.url).query)["jobId"][0])
            progress = page.get_by_role("region", name="生成进度")
            expect(progress.get_by_role("status")).to_contain_text("排队中")
            expect(progress.get_by_role("status")).to_contain_text("等待开始")
            task = None
            deadline = monotonic() + 5
            while task is None and monotonic() < deadline:
                task = claim(database)
                if task is None:
                    sleep(0.05)
            assert task and task[0] == job_id
            page.get_by_role("link", name="发现", exact=True).click()
            page.get_by_role("navigation", name="主导航").get_by_role("link", name="创意工坊").click()
            expect(library.get_by_text("制作中")).to_be_visible()
            library.get_by_role("link", name="A silent maze with no animation").click()
            page.wait_for_url(re.compile(f"jobId={job_id}"))
            expect(progress.get_by_role("status")).to_contain_text("制作中")
            expect(progress.get_by_role("status")).to_contain_text("输入审核")
            agent_records = progress.get_by_text("Agent 执行记录", exact=True)
            expect(progress.get_by_text("任务已提交", exact=True)).to_be_hidden()
            agent_records.click()
            expect(progress.get_by_text("任务已提交", exact=True)).to_be_visible()
            with ThreadPoolExecutor(max_workers=1) as worker:
                worker.submit(execute, database, storage, ModelStub(), partial(inspect, executable=executable), *task).result()
            expect(page.get_by_role("button", name="试玩", exact=True)).to_be_visible(timeout=15000)
            expect(progress.get_by_role("status")).to_contain_text("已完成")
            expect(progress.get_by_role("status")).to_contain_text("游戏包就绪")
            expect(progress.get_by_text("游戏已就绪", exact=True)).to_be_visible()
            expect(creator_usage).to_contain_text("1 / 10")
            expect(progress.get_by_text("本次任务用量")).to_be_visible()
            progress.get_by_label("按 Agent 筛选").select_option("development")
            expect(progress.locator(".timeline li")).to_have_count(2)
            expect(progress.locator(".timeline")).to_contain_text("ms")
            expect(progress.get_by_text("任务已提交", exact=True)).to_be_hidden()
            progress.get_by_label("按 Agent 筛选").select_option("")
            snapshots = "**/api/v1/create/jobs/" + str(job_id)
            page.route(snapshots, lambda route: route.fulfill(
                status=503, json={"code": "SERVICE_UNAVAILABLE", "message": "暂时无法读取任务"},
            ), times=1)
            page.reload()
            expect(page.get_by_role("button", name="试玩", exact=True)).to_be_visible(timeout=12000)
            page.get_by_role("button", name="试玩", exact=True).click()
            expect(game_frame.get_by_role("heading", name="玩法提示")).to_be_visible()
            expect(game_frame.get_by_text("Press Enter", exact=True)).to_be_visible()
            expect(game_frame.locator("canvas")).to_have_count(0)
            game_frame.get_by_role("link", name="开始游戏", exact=True).click()
            expect(game_frame.locator("canvas")).to_be_visible()
            publish_button = page.get_by_role("button", name="发布", exact=True)
            publish_button.scroll_into_view_if_needed()
            publish_button.click()
            expect(page.get_by_role("link", name="查看已发布游戏 ↗")).to_be_visible()
            feed = page.request.get(f"{origin}/api/v1/home/games").json()["items"]
            published = next(item for item in feed if item["title"] == "Neon Maze")
            play = page.request.get(f"{origin}/api/v1/play/games/{published['gameId']}").json()
            entry_url = play["entryUrl"]
            assert entry_url.endswith("/opening.html")
            for old_path in ("index.html", "start.html"):
                legacy_entry = page.request.get(entry_url.rsplit("/", 1)[0] + f"/{old_path}", max_redirects=0)
                assert legacy_entry.status == 307
                assert legacy_entry.headers["location"] == "opening.html"
            cover_response = page.request.get(published["coverUrl"])
            with Image.open(BytesIO(cover_response.body())) as published_cover:
                assert published_cover.getpixel((0, 0)) == (222, 69, 28)
            expect(library.get_by_text("已发布")).to_be_visible()
            published_url = page.get_by_role("link", name="查看已发布游戏 ↗").get_attribute("href")
            page.get_by_role("button", name="下线游戏").click()
            expect(library.get_by_text("已下线", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="试玩", exact=True)).to_be_visible()
            guest = browser.new_page()
            guest.goto(origin + published_url)
            expect(guest.get_by_role("alert")).to_contain_text("游戏尚未发布或不存在")
            page.get_by_role("button", name="重新发布").click()
            expect(library.get_by_text("已发布")).to_be_visible()
            page.get_by_role("button", name="退出").click()
            expect(page.get_by_role("link", name="登录")).to_be_visible()
            page.get_by_role("navigation", name="主导航").get_by_role("link", name="创意工坊").click()
            page.get_by_label("邮箱").fill(email)
            page.get_by_label("密码").fill("local-testing-password")
            page.get_by_role("button", name="登录", exact=True).click()
            expect(library.get_by_role("link", name="Neon Maze")).to_be_visible()
            library.get_by_role("link", name="Neon Maze").click()
            expect(page.get_by_role("link", name="查看已发布游戏 ↗")).to_be_visible()
            page.get_by_role("button", name="退出").click()
            expect(page.get_by_role("link", name="登录")).to_be_visible()
            page.goto(origin)
            page.get_by_role("region", name="已发布游戏").get_by_role("link", name="游玩 Neon Maze", exact=True).click()
            expect(page.get_by_role("heading", name="Neon Maze")).to_be_visible()
            expect(game_frame.get_by_role("heading", name="玩法提示")).to_be_visible()
            expect(game_frame.get_by_text("Press Enter", exact=True)).to_be_visible()
            expect(game_frame.locator("canvas")).to_have_count(0)
            game_frame.get_by_role("link", name="开始游戏", exact=True).click()
            expect(game_frame.locator("canvas")).to_be_visible()
            help_toggle = game_frame.get_by_text("玩法提示", exact=True)
            expect(help_toggle).to_be_visible()
            help_toggle.click()
            expect(game_frame.get_by_text("Press Enter", exact=True)).to_be_visible()
            expect(page.get_by_text("正在启动游戏…")).not_to_be_visible()
            expect(page.get_by_role("alert")).to_have_count(0)
            page.get_by_role("button", name="重新开始", exact=True).click()
            expect(game_frame.get_by_role("heading", name="玩法提示")).to_be_visible()
            expect(game_frame.locator("canvas")).to_have_count(0)
            page.goto(f"{origin}/create")
            page.get_by_label("邮箱").fill(email)
            page.get_by_label("密码").fill("local-testing-password")
            page.get_by_role("button", name="登录", exact=True).click()
            page.set_viewport_size({"width": 390, "height": 844})
            work = library.get_by_role("listitem").filter(has_text="Neon Maze")
            delete_button = work.get_by_role("button", name="删除作品 Neon Maze")
            expect(delete_button).to_be_visible()
            work_link = work.get_by_role("link").bounding_box()
            delete_box = delete_button.bounding_box()
            assert work_link and delete_box and delete_box["x"] >= work_link["x"] + work_link["width"] - 1
            assert page.evaluate("document.documentElement.scrollWidth") == 390
            page.once("dialog", lambda dialog: dialog.dismiss())
            delete_button.click()
            expect(page).to_have_url(f"{origin}/create")
            expect(library.get_by_role("link", name="Neon Maze")).to_be_visible()
            page.once("dialog", lambda dialog: dialog.accept())
            delete_button.click()
            expect(library.get_by_text("暂无作品")).to_be_visible()
            guest.reload()
            expect(guest.get_by_role("alert")).to_contain_text("游戏尚未发布或不存在")
            for status, stage, code, message, label, step in (
                ("failed", "development", "MODEL_TIMEOUT", "模型生成超时，请重试", "生成失败", "开发"),
                ("rejected", "input_review", "CONTENT_POLICY_VIOLATION",
                 "输入素材或创意违反内容规则，请调整后重新提交", "审核未通过", "输入审核"),
            ):
                page.get_by_label("游戏创意").fill(f"Status fixture {status}")
                with page.expect_response(f"{origin}/api/v1/create/jobs") as submitted:
                    page.get_by_role("button", name="开始生成").click()
                fixture_id = UUID(submitted.value.json()["jobId"])
                page.wait_for_url(re.compile(f"jobId={fixture_id}"))
                with database.session.begin() as db:
                    finish_job(db, db.get(GenerationJob, fixture_id), status, stage, code, message)
                expect(progress.get_by_role("status")).to_contain_text(label)
                expect(progress.get_by_role("status")).to_contain_text(step)
                expect(progress.get_by_role("alert")).to_have_text(message)
                expect(progress.get_by_text("任务已提交", exact=True)).to_be_hidden()
            browser.close()
