"""One post, made because the owner asked for exactly that post.

The model reads the instruction: which words, which platform, what time. Everything that must be right is decided
here and not by the model: the time is worked out and checked in code, and wording is only called the owner's own
when it really appears in what they typed. The result is a plan of one post that needs approval like any other.
"""
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters.registry import credentials, org_mode
from growthos.agent.llm import LLM, Usage
from growthos.core.db import now
from growthos.core.errors import Invalid
from growthos.models import Campaign, MediaAsset
from growthos.services import ai_media, creative, knowledge, meta_policy, social
from growthos.services.common import charge, get_or_404, get_org
from growthos.services.content import Clip, ImageDesign, PlannedPost, RequestedPost
from growthos.services.profile import business_context

AHEAD = timedelta(days=90)

RULES = (
    "The owner of this business has told you to publish one post on Facebook or Instagram. `request` is their instruction. Carry it out exactly; do not improve on what they asked for. "
    "Separate the instruction (where, when, picture or reel) from the message (what the post says). A date inside the message, such as the day of an event or a closure, is not the posting time. "
    "platforms: only those they name, otherwise leave it empty. right_away: true only if they say now or immediately. date and time: the posting day (YYYY-MM-DD) and clock time (HH:MM, 24 hours) if they give one, "
    "worked out from `now`; leave either empty if they do not say it. "
    "If they give the words of the post, for example in quotation marks, after a colon, or as `post that ...`, set own_words to true and copy those words into caption without changing, adding or translating anything "
    "beyond a first capital letter. In that case leave hashtags empty. If they only give a subject, set own_words to false and write a short, plain caption about it, using only facts from the request and the data, with up to five specific hashtags. "
    "Never invent prices, discounts, dates, results or customers. "
    "The words on the picture are in `design.image`: a headline of at most nine words taken from the message, in English or Tamil, and nothing that the message does not say. If `chosen_photo` is set, use the photo template with that id. "
    "Use another photo from `photos` only if they ask for it. With a photo, leave headline empty unless they ask for words on it. "
    "Make a reel only if they ask for a reel or video. If they say what the picture or video should show, follow that. Write alt_text that describes the picture. "
    "If the request is not for one new post on Facebook or Instagram, for example a story, another network, several posts, or changing an existing post, or if you cannot tell what the post should say, "
    "explain that to the owner in one plain sentence in cannot, and leave the rest empty. ")


@dataclass
class Prepared:
    campaign: Campaign
    own_words: bool  # the caption is what the owner typed
    time_from: str  # "you", or "agent" when the owner did not give a time


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold().rstrip(" .!")


def quoted(caption: str, request: str) -> bool:
    return bool(_flat(caption)) and _flat(caption) in _flat(request)


def posting_time(db: Session, r: RequestedPost) -> tuple[datetime, str, str]:
    """(time, timing, who chose the time). A day without a time gets the best hour of that day."""
    tz, t = ZoneInfo(get_org(db).timezone), now(db)
    local = t.astimezone(tz)
    if r.right_away:
        return t, "now", "you"
    if not r.date and not r.time:
        return social.free_slots(db, 1, 7)[0], "auto", "agent"
    try:
        day = date.fromisoformat(r.date) if r.date else local.date()
        clock = time.fromisoformat(r.time) if r.time else None
    except ValueError as e:
        raise Invalid("I could not work out the day or time. Write it like \u201c14 January at 6 pm\u201d.") from e
    if clock:
        at = datetime.combine(day, clock, tz)
        if at <= t and not r.date:
            at = datetime.combine(day + timedelta(days=1), clock, tz)
    else:
        soon = t + timedelta(minutes=10)
        hours = [x for h in social.best_hours(db) if (x := datetime.combine(day, h, tz)) > soon]
        if not hours and day == local.date() and (later := (local + timedelta(minutes=45)).replace(second=0, microsecond=0)).date() == day:
            hours = [later]
        at = hours[0] if hours else datetime.combine(day, time(0), tz)
    if at <= t:
        raise Invalid(f"I read the posting time as {at.day} {at:%B %Y}{f', {at:%H:%M}' if clock else ''}, which has passed. Say a later time, or write \u201cnow\u201d.")
    if at > t + AHEAD:
        raise Invalid(f"I read the posting day as {at.day} {at:%B %Y}. Posts can be planned up to 90 days ahead.")
    return at, "fixed", "you" if clock else "agent"


def _connected(db: Session) -> list[str]:
    """Where to post when the owner does not say."""
    if org_mode(db) != "demo" and (creds := credentials(db, "meta_social")) and creds.get("page_id") and not creds.get("instagram_id"):
        return ["facebook"]
    return ["facebook", "instagram"]


