"""Ordering pictures and videos from the image and video AI.

A video can take minutes and every order costs money. So an order is a row: it is made by a background job,
charged against the monthly data and AI limit first, and never repeated unless a person asks. What comes back is
kept, so changing the words on a picture does not pay for it again.
"""
import io
import logging
import tempfile
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy import Text, and_, cast, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from growthos.adapters.registry import get_adapter, is_connected, org_mode
from growthos.config import get_settings
from growthos.core import ffmpeg
from growthos.core.db import org_of, utcnow
from growthos.core.errors import Conflict, DomainError, ProviderError
from growthos.core.security import content_hash
from growthos.models import (
    BusinessProfile,
    Campaign,
    MediaAsset,
    MediaJob,
    SocialPost,
    UsageRecord,
)
from growthos.services.common import activity, charge, get_org
from growthos.services.content import PostDesign

log = logging.getLogger(__name__)

LOST = timedelta(minutes=15)  # longer than any order takes
WHAT = {"image": "picture", "video": "video"}

NO_WORDS = "Do not show any text, letters, numbers, signs, logos, brand names, documents or watermarks."
PEOPLE = "If there are people, they are ordinary adults who do not resemble any real or famous person."


def cost(kind: str, seconds: int = 0) -> Decimal:
    s = get_settings()
    usd = s.google_image_usd if kind == "image" else s.google_video_usd_per_second * seconds
    return Decimal(str(usd * s.usd_to_inr)).quantize(Decimal("0.01"))


def state(db: Session) -> dict[str, Any]:
    """What the owner chose, and whether it can be done."""
    want = get_org(db).settings.get("ai_media") or {}
    return {"demo": org_mode(db) == "demo", "connected": is_connected(db, "google_ai"), "pictures": bool(want.get("pictures", True)), "videos": bool(want.get("videos", True)),
            "picture_cost": float(cost("image")), "second_cost": float(cost("video", 1))}


def uses(db: Session) -> dict[str, bool]:
    s = state(db)
    return {"ai_pictures": s["connected"] and s["pictures"], "ai_videos": s["connected"] and s["videos"]}


# ---------------------------------------------------------------- what the writing model is told

HONEST = (
    "A scene shows the subject in general. It must never pass for this business's own finished work, team, customers or premises, and the caption must not say or suggest that it does. No before and after, no injuries, "
    "no children, no famous people, no brands, no bills, certificates or readings. ")


def picture_rules(on: bool) -> str:
    if not on:
        return "Do not use the ai template, and leave `scene` empty. "
    return ("Pictures are made by an image model. Use the ai template for every picture unless one of `photos` is used, and describe the photograph in `scene`, in English: one clear subject that fits the message, the place, the light and "
            "the camera angle, in two or three sentences. Give each picture a different scene. The headline, of at most eight words, is printed over the lower part of the picture, so the scene itself has no words in it. " + HONEST)


def video_rules(on: bool) -> str:
    if not on:
        return "A reel is a silent video made from three to five `design.scenes`, each a short headline and at most one sentence. Leave `design.clip` empty. "
    return ("A reel is one continuous shot made by a video model. Fill in `design.clip` and leave `design.scenes` empty. clip.scene, in English: one place, one simple action from start to finish, and how the camera moves. "
            "clip.sound: calm music and natural sounds, never speech. clip.headline: at most seven words, printed over the video. clip.seconds: 6 to 10. " + HONEST)


def misuse(format_: str, design: PostDesign, *, ai_pictures: bool, ai_videos: bool) -> list[str]:
    """What the writing model got wrong about how this picture or video is made."""
    if format_ == "reel":
        if ai_videos and not design.clip.scene.strip():
            return ["Reels are made by the video model. Describe the video in `design.clip`."]
        return ["Leave `design.clip` empty and write `design.scenes`."] if design.clip.scene.strip() and not ai_videos else []
    if ai_pictures and design.image.template not in ("ai", "photo"):
        return ["Pictures are made by the image model. Use the ai template with a `scene`."]
    return ["The ai template is not available. Use another template and write a headline."] if design.image.template == "ai" and not ai_pictures else []


def _place(db: Session) -> str:
    places = db.scalar(select(BusinessProfile.locations)) or []
    return f" The setting is {places[0]}." if places else ""


def picture_prompt(db: Session, scene: str) -> str:
    return (f"A realistic, high-quality photograph for a small business's social media post. {scene.strip()}{_place(db)} Natural light and true colours, not staged. "
            f"Keep the lower third calm and uncluttered, because words are placed over it later. {NO_WORDS} {PEOPLE}")


def video_prompt(db: Session, scene: str, sound: str) -> str:
    return (f"In a single continuous shot, with no scene cuts: {scene.strip()}{_place(db)} Realistic, with natural light and smooth, slow camera movement. {NO_WORDS} {PEOPLE} "
            f"Sound: {sound.strip().rstrip('.') or 'calm, light music and quiet natural sounds'}. Nobody speaks and there is no narration.")


# ---------------------------------------------------------------- orders


