from html import escape
from io import BytesIO
import math
import random
import struct
import wave

from PIL import Image, ImageDraw, ImageOps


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


def cover(colors, reference=None):
    image = Image.new("RGB", (900, 560), colors.background)
    if reference:
        with Image.open(BytesIO(reference)) as source:
            image = ImageOps.fit(source.convert("RGB"), image.size)
    else:
        draw = ImageDraw.Draw(image)
        randomizer = random.Random(17)
        for _ in range(95):
            x, y = randomizer.randrange(900), randomizer.randrange(560)
            radius = randomizer.choice([1, 2, 3])
            draw.ellipse((x, y, x + radius, y + radius), fill=colors.accent)
        for index in range(11):
            center_x, center_y = 450, 285
            width, height = 100 + 43 * index, 38 + 22 * index
            draw.ellipse((center_x-width, center_y-height, center_x+width, center_y+height),
                         outline=colors.foreground, width=2)
        draw.ellipse((384, 219, 516, 351), fill=colors.accent, outline=colors.foreground, width=6)
    data = BytesIO()
    image.save(data, format="WEBP", quality=84)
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
    return {**files, "index.html": html.encode(), "bootstrap.js": BOOTSTRAP,
            "game.js": script.encode(), "ready.js": READY}