def _writable(db: Session, image: ImageDesign) -> ImageDesign:
    """The caption may be in any language, but the picture's fonts have only English and Tamil."""
    try:
        for text in (image.headline, image.footer, *image.points):
            creative.check_words(text)
        if image.headline.strip() and not creative.drawable(image.headline):
            raise Invalid("")
    except Invalid:
        if image.template in ("photo", "ai"):
            return image.model_copy(update={"headline": "", "footer": "", "points": []})
        return ImageDesign(headline=get_org(db).name[:90])
    return image


def _legible(text: str) -> str:
    try:
        return creative.check_words(text)
    except Invalid:
        return ""


def prepare(db: Session, llm: LLM, *, request: str, photo_id: uuid.UUID | None = None, run_id: uuid.UUID | None = None, account: Callable[[Usage], None] | None = None) -> Prepared:
    if photo_id and get_or_404(db, MediaAsset, photo_id, "That photo").kind != "photo":
        raise Invalid("Choose one of your photos")
    photos = {str(m.id): m.name for m in db.scalars(select(MediaAsset).where(MediaAsset.kind == "photo").order_by(MediaAsset.created_at.desc()).limit(40))}
    chosen = str(photo_id) if photo_id else ""
    if chosen:
        photos.setdefault(chosen, db.get_one(MediaAsset, photo_id).name)
    local = now(db).astimezone(ZoneInfo(get_org(db).timezone))
    ai = ai_media.uses(db)
    rules = RULES + ai_media.picture_rules(ai["ai_pictures"]) + ai_media.video_rules(ai["ai_videos"])
    data: dict[str, Any] = {**business_context(db), **ai, "request": request.strip(), "now": f"{local:%A} {local:%Y-%m-%dT%H:%M}", "chosen_photo": chosen, "photos": [{"id": k, "shows": v} for k, v in photos.items()],
                            "facts": [f["content"] for f in knowledge.search(db, request[:300], limit=6)]}
    spent, note = Usage(), ""
    for _ in range(2):
        r, usage = llm.structured("requested_post", rules + note, data, RequestedPost)
        spent = Usage(spent.tokens_in + usage.tokens_in, spent.tokens_out + usage.tokens_out, spent.cost + usage.cost)
        own = r.own_words and quoted(r.caption, request)
        found = [] if r.cannot else meta_policy.post_problems(r.caption, r.hashtags, r.design.model_dump())
        if r.own_words and not own:
            found.append("The caption is not word for word what the owner wrote. Copy it exactly, or set own_words to false.")
        elif own and found:
            break  # their own words break a rule, so they have to decide what to change
        if not r.cannot and not chosen:
            found += ai_media.misuse(r.format, r.design, **ai)
        if not found:
            break
        note = " Your last answer had these problems, so fix them: " + " ".join(found)
    if account:
        account(spent)
    else:
        charge(db, "ai", "requested_post", spent.cost, simulated=llm.simulated)
    if r.cannot:
        raise Invalid(r.cannot)
    if len(r.caption.strip()) < 2:
        raise Invalid("Say what the post should say, for example: Post on Instagram tomorrow at 6 pm: We are closed for Pongal.")
    if chosen and r.format == "reel":
        raise Invalid("I do not put your own photos into reels. Ask for a post with this photo, or leave the photo out.")
    image, clip = r.design.image, r.design.clip
    if r.format == "reel" and not ai["ai_videos"] and clip.scene:
        clip = Clip()
    if r.format == "reel" and not clip.scene.strip() and len(r.design.scenes) < 2:
        raise Invalid("Say a little more about what the video should show.")
    if chosen:
        image = image.model_copy(update={"template": "photo", "photo_id": chosen})
    elif image.template == "photo" and image.photo_id not in photos:
        image = image.model_copy(update={"template": "statement", "photo_id": ""})
    if image.template == "ai" and not (ai["ai_pictures"] and image.scene.strip()):
        image = image.model_copy(update={"template": "statement", "scene": ""})
    if image.template not in ("photo", "ai") and not image.headline.strip():
        image = image.model_copy(update={"headline": get_org(db).name[:90]})
    at, timing, time_from = posting_time(db, r)
    post = PlannedPost(platforms=list(dict.fromkeys(r.platforms)) or _connected(db), format=r.format, caption=r.caption.strip(), hashtags=[] if own else r.hashtags,  # type: ignore[arg-type]
                       design=r.design.model_copy(update={"image": _writable(db, image), "clip": clip.model_copy(update={"headline": _legible(clip.headline)})}), alt_text=r.alt_text)
    first = " ".join(post.caption.split())
    c = social.create_plan(db, name=first if len(first) <= 70 else first[:70].rsplit(" ", 1)[0] + "\u2026", theme="", posts=[post], per_week=7, times=[at], rationale=request.strip(), run_id=run_id, timing=timing)
    return Prepared(c, own, time_from)