def source(db: Session, kind: str, prompt: str, shape: str, *, seconds: int = 0, take: int = 1, order: bool = True) -> MediaAsset | MediaJob:
    """What the AI made for this description, or the order for it. `order=False` leaves an order that failed alone."""
    s, demo = get_settings(), org_mode(db) == "demo"
    spec = content_hash(["ai", "demo" if demo else s.google_image_model if kind == "image" else s.google_video_model, prompt, shape, seconds, take])
    if row := db.scalar(select(MediaAsset).where(MediaAsset.kind == "source", MediaAsset.spec_hash == spec)):
        return row
    job = db.scalar(select(MediaJob).where(MediaJob.spec_hash == spec))
    if job and (not order or job.status in ("queued", "making")):
        return job
    api = get_adapter(db, "google_ai")  # says so now if it is not connected
    if demo:
        charge(db, "google_ai", WHAT[kind], cost(kind, seconds), simulated=True)
        return _keep(db, kind, spec, api.image(prompt, shape) if kind == "image" else api.video(prompt, seconds), simulated=True)
    if job is None:
        db.execute(insert(MediaJob).values(org_id=org_of(db), kind=kind, spec_hash=spec, prompt=prompt, shape=shape, seconds=seconds, status="queued", error="", ordered_at=utcnow()).on_conflict_do_nothing())
        job = db.scalars(select(MediaJob).where(MediaJob.spec_hash == spec)).one()
        _queue(db, job)
    else:
        restart(db, job)
    return job


def _queue(db: Session, job: MediaJob) -> None:
    from growthos.worker.jobs import enqueue

    enqueue(db, "make_media", job.id)


def restart(db: Session, job: MediaJob) -> None:
    """A person asked for a failed order again."""
    if job.status not in ("failed", "done"):
        raise Conflict("This is already being made")
    job.status, job.error, job.ordered_at, job.started_at = "queued", "", utcnow(), None
    db.flush()
    _queue(db, job)


def _keep(db: Session, kind: str, spec: str, data: bytes, *, simulated: bool = False) -> MediaAsset:
    """Store what came back, once it has proved to be a picture or a video."""
    seconds = 0.0
    if kind == "image":
        try:
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as img:
                img.load()
                size, mime = img.size, Image.MIME[img.format or "JPEG"]
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
            raise ProviderError("The picture that came back could not be opened", provider="Google AI") from e
    else:
        with tempfile.TemporaryDirectory(prefix="growthos-check-") as tmp:
            path = Path(tmp) / "in.mp4"
            path.write_bytes(data)
            found = ffmpeg.probe(path)
        if not found.video or not found.seconds:
            raise ProviderError("The video that came back could not be opened", provider="Google AI")
        size, mime, seconds = (0, 0), "video/mp4", found.seconds
    db.execute(insert(MediaAsset).values(org_id=org_of(db), kind="source", name=kind, mime=mime, width=size[0], height=size[1], seconds=seconds, data=data, spec_hash=spec, ai=True, simulated=simulated).on_conflict_do_nothing())
    return db.scalars(select(MediaAsset).where(MediaAsset.kind == "source", MediaAsset.spec_hash == spec)).one()


def make(db: Session, job_id: uuid.UUID) -> MediaJob | None:
    """Carry out one order. Returns the job when it reached an end, so that whatever waited for it can go on."""
    job = db.scalar(select(MediaJob).where(MediaJob.id == job_id, MediaJob.status == "queued").with_for_update(skip_locked=True))
    if job is None:
        return None
    price, paid = cost(job.kind, job.seconds), False
    try:
        api = get_adapter(db, "google_ai")
        charge(db, "google_ai", WHAT[job.kind], price, simulated=api.simulated)
        job.status, job.started_at, paid = "making", utcnow(), True
        db.commit()  # if this worker dies now, the order counts as paid and is not repeated
        data = api.image(job.prompt, job.shape) if job.kind == "image" else api.video(job.prompt, job.seconds)
        _keep(db, job.kind, job.spec_hash, data, simulated=api.simulated)
        job.status, job.error = "done", ""
    except DomainError as e:
        job.status, job.error = "failed", e.message
        if paid and _refused(e):
            db.add(UsageRecord(org_id=org_of(db), provider="google_ai", operation=f"{WHAT[job.kind]} refused", units=-1, cost=-price, simulated=False, at=job.started_at))
        activity(db, "error", f"An AI {WHAT[job.kind]} was not made", body=e.message, actor="agent")
    db.commit()
    return job


def _refused(e: DomainError) -> bool:
    """True when Google certainly did no work: it could not be reached, or it turned the request down."""
    return isinstance(e, ProviderError) and (400 <= int(e.details.get("http_status") or 0) < 500 or (e.retryable and "http_status" not in e.details))


def sweep(db: Session) -> list[uuid.UUID]:
    """Close orders whose worker died, and return those that still need one: orders nobody started, and finished
    ones that something began to wait for in the same moment."""
    t = utcnow()
    lost = "This was interrupted while it was being made. Google may have charged for it, so it was not repeated. Try again if you still want it."
    db.execute(update(MediaJob).where(MediaJob.status == "making", MediaJob.started_at < t - LOST).values(status="failed", error=lost))
    post = exists().where(SocialPost.media_job_id == MediaJob.id, SocialPost.media_id.is_(None), SocialPost.status == "draft")
    ad = exists().where(Campaign.channel == "meta_ads", Campaign.status.in_(("draft", "pending_approval", "failed")), cast(Campaign.content, Text).contains(cast(MediaJob.id, Text)))
    missed = and_(MediaJob.status == "done", MediaJob.ordered_at > t - timedelta(days=1), or_(post, ad))
    return list(db.scalars(select(MediaJob.id).where(MediaJob.ordered_at < t - timedelta(minutes=1), or_(MediaJob.status == "queued", missed)).limit(20)))
