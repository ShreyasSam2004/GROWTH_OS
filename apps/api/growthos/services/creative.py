"""Finished pictures and short videos, in the business's brand.

The scene comes from the image and video AI (see ai_media), from the owner's own photos, or is drawn here from
simple shapes. The words, name and logo are always drawn here, because models misspell them. Whatever shows
something an AI made says so on the picture itself, for as long as the video runs.
"""
import io
import re
import tempfile
import unicodedata
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError, features
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.core import ffmpeg
from growthos.core.db import org_of
from growthos.core.errors import Invalid
from growthos.core.security import content_hash
from growthos.models import MediaAsset, MediaJob
from growthos.services import ai_media
from growthos.services.common import get_or_404, get_org
from growthos.services.content import Clip, ImageDesign, Scene

ASSETS = Path(__file__).parents[1] / "assets"
POST, SQUARE, REEL = (1080, 1350), (1080, 1080), (1080, 1920)
DEFAULT_PRIMARY, DEFAULT_ACCENT = "#14573f", "#f2b134"
PAPER, DARK, LIGHT = "#f6f5ef", "#13211b", "#ffffff"
VERSION = 2  # part of every fingerprint: raise it when the drawing changes, so new requests are drawn again
MAX_UPLOAD = 12 * 1024 * 1024
LABEL, SAMPLE = "Made with AI", "Sample, not made by AI"
# The same statement in the form Facebook and Instagram read from the file itself (IPTC digital source type).
AI_XMP = (b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
          b'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"/>'
          b'</rdf:RDF></x:xmpmeta><?xpacket end="w"?>')
Image.MAX_IMAGE_PIXELS = 50_000_000


@dataclass(frozen=True)
class Brand:
    name: str
    primary: str = DEFAULT_PRIMARY
    accent: str = DEFAULT_ACCENT
    handle: str = ""  # shown beside the name: a website, phone number or @handle
    logo_id: str = ""


def brand_of(db: Session) -> Brand:
    org = get_org(db)
    b = org.settings.get("brand") or {}
    return Brand(org.name, b.get("primary") or DEFAULT_PRIMARY, b.get("accent") or DEFAULT_ACCENT, b.get("handle") or "", b.get("logo_id") or "")


# ---------------------------------------------------------------- colour and text


def _rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _luminance(c: str) -> float:
    parts = [v / 255 for v in _rgb(c)]
    r, g, b = (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in parts)
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def ink_on(background: str) -> str:
    return LIGHT if contrast(LIGHT, background) >= contrast(DARK, background) else DARK


def _mix(a: str, b: str, share: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(_rgb(a), _rgb(b), strict=True))


