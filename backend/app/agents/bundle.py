from html import escape
from io import BytesIO
import math
import struct
import wave

from PIL import Image

from app.runtime.manifest import OPENING_PAGE, PLAY_PAGE

OPENING_COVER_PATH = "assets/opening-cover.webp"
CUSTOM_COVER_PATH = "assets/custom-cover.webp"


def wave_bytes(frequency, duration):
    samples = int(16000 * duration)
    data = BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        for sample in range(samples):
            decay = min(sample / 400, (samples - sample) / 1000, 1)
            signal = math.sin(2 * math.pi * frequency * sample / 16000) * decay
            writer.writeframesraw(struct.pack("<h", int(signal * 4500)))
    return data.getvalue()


def cover_webp(frame):
    data = BytesIO()
    with Image.open(BytesIO(frame)) as source:
        image = source.convert("RGBA" if "A" in source.getbands() else "RGB")
        image.thumbnail((1200, 1200))
        image.save(data, format="WEBP", lossless=True)
    return data.getvalue()


BOOTSTRAP = b"""
window.addEventListener("error", function () {
  window.__playsparkFailed = true;
  parent.postMessage({type: "playspark:failed"}, "*");
});
window.addEventListener("unhandledrejection", function () {
  window.__playsparkFailed = true;
  parent.postMessage({type: "playspark:failed"}, "*");
});
"""

READY = b"""
requestAnimationFrame(function () {
  if (!window.__playsparkFailed) parent.postMessage({type: "playspark:ready"}, "*");
});
"""

OPENING_JS = b"""
document.querySelector("#playspark-start").addEventListener("click", function () {
  parent.postMessage({type: "playspark:starting"}, "*");
});
parent.postMessage({type: "playspark:opening"}, "*");
"""


def opening_files(title, instructions):
    title = escape(title)
    instructions = escape(instructions.strip())
    html = f"""<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<script defer src="start.js"></script>
<style>
*{{box-sizing:border-box}}
body{{margin:0;padding:20px;min-height:100vh;display:grid;place-items:center;
background:#101421;color:#e8ecf4;font:16px/1.6 system-ui,sans-serif}}
main{{width:min(100%,560px)}}
h1{{margin:0 0 12px;font-size:clamp(1.3rem,5vw,2rem);overflow-wrap:anywhere}}
h2{{margin:0;font-size:1rem;color:#b6c3d8}}
p{{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 24px}}
a{{display:inline-block;background:#c5fb72;color:#17231b;padding:9px 17px;
border-radius:8px;font-weight:700;text-decoration:none}}
a:focus-visible{{outline:2px solid white;outline-offset:4px}}
</style></head><body>
<main><h1>{title}</h1><h2>玩法提示</h2><p id="playspark-instructions">{instructions}</p>
<a id="playspark-start" href="./{PLAY_PAGE}">开始游戏</a></main>
</body></html>"""
    return {OPENING_PAGE: html.encode(), "start.js": OPENING_JS}


def add_game_help(html: bytes, instructions: str):
    style = b"""<style>
#playspark-game-help{position:absolute;top:8px;right:8px;z-index:10;background:#172131;color:#f4f7ff;
border:1px solid #66758a;border-radius:6px;padding:4px 8px;max-width:min(420px,calc(100% - 36px));
font:13px/1.55 system-ui,sans-serif;box-shadow:0 2px 12px #0b1220}
#playspark-game-help summary{cursor:pointer;font-weight:600}
#playspark-game-help p{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 4px;
max-height:min(45vh,220px);overflow:auto}
</style>"""
    help_panel = (f'<details id="playspark-game-help"><summary>玩法提示</summary>'
                  f'<p>{escape(instructions.strip())}</p></details>').encode()
    if b"</head>" not in html or b"</body>" not in html:
        raise ValueError("Unsupported game entry document")
    return html.replace(b"</head>", style + b"</head>", 1).replace(b"</body>", help_panel + b"</body>", 1)


def build(spec, script, files):
    title = escape(spec.title)
    html = f'''<!doctype html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{margin:0;background:#101421;color:#fff;font:16px system-ui;display:grid;place-items:center;min-height:100vh}}
canvas{{max-width:100%;max-height:100vh;object-fit:contain;touch-action:none}}</style>
<script defer src="bootstrap.js"></script><script defer src="game.js"></script>
<script defer src="ready.js"></script></head><body><canvas width="800" height="500"
aria-label="{title}"></canvas></body></html>'''
    gameplay = add_game_help(html.encode(), spec.instructions)
    return {**files, **opening_files(spec.title, spec.instructions), PLAY_PAGE: gameplay, "bootstrap.js": BOOTSTRAP,
            "game.js": script.encode(), "ready.js": READY}
