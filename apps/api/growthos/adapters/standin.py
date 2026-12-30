"""Stand-ins for AI pictures and videos in demo organisations.

Simple scenery drawn by code, always marked as a sample where it is shown. The demo never contacts Google.
"""
import io
import math
import random
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from growthos.core import ffmpeg

SKIES = (("#f9a65a", "#fde3b0", "#2c5a52"), ("#6fb1e0", "#eaf4f4", "#2f6b4f"), ("#3b4a86", "#f2a27e", "#22314f"), ("#8ec7c1", "#fbeec1", "#3d6b45"))


def _rgb(c: str) -> tuple[int, ...]:
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


def scene(seed: str, w: int, h: int) -> Image.Image:
    """A low sun over hills and a row of roofs."""
    r = random.Random(seed)
    top, low, land = map(_rgb, r.choice(SKIES))
    sky = Image.new("RGB", (1, h))
    for y in range(h):
        sky.putpixel((0, y), _mix(top, low, min(1, y / (h * .62))))
    img = sky.resize((w, h))
    sx, sy, sr = w * r.uniform(.25, .75), h * r.uniform(.26, .36), w * .11
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse((sx - sr * 2.6, sy - sr * 2.6, sx + sr * 2.6, sy + sr * 2.6), fill=150)
    img.paste((255, 244, 214), mask=glow.filter(ImageFilter.GaussianBlur(w // 12)))
    d = ImageDraw.Draw(img)
    d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 248, 226))
    for i in range(3):
        base, size, wave, phase = h * (.5 + i * .07), h * (.05 - i * .01), w / r.uniform(3, 6), r.uniform(0, 6)
        line = [(x, base + math.sin(x / wave + phase) * size) for x in range(0, w + 8, 8)]
        d.polygon([*line, (w, h), (0, h)], fill=_mix(low, land, .35 + i * .25))
    x, ground, dark = -w * .05, h * .8, _mix(land, (12, 20, 24), .45)
    while x < w:
        bw, bh = w * r.uniform(.17, .27), h * r.uniform(.08, .14)
        d.rectangle((x, ground - bh, x + bw, h), fill=dark)
        d.polygon([(x - w * .015, ground - bh), (x + bw * .5, ground - bh - h * .05), (x + bw + w * .015, ground - bh)], fill=_mix(dark, (0, 0, 0), .25))
        for k in range(2):
            left = x + bw * (.2 + k * .38)
            d.rectangle((left, ground - bh * .62, left + bw * .2, ground - bh * .28), fill=(255, 214, 140) if r.random() < .7 else _mix(dark, low, .3))
        x += bw + w * r.uniform(.01, .05)
    d.rectangle((0, ground, w, h), fill=_mix(dark, (0, 0, 0), .3))
    return img


class SimMedia:
    simulated = True

    def __init__(self, creds: dict[str, Any]) -> None:
        self.c = creds

    def image(self, prompt: str, shape: str) -> bytes:
        a, b = map(int, shape.split(":"))
        buf = io.BytesIO()
        scene(prompt, 1080, 1080 * b // a).save(buf, "JPEG", quality=90)
        return buf.getvalue()

    def video(self, prompt: str, seconds: int) -> bytes:
        """The camera drifts across the scene over a quiet chord."""
        with tempfile.TemporaryDirectory(prefix="growthos-demo-") as tmp:
            still, out = Path(tmp) / "still.png", Path(tmp) / "out.mp4"
            scene(prompt, 900, 1600).save(still, compress_level=1)
            chord = "+".join(f"0.05*sin(2*PI*{f}*t)" for f in (220, 277.18, 329.63))
            ffmpeg.run(["-loop", "1", "-framerate", "30", "-t", str(seconds), "-i", str(still), "-f", "lavfi", "-t", str(seconds), "-i", f"aevalsrc={chord}:s=48000",
                        "-vf", f"crop=720:1280:x='(iw-ow)*t/{seconds}':y='(ih-oh)*(1-t/{seconds})',format=yuv420p", "-af", f"afade=t=in:d=1,afade=t=out:st={seconds - 1}:d=1",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-threads", "2", "-c:a", "aac", "-ac", "2", "-shortest", str(out)])
            return out.read_bytes()