@lru_cache(maxsize=128)
def _font(name: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(io.BytesIO((ASSETS / f"{name}.woff2").read_bytes()), size)
    f.set_variation_by_axes([weight])
    return f


def _tamil(ch: str) -> bool:
    return "\u0b80" <= ch <= "\u0bff" or ch in "\u20b9\u200c\u200d"


def _known(ch: str) -> bool:
    return " " <= ch <= "~" or "\u00a0" <= ch <= "\u00ff" or ch in "\u2013\u2014\u2018\u2019\u201c\u201d\u2022\u2026\u20ac\u2122" or _tamil(ch)


def drawable(text: str) -> str:
    """Only characters the bundled fonts have. Emoji and other scripts would come out as empty boxes."""
    out = []
    for ch in unicodedata.normalize("NFC", text):
        if _known(ch):
            out.append(ch)
        elif ch.isspace():
            out.append(" ")
        else:
            out += [c for c in unicodedata.normalize("NFKD", ch) if _known(c)]
    return " ".join("".join(out).split())


def check_words(text: str) -> str:
    clean = drawable(text)
    letters = sum(ch.isalpha() for ch in text)
    if letters and sum(ch.isalpha() for ch in clean) < letters * .8:
        raise Invalid("Pictures can carry English and Tamil words. Write this one in either, and keep other languages for the caption.")
    if any("\u0b80" <= ch <= "\u0bff" for ch in clean) and not features.check("raqm"):
        raise Invalid("This server cannot draw Tamil letters correctly yet. Use English on the picture and Tamil in the caption.")
    return clean


Runs = list[tuple[str, ImageFont.FreeTypeFont]]


def _runs(text: str, face: str, size: int, weight: int) -> Runs:
    """Split by script, because no single bundled font has both Latin and Tamil letters."""
    runs: list[tuple[str, bool]] = []
    for ch in text:
        t = _tamil(ch)
        if runs and (runs[-1][1] == t or ch == " "):
            runs[-1] = (runs[-1][0] + ch, runs[-1][1])
        else:
            runs.append((ch, t))
    return [(s, _font("tamil" if t else face, round(size * .9) if t else size, weight)) for s, t in runs]


def _width(text: str, face: str, size: int, weight: int) -> float:
    return sum(f.getlength(s) for s, f in _runs(text, face, size, weight))


def _wrap(text: str, face: str, size: int, weight: int, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        trial = f"{lines[-1]} {word}" if lines else word
        if lines and _width(trial, face, size, weight) > width:
            lines.append(word)
        elif lines:
            lines[-1] = trial
        else:
            lines.append(word)
    # A single short word on the last line looks like a mistake; bring one down to join it.
    if len(lines) > 1 and " " not in lines[-1] and len(lines[-1]) < 7 and lines[-2].count(" ") > 1:
        head, _, last = lines[-2].rpartition(" ")
        lines[-2:] = [head, f"{last} {lines[-1]}"]
    return lines


@dataclass(frozen=True)
class Block:
    lines: list[str]
    face: str
    size: int
    weight: int
    step: int

    @property
    def height(self) -> int:
        return self.step * len(self.lines)


def _fit(text: str, width: int, height: int, *, face: str = "text", most: int, least: int, weight: int, leading: float = 1.12) -> Block:
    """The largest size at which the text fits the box."""
    size = most
    while True:
        lines = _wrap(text, face, size, weight, width)
        block = Block(lines, face, size, weight, round(size * leading))
        wide = max((_width(x, face, size, weight) for x in lines), default=0)
        if (block.height <= height and wide <= width) or size <= least:
            return block
        size = max(least, size - 4)


def _draw(d: ImageDraw.ImageDraw, block: Block, x: int, y: int, fill: str) -> int:
    for i, line in enumerate(block.lines):
        at, base = float(x), y + i * block.step + round(block.size * .95)
        for s, f in _runs(line, block.face, block.size, block.weight):
            d.text((at, base), s, font=f, fill=fill, anchor="ls")
            at += f.getlength(s)
    return y + block.height


# ---------------------------------------------------------------- pictures


def _signature(img: Image.Image, d: ImageDraw.ImageDraw, brand: Brand, logo: Image.Image | None, x: int, y: int, ink: str, plate: bool) -> None:
    """Logo, name and handle, on one line whose middle is y."""
    if logo:
        mark = ImageOps.contain(logo, (220, 76))
        if plate:  # a logo drawn for white paper may vanish on a dark colour
            d.rounded_rectangle((x - 14, y - 48, x + mark.width + 14, y + 48), 16, fill=LIGHT)
        img.paste(mark, (x, y - mark.height // 2), mark)
        x += mark.width + 38
    name = drawable(brand.name)
    d.text((x, y), name, font=_font("display", 36, 700), fill=ink, anchor="lm")
    x += round(_font("display", 36, 700).getlength(name)) + 26
    handle = drawable(brand.handle)
    if handle and x + _width(handle, "text", 28, 500) < img.width - 72:
        d.text((x, y), handle, font=_font("text", 28, 500), fill=ink, anchor="lm")


def _tick(d: ImageDraw.ImageDraw, x: int, y: int, size: int, fill: str) -> None:
    ink = ink_on(fill)
    d.ellipse((x, y, x + size, y + size), fill=fill)
    d.line([(x + size * .28, y + size * .53), (x + size * .44, y + size * .69), (x + size * .74, y + size * .34)], fill=ink, width=max(4, size // 9), joint="curve")


def draw_picture(design: ImageDesign, brand: Brand, size: tuple[int, int], *, photo: Image.Image | None = None, logo: Image.Image | None = None) -> Image.Image:
    w, h = size
    m = 80
    head, foot = check_words(design.headline), check_words(design.footer)
    points = [p for p in map(check_words, design.points) if p]
    template = design.template
    if not head and template != "photo":
        raise Invalid("Write a headline for the picture")
    if template == "photo" and photo is None:
        raise Invalid("Choose one of your photos for this picture")
    if template == "checklist" and not points:
        template = "statement"
    scale = 2  # drawn large and reduced, so curves are smooth
    background = {"statement": brand.primary, "question": brand.accent, "checklist": PAPER, "photo": brand.primary}[template]
    ink = ink_on(background)
    sign_y = h - 92

    base = Image.new("RGB", (w * scale, h * scale), background)
    s = ImageDraw.Draw(base)
    if template == "statement":  # a sun coming over the corner, and the ground it lights
        r = round(w * .36)
        for grow, share in ((1.42, .10), (1.2, .22), (1.0, 1.0)):
            rr = r * grow
            s.ellipse([scale * v for v in (w - rr * .78, -rr * .78, w + rr * 1.22, rr * 1.22)], fill=_mix(background, brand.accent, share))
    elif template == "question":
        soft = _mix(background, ink, .08)
        s.ellipse([scale * v for v in (w * .42, h * .52, w * 1.42, h * .52 + w)], fill=soft)
    elif template == "checklist":
        s.rectangle([0, 0, w * scale, scale * 28], fill=brand.primary)
        s.rectangle([0, 0, scale * m * 3, scale * 28], fill=brand.accent)
    img = base.resize(size, Image.Resampling.LANCZOS)
    d = ImageDraw.Draw(img)

    if template == "photo":
        assert photo is not None
        panel = _fit(head, w - 2 * m, round(h * .22), face="display", most=92, least=48, weight=750, leading=1.06) if head else None
        note = _fit(foot, w - 2 * m, 80, most=36, least=28, weight=500, leading=1.3) if foot else None
        top = h - 184 - (panel.height + 16 if panel else 0) - (note.height + 20 if note else 0)
        img.paste(ImageOps.fit(photo, (w, top), Image.Resampling.LANCZOS, centering=(.5, .45)), (0, 0))
        d.rectangle((0, top, w, top + 10), fill=brand.accent)
        y = _draw(d, panel, m, top + 48, ink) if panel else top + 20
        if note:
            _draw(d, note, m, y + 18, ink)
    elif template == "checklist":
        title = _fit(head, w - 2 * m, round(h * .26), face="display", most=100, least=50, weight=750, leading=1.06)
        y = _draw(d, title, m, m + 46, brand.primary if contrast(brand.primary, PAPER) >= 4.5 else DARK) + 44
        room = sign_y - 80 - y - (64 if foot else 0)
        most = min(48, max(30, round(room / len(points) * .42)))
        rows = [_fit(p, w - 2 * m - 92, room // len(points), most=most, least=26, weight=550, leading=1.25) for p in points]
        gap = min(52, max(12, (room - sum(max(r.height, 64) for r in rows)) // max(1, len(rows))))
        for row in rows:
            tall = max(row.height, 64)
            _tick(d, m, y + (min(tall, row.step + 14) - 60) // 2, 60, brand.primary)
            _draw(d, row, m + 92, y + max(0, (64 - row.height) // 2), DARK)
            y += tall + gap
        if foot:
            _draw(d, _fit(foot, w - 2 * m, 56, most=32, least=24, weight=600), m, sign_y - 112, DARK)
    else:
        top = round(h * (.36 if template == "statement" else .17))
        note = _fit(foot, w - 2 * m, 130, most=42, least=28, weight=500, leading=1.3) if foot else None
        room = sign_y - 100 - top - (note.height + 40 if note else 0)
        title = _fit(head, w - 2 * m, room, face="display", most=140, least=52, weight=750, leading=1.04)
        y = top if template == "question" else sign_y - 100 - (note.height + 40 if note else 0) - title.height
        y = _draw(d, title, m, y, ink)
        if note:
            _draw(d, note, m, y + 36, ink)
    if template != "photo":
        d.line((m, sign_y - 62, w - m, sign_y - 62), fill=_mix(background, ink, .28), width=2)
    _signature(img, d, brand, logo, m, sign_y, ink, plate=template != "checklist")
    return img


def _shade(size: tuple[int, int], colour: str, stops: list[tuple[int, float]]) -> Image.Image:
    """A colour over the whole frame whose strength changes from top to bottom, so words stay readable on any picture."""
    h = size[1]
    column = Image.new("L", (1, h))
    for y in range(h):
        after = next((i for i, (at, _) in enumerate(stops) if at >= y), len(stops) - 1)
        (y0, a0), (y1, a1) = stops[max(0, after - 1)], stops[after]
        share = 1 if y1 <= y0 else min(1, max(0, (y - y0) / (y1 - y0)))
        column.putpixel((0, y), round(255 * (a0 + (a1 - a0) * share)))
    layer = Image.new("RGBA", size, (*_rgb(colour), 0))
    layer.putalpha(column.resize(size))
    return layer


def _pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str) -> None:
    f = _font("text", 28, 600)
    d.rounded_rectangle((x, y, x + round(f.getlength(text)) + 40, y + 52), 26, fill=DARK)
    d.text((x + 20, y + 26), text, font=f, fill=LIGHT, anchor="lm")


def _deep(brand: Brand) -> str:
    """The main colour, or a dark neutral when white words could not be read on it."""
    return brand.primary if contrast(LIGHT, brand.primary) >= 4.5 else DARK


def draw_over(shot: Image.Image, design: ImageDesign, brand: Brand, size: tuple[int, int], label: str, logo: Image.Image | None = None) -> Image.Image:
    """An AI picture over the full frame, with the words on a shade of the brand's colour."""
    w, h = size
    m = 72
    head, foot = check_words(design.headline), check_words(design.footer)
    title = _fit(head, w - 2 * m, round(h * .24), face="display", most=104, least=50, weight=750, leading=1.05) if head else None
    note = _fit(foot, w - 2 * m, 90, most=36, least=28, weight=500, leading=1.3) if foot else None
    top = h - 176 - (title.height if title else 0) - (note.height + 18 if note else 0)
    img = ImageOps.fit(shot.convert("RGB"), size, Image.Resampling.LANCZOS, centering=(.5, .4)).convert("RGBA")
    img.alpha_composite(_shade(size, _deep(brand), [(top - 220, 0), (top, .72), (h, .92)] if title or note else [(h - 300, 0), (h - 90, .7), (h, .8)]))
    d = ImageDraw.Draw(img)
    y = top
    if title:
        d.rectangle((m, top - 34, m + 96, top - 24), fill=brand.accent)
        y = _draw(d, title, m, top, LIGHT)
    if note:
        _draw(d, note, m, y + 18, LIGHT)
    _signature(img, d, brand, logo, m, h - 84, LIGHT, plate=True)
    _pill(d, m - 24, 48, label)
    return img.convert("RGB")


def draw_cover(headline: str, brand: Brand, label: str, logo: Image.Image | None = None) -> Image.Image:
    """The words that lie over a video. Facebook and Instagram cover the top and bottom edges with their buttons."""
    w, h = REEL
    m = 84
    head = check_words(headline)
    title = _fit(head, w - 2 * m, 330, face="display", most=112, least=56, weight=750, leading=1.05) if head else None
    foot = h - 420
    end = 334 + (title.height if title else 0)
    img = _shade(REEL, _deep(brand), [(0, .5), (end, .5), (end + 200, 0)])
    img.alpha_composite(_shade(REEL, _deep(brand), [(foot - 200, 0), (foot, .5), (h, .5)]))
    d = ImageDraw.Draw(img)
    _pill(d, m, 252, label)
    if title:
        _draw(d, title, m, 334, LIGHT)
    _signature(img, d, brand, logo, m, foot, LIGHT, plate=True)
    return img


def draw_scene(scene: Scene, brand: Brand, index: int, total: int, *, text: bool, logo: Image.Image | None = None) -> Image.Image:
    """One still of a reel. The middle of the frame holds the words: Facebook and Instagram cover the edges."""
    w, h = REEL
    m = 96
    background = (brand.primary, PAPER, brand.accent)[index % 3]
    ink = ink_on(background)
    base = Image.new("RGB", (w * 2, h * 2), background)
    s = ImageDraw.Draw(base)
    r = w * .46
    x, y0 = ((w * .98, h * .10), (w * .04, h * .13), (w * .95, h * .80))[index % 3]
    tone = brand.accent if index % 3 != 2 else ink
    for grow, share in ((1.25, .16 if index % 3 != 2 else .05), (1.0, (1.0, .3, .11)[index % 3])):
        s.ellipse([2 * v for v in (x - r * grow, y0 - r * grow, x + r * grow, y0 + r * grow)], fill=_mix(background, tone, share))
    img = base.resize(REEL, Image.Resampling.LANCZOS)
    d = ImageDraw.Draw(img)
    step = (w - 2 * m - 14 * (total - 1)) / total
    for i in range(total):  # where we are in the story
        left = m + i * (step + 14)
        d.rounded_rectangle((left, 250, left + step, 260), 5, fill=ink if i <= index else _mix(background, ink, .3))
    head = _fit(check_words(scene.headline), w - 2 * m, 560, face="display", most=140, least=60, weight=750, leading=1.04)
    body = _fit(check_words(scene.text), w - 2 * m, 330, most=58, least=38, weight=500, leading=1.32) if scene.text else None
    top = (h - head.height - (body.height + 48 if body else 0)) // 2
    y = _draw(d, head, m, top, ink)
    if body and text:
        _draw(d, body, m, y + 48, ink)
    _signature(img, d, brand, logo, m, h - 400, ink, plate=index % 3 != 1)
    return img


# ---------------------------------------------------------------- video


def make_video(frames: list[tuple[Image.Image, float]]) -> tuple[bytes, float]:
    """Join stills with short transitions. The sound track is silent."""
    fade = .35
    with tempfile.TemporaryDirectory(prefix="growthos-reel-") as tmp:
        args: list[str] = []
        for i, (img, seconds) in enumerate(frames):
            path = Path(tmp) / f"{i:02d}.png"
            img.save(path, compress_level=1)
            args += ["-loop", "1", "-framerate", str(ffmpeg.FPS), "-t", f"{seconds + fade:.2f}", "-i", str(path)]
        chain, last, at = [], "0:v", 0.0
        for i in range(1, len(frames)):
            at += frames[i - 1][1]
            chain.append(f"[{last}][{i}:v]xfade=transition={'fade' if i % 2 else 'smoothup'}:duration={fade}:offset={at:.2f}[v{i}]")
            last = f"v{i}"
        total = sum(s for _, s in frames)
        chain.append(f"[{last}]format=yuv420p[out]")
        out = Path(tmp) / "reel.mp4"
        ffmpeg.run([*args, *ffmpeg.SILENCE, "-filter_complex_threads", "2", "-filter_complex", ";".join(chain), "-map", "[out]", "-map", f"{len(frames)}:a", "-t", f"{total:.2f}", *ffmpeg.H264, *ffmpeg.AAC, str(out)])
        return out.read_bytes(), total


def finish_clip(raw: bytes, cover: Image.Image) -> tuple[bytes, float, bytes]:
    """Put the words over a video from the model and bring it to the size and format Meta asks for. Its sound is
    kept. Returns the video, its length and a still."""
    with tempfile.TemporaryDirectory(prefix="growthos-clip-") as tmp:
        src, layer, out, still = (Path(tmp) / n for n in ("in.mp4", "words.png", "reel.mp4", "still.png"))
        src.write_bytes(raw)
        cover.save(layer, compress_level=1)
        found = ffmpeg.probe(src)
        w, h = REEL
        ffmpeg.run(["-i", str(src), "-i", str(layer), *([] if found.sound else ffmpeg.SILENCE), "-filter_complex_threads", "2",
                    "-filter_complex", f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={ffmpeg.FPS}[v];[v][1:v]overlay=0:0,format=yuv420p[out]",
                    "-map", "[out]", "-map", "0:a:0" if found.sound else "2:a", *(["-af", "apad"] if found.sound else []), "-t", f"{found.seconds:.2f}", "-map_metadata", "-1", "-metadata", f"comment={LABEL}",
                    *ffmpeg.H264, *ffmpeg.AAC, str(out)], timeout=300)
        ffmpeg.run(["-ss", f"{min(1.0, found.seconds / 2):.2f}", "-i", str(out), "-frames:v", "1", str(still)])
        buf = io.BytesIO()
        with Image.open(still) as img:
            img.convert("RGB").resize((540, 960), Image.Resampling.LANCZOS).save(buf, "JPEG", quality=85)
        return out.read_bytes(), found.seconds, buf.getvalue()


# ---------------------------------------------------------------- storage


def _store(db: Session, *, kind: str, name: str, mime: str, size: tuple[int, int], data: bytes, spec: str, seconds: float = 0, poster: bytes | None = None,
           made: MediaAsset | None = None) -> MediaAsset:
    """`made` is what the AI returned, if this shows any of it."""
    db.execute(insert(MediaAsset).values(org_id=org_of(db), kind=kind, name=name[:120], mime=mime, width=size[0], height=size[1], seconds=seconds,
                                         data=data, poster=poster, spec_hash=spec, ai=made is not None, simulated=made is not None and made.simulated).on_conflict_do_nothing())
    return db.scalars(select(MediaAsset).where(MediaAsset.kind == kind, MediaAsset.spec_hash == spec)).one()


def _find(db: Session, kind: str, spec: str) -> MediaAsset | None:
    return db.scalar(select(MediaAsset).where(MediaAsset.kind == kind, MediaAsset.spec_hash == spec))


def _open(db: Session, id_: str, kind: str, what: str) -> Image.Image:
    try:
        row = get_or_404(db, MediaAsset, uuid.UUID(id_), what)
    except ValueError as e:
        raise Invalid(f"{what} not found") from e
    if row.kind != kind:
        raise Invalid(f"{what} not found")
    return Image.open(io.BytesIO(row.data)).convert("RGBA" if kind == "logo" else "RGB")


def _logo(db: Session, brand: Brand) -> Image.Image | None:
    return _open(db, brand.logo_id, "logo", "Your logo") if brand.logo_id else None


def picture(db: Session, design: ImageDesign, size: tuple[int, int] = POST, *, order: bool = True) -> MediaAsset | MediaJob:
    """The picture for a design, or the order it waits for. The same words, brand and size always give the same row."""
    brand = brand_of(db)
    if design.template == "ai":
        if not design.scene.strip():
            raise Invalid("Describe what the picture should show")
        check_words(f"{design.headline} {design.footer}")  # before paying for a picture they cannot go on
        got = ai_media.source(db, "image", ai_media.picture_prompt(db, design.scene), "1:1" if size == SQUARE else "4:5", take=design.take, order=order)
        if isinstance(got, MediaJob):
            return got
        spec = content_hash([VERSION, got.spec_hash, design.headline, design.footer, brand.__dict__, size])
        if row := _find(db, "image", spec):
            return row
        out = draw_over(Image.open(io.BytesIO(got.data)), design, brand, size, SAMPLE if got.simulated else LABEL, _logo(db, brand))
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=90, optimize=True, **({} if got.simulated else {"xmp": AI_XMP}))
        return _store(db, kind="image", name=design.headline or "AI picture", mime="image/jpeg", size=size, data=buf.getvalue(), spec=spec, made=got)
    spec = content_hash([VERSION, design.model_dump(), brand.__dict__, size])
    if row := _find(db, "image", spec):
        return row
    photo = _open(db, design.photo_id, "photo", "That photo") if design.template == "photo" and design.photo_id else None
    img = draw_picture(design, brand, size, photo=photo, logo=_logo(db, brand))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, optimize=True)
    return _store(db, kind="image", name=design.headline, mime="image/jpeg", size=size, data=buf.getvalue(), spec=spec)


def clip(db: Session, c: Clip, *, order: bool = True) -> MediaAsset | MediaJob:
    """A reel shot by the video model, with sound, or the order it waits for."""
    brand = brand_of(db)
    check_words(c.headline)
    got = ai_media.source(db, "video", ai_media.video_prompt(db, c.scene, c.sound), "9:16", seconds=c.seconds, take=c.take, order=order)
    if isinstance(got, MediaJob):
        return got
    spec = content_hash([VERSION, got.spec_hash, c.headline, brand.__dict__, REEL])
    if row := _find(db, "reel", spec):
        return row
    data, seconds, still = finish_clip(got.data, draw_cover(c.headline, brand, SAMPLE if got.simulated else LABEL, _logo(db, brand)))
    return _store(db, kind="reel", name=c.headline or "AI video", mime="video/mp4", size=REEL, data=data, spec=spec, seconds=seconds, poster=still, made=got)


def reel(db: Session, scenes: list[Scene]) -> MediaAsset:
    brand = brand_of(db)
    spec = content_hash([VERSION, [x.model_dump() for x in scenes], brand.__dict__, REEL])
    if row := _find(db, "reel", spec):
        return row
    logo = _logo(db, brand)
    frames: list[tuple[Image.Image, float]] = []
    for i, x in enumerate(scenes):
        if x.text:  # the headline lands first, then the detail
            frames.append((draw_scene(x, brand, i, len(scenes), text=False, logo=logo), 1.1))
        words = len(f"{x.headline} {x.text}".split())
        frames.append((draw_scene(x, brand, i, len(scenes), text=True, logo=logo), min(4.5, max(1.8, 1.0 + words * .17))))
    data, seconds = make_video(frames)
    still = io.BytesIO()
    draw_scene(scenes[0], brand, 0, len(scenes), text=True, logo=logo).convert("RGB").resize((540, 960), Image.Resampling.LANCZOS).save(still, "JPEG", quality=85)
    return _store(db, kind="reel", name=scenes[0].headline, mime="video/mp4", size=REEL, data=data, spec=spec, seconds=seconds, poster=still.getvalue())


def upload(db: Session, kind: str, raw: bytes, name: str) -> MediaAsset:
    """Keep an owner's photo or logo. The file is decoded and written again, which drops location data and
    anything else hidden in it."""
    if len(raw) > MAX_UPLOAD:
        raise Invalid("Choose a picture smaller than 12 MB")
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as src:
            if src.width * src.height > 50_000_000:
                raise Invalid("That picture is too large. Choose one below 50 megapixels.")
            img = ImageOps.exif_transpose(src).convert("RGBA" if kind == "logo" else "RGB")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise Invalid("Choose a JPEG, PNG or WebP picture") from e
    if kind == "photo" and min(img.size) < 600:
        raise Invalid("That photo is too small to look sharp. Choose one at least 600 pixels on each side.")
    img.thumbnail((800, 800) if kind == "logo" else (2160, 2160), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if kind == "logo":
        img.save(buf, "PNG", optimize=True)
    else:
        img.save(buf, "JPEG", quality=90)
    data = buf.getvalue()
    label = re.sub(r"\.\w{2,5}$", "", drawable(name)) or kind.capitalize()
    return _store(db, kind=kind, name=label, mime="image/png" if kind == "logo" else "image/jpeg", size=img.size, data=data, spec=content_hash(data.hex()))


def prepare_ads(db: Session, content: dict[str, Any], *, order: bool = True) -> dict[str, Any]:
    """Make the picture for every version of an advert and note which one belongs to which. A picture that is still
    being made leaves the number of its order instead."""
    def one(c: dict[str, Any]) -> dict[str, Any]:
        design = {**(c.get("design") or {})}
        design["headline"] = design.get("headline") or c["headline"]
        c = {**c, "design": design, "media_id": "", "media_job": ""}
        if not c.get("image_hash"):
            got = picture(db, ImageDesign.model_validate(design), SQUARE, order=order)
            c["media_job" if isinstance(got, MediaJob) else "media_id"] = str(got.id)
        return c

    return {**one(content), "variants": [one(v) for v in content.get("variants") or []]}
