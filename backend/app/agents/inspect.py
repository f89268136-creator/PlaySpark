from dataclasses import dataclass, field
import os
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from app.runtime.manifest import LEGACY_OPENING_PAGE, OPENING_PAGE, PLAY_PAGE, safe_type


@dataclass
class Inspection:
    images: list[bytes]
    errors: list[str]
    audio_events: list[dict]
    tested_keys: list[str] = field(default_factory=list)


class InspectionUnavailable(Exception):
    """The inspection browser could not complete the playtest."""


def inspect(files, keys, executable=""):
    images, errors = [], []
    audio_events = []
    tested_keys = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=executable or None,
                args=["--disable-background-networking", "--disable-extensions"],
                env={key: value for key, value in os.environ.items()
                     if key.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG"}},
            )
            try:
                context = browser.new_context(service_workers="block", accept_downloads=False,
                                              viewport={"width": 800, "height": 500})

                def route(request):
                    url = urlsplit(request.request.url)
                    path = url.path.removeprefix("/")
                    if url.netloc != "game.test" or path not in files:
                        request.abort()
                        return
                    policy = ("default-src 'none'; script-src http://game.test; style-src 'unsafe-inline'; "
                              "img-src http://game.test; media-src http://game.test; connect-src 'none'; "
                              "form-action 'none'; sandbox allow-scripts")
                    request.fulfill(body=files[path], content_type=safe_type(path),
                                    headers={"Content-Security-Policy": policy})

                context.route("**/*", route)
                page = context.new_page()
                page.add_init_script("""
                    window.playsparkAudioEvents = [];
                    for (const name of ["play", "pause", "volumechange"]) {
                        document.addEventListener(name, event => {
                            const item = event.target;
                            if (!(item instanceof HTMLMediaElement) ||
                                window.playsparkAudioEvents.length >= 30) return;
                            const file = new URL(item.currentSrc || item.src, location.href).pathname;
                            window.playsparkAudioEvents.push({
                                type: name, file, volume: item.muted ? 0 : item.volume,
                                timeMs: Math.round(performance.now())
                            });
                        }, true);
                    }
                """)
                page.on("pageerror", lambda _error: errors.append("JavaScript runtime error"))

                def resource_failed(request):
                    url = urlsplit(request.url)
                    if url.netloc == "game.test" and (
                        request.resource_type in {"document", "script", "media", "font", "stylesheet"}
                        or url.path.startswith("/assets/")
                    ):
                        errors.append("Failed game resource")

                page.on("requestfailed", resource_failed)
                entry, gameplay = "index.html", "index.html"
                if OPENING_PAGE in files:
                    entry, gameplay = OPENING_PAGE, PLAY_PAGE
                elif LEGACY_OPENING_PAGE in files:
                    entry = LEGACY_OPENING_PAGE
                page.goto(f"http://game.test/{entry}", wait_until="load", timeout=8000)
                if entry != gameplay:
                    instructions = page.locator("#playspark-instructions")
                    if not instructions.is_visible() or not instructions.inner_text().strip():
                        raise InspectionUnavailable()
                    page.locator("#playspark-start").click(timeout=4000)
                    page.wait_for_url(f"http://game.test/{gameplay}", wait_until="load", timeout=8000)
                page.wait_for_function(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))",
                    timeout=2500,
                )
                images.append(page.screenshot(timeout=4000, animations="disabled"))
                for key in keys[:5]:
                    try:
                        page.keyboard.press(key, delay=80)
                    except Error as error:
                        if "Unknown key" in str(error):
                            continue
                        raise
                    tested_keys.append(key)
                page.wait_for_timeout(250)
                images.append(page.screenshot(timeout=4000, animations="disabled"))
                audio_events = page.evaluate("window.playsparkAudioEvents || []")
            finally:
                browser.close()
    except (Error, ValueError):
        if not errors:
            raise InspectionUnavailable() from None
    return Inspection(images, errors, audio_events, tested_keys)
