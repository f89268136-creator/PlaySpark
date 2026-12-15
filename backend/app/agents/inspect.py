from dataclasses import dataclass
import os
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from app.runtime.manifest import safe_type


@dataclass
class Inspection:
    images: list[bytes]
    errors: list[str]
    audio_events: list[dict]


class InspectionUnavailable(Exception):
    """The inspection browser could not be started."""


def inspect(files, keys, executable=""):
    images, errors = [], []
    audio_events = []
    page = None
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
                page.on("response", lambda response: errors.append("Failed game resource") if response.status >= 400 else None)
                page.goto("http://game.test/index.html", wait_until="load", timeout=8000)
                images.append(page.screenshot(timeout=4000, animations="disabled"))
                for key in keys[:5]:
                    page.keyboard.press(key, delay=80)
                page.wait_for_timeout(250)
                images.append(page.screenshot(timeout=4000, animations="disabled"))
                audio_events = page.evaluate("window.playsparkAudioEvents || []")
            finally:
                browser.close()
    except (Error, ValueError):
        if page is None:
            raise InspectionUnavailable() from None
        errors.append("Game browser inspection failed")
    return Inspection(images, errors, audio_events)
