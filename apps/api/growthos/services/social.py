"""Organic posts on Facebook and Instagram: planning, scheduling, publishing and measuring.

A content plan is a campaign on the `social` channel, so it is approved, paused and measured like any other.
Its posts are rows of their own. Each approved post carries a fingerprint of what was approved, and publishing
refuses anything else.

Publishing takes several calls to Meta, and one of them must never be repeated blindly. Progress is committed
before each call. If the answer to the final call is lost, the post is looked up at Meta; if it cannot be found
there either, it is marked failed for a person to check. It is never posted a second time on a guess.
"""
import logging
import uuid
from collections import defaultdict
from collections.abc import Collection
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from growthos.adapters.registry import credentials, get_adapter, org_mode
from growthos.adapters.types import PostSpec, Published
from growthos.agent.llm import LLM, get_llm
from growthos.config import get_settings
from growthos.core.db import now, org_of
from growthos.core.errors import Conflict, DomainError, IntegrationNotConfigured, Invalid, ProviderError
from growthos.core.security import content_hash, make_token
from growthos.models import BusinessProfile, Campaign, LandingPage, MediaAsset, MediaJob, SocialPost
from growthos.services import ai_media, creative, knowledge, meta_policy
from growthos.services import campaigns as camp
from growthos.services.common import activity, audit, charge, get_or_404, get_org
from growthos.services.content import PlannedPost, PostDesign, SocialPlan
from growthos.services.profile import business_context

log = logging.getLogger(__name__)

PLATFORM = {"facebook": "Facebook", "instagram": "Instagram"}
HOURS = (time(19, 30), time(12, 30), time(8, 30))  # evenings first; replaced by what works once there is evidence
LATE = timedelta(hours=6)  # a post this late, after a pause or an outage, waits for the next free time
GIVE_UP = 20  # checks on a video that Meta is still processing
OPEN = ("draft", "scheduled", "publishing")


# ---------------------------------------------------------------- readiness


def public_media_url(media: MediaAsset) -> str:
    """Meta downloads pictures and videos itself, from a link nobody can guess."""
    return f"{get_settings().public_api_url}/public/media/{make_token('media', f'{media.org_id.hex}{media.id.hex}')}"


def reachable() -> bool:
    p = urlsplit(get_settings().public_api_url)
    return p.scheme == "https" and bool(p.hostname) and "." in str(p.hostname) and not str(p.hostname).startswith(("127.", "10.", "192.168."))


def require_connection(db: Session, platforms: set[str]) -> None:
    """Say what is missing before the owner approves, rather than failing at the posting time."""
    if org_mode(db) == "demo":
        return
    creds = credentials(db, "meta_social")
    if not creds or not creds.get("page_id"):
        raise IntegrationNotConfigured("Connect your Facebook Page first, in Integrations.", provider="meta_ads")
    if "instagram" in platforms and not creds.get("instagram_id"):
        raise IntegrationNotConfigured("No Instagram business account is linked to your Facebook Page. Link one, reconnect, or keep these posts to Facebook.", provider="meta_ads")
    if not reachable():
        raise Invalid("Meta has to download your pictures from this server, so it needs a public https address. Ask your administrator to set PUBLIC_API_URL.")


# ---------------------------------------------------------------- times


def _zone(db: Session) -> ZoneInfo:
    return ZoneInfo(get_org(db).timezone)


def best_hours(db: Session) -> list[time]:
    """Posting times ordered by the engagement they have earned here, once at least two have three measured posts each."""
    tz = _zone(db)
    rates: dict[time, list[float]] = defaultdict(list)
    for p in db.scalars(select(SocialPost).where(SocialPost.status == "published").order_by(SocialPost.published_at.desc()).limit(120)):
        if reach := p.metrics.get("reach"):
            local = p.scheduled_at.astimezone(tz)
            rates[time(local.hour, local.minute)].append(p.metrics.get("engagements", 0) / reach)
    known = {t: sum(r) / len(r) for t, r in rates.items() if len(r) >= 3}
    if len(known) < 2:
        return list(HOURS)
    ranked = sorted(known, key=lambda t: -known[t])
    return ranked[:3] + [t for t in HOURS if t not in ranked][: max(0, 3 - len(ranked))]


def free_slots(db: Session, count: int, per_week: int, start: date | None = None, moving: Collection[datetime] = ()) -> list[datetime]:
    """Evenly spread times on free days. With what is already published or planned, no seven days in a row get
    more than `per_week` posts, because that number is what the owner agreed to. Posts at the times in `moving`
    are the ones looking for a new time, so they do not count."""
    tz, t = _zone(db), now(db)
    per_week = max(1, min(per_week, 14))
    hours, first = best_hours(db), start or (t.astimezone(tz).date() + timedelta(days=1))
    since = datetime.combine(first, time(0), tz) - timedelta(days=7)
    used = [p.astimezone(tz) for p in db.scalars(select(SocialPost.scheduled_at).where(SocialPost.status.in_((*OPEN, "publishing", "published")), SocialPost.scheduled_at >= since).distinct()) if p not in moving]
    a_day = 1 if per_week <= 7 else 2

    def fits(day: date) -> bool:
        days = [x.date() for x in used]
        return days.count(day) < a_day and all(sum(1 for x in days if 0 <= (x - day).days + back < 7) < per_week for back in range(7))

    out: list[datetime] = []
    offset, target = 0, 0.0
    while len(out) < count:
        day = first + timedelta(days=offset)
        clock = hours[0] if len(out) % 3 != 2 else hours[1]  # mostly the best time, sometimes the second, so we keep learning
        if any(x.date() == day for x in used):
            clock = hours[2]
        at = datetime.combine(day, clock, tz)
        if offset >= int(target) and at > t + timedelta(minutes=10) and at not in used and fits(day):
            out.append(at)
            used.append(at)
            target = max(target, offset) + 7 / per_week
        else:
            offset += 1
    return out


# ---------------------------------------------------------------- planning


PLAN_RULES = (
    "Plan organic Facebook and Instagram posts for this business. Write like the business itself, plainly and specifically. Use only facts from the data. Do not invent customers, "
    "results, prices, discounts, statistics or awards, and do not promise savings. Give each post one clear idea that is useful to a likely customer: teach something, answer a common "
    "question, explain how you work, or invite an enquiry. Do not repeat the ideas in recent_posts, and learn from what performed best. Captions: open with the point, two to five short sentences, "
    "end with a simple next step, no links. Do not refer to anything personal about the reader, and do not ask for likes, shares or tags. Hashtags: three to eight, specific to the trade and the place. "
    "Each picture takes its words from `design.image`: a headline of at most nine words, and for the checklist template three to five short points. Use the photo template only with an id "
    "from `photos`, and only say what that photo's name supports. Write alt_text that describes the picture. ")


def _recent(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(select(SocialPost).where(SocialPost.status != "cancelled", SocialPost.platform == "instagram").order_by(SocialPost.scheduled_at.desc()).limit(24))
    return [{"caption": p.caption[:160], "format": p.format, "template": (p.design.get("image") or {}).get("template"), "reach": p.metrics.get("reach"), "engagements": p.metrics.get("engagements")} for p in rows]


def write_plan(db: Session, llm: LLM, *, theme: str, count: int, reels: int, platforms: list[str], run_id: uuid.UUID | None = None) -> tuple[SocialPlan, Any]:
    """Ask the model for posts and keep only those that pass Meta's rules."""
    from growthos.agent.llm import Usage
    from growthos.industries.base import get_industry

    ind = get_industry(get_org(db).industry)
    photos = {str(m.id): m.name for m in db.scalars(select(MediaAsset).where(MediaAsset.kind == "photo").order_by(MediaAsset.created_at.desc()).limit(20))}
    ai = ai_media.uses(db)
    rules = PLAN_RULES + ai_media.picture_rules(ai["ai_pictures"]) + ai_media.video_rules(ai["ai_videos"])
    data = {**business_context(db), **ai, "theme": theme, "posts_needed": count, "reels_needed": min(reels, count), "platforms": platforms, "photos": [{"id": k, "shows": v} for k, v in photos.items()],
            "facts": [f["content"] for f in knowledge.search(db, theme, limit=8)], "faqs": [list(f) for f in ind.faqs], "customer_questions": [p for s in ind.of_kind("b2c") for p in s.pains],
            "appointment": ind.appointment_label, "recent_posts": _recent(db), "month": f"{now(db):%B}"}
    total, note = Usage(), ""
    kept: list[PlannedPost] = []
    for _ in range(2):
        plan, usage = llm.structured("social_plan", rules + note, data, SocialPlan)
        total = Usage(total.tokens_in + usage.tokens_in, total.tokens_out + usage.tokens_out, total.cost + usage.cost)
        kept, broken = [], []
        for p in plan.posts[:count]:
            if p.design.image.template == "photo" and p.design.image.photo_id not in photos:
                p.design.image.template, p.design.image.photo_id = "statement", ""
            found = meta_policy.post_problems(p.caption, p.hashtags, p.design.model_dump(), extra=" " * 200) + ai_media.misuse(p.format, p.design, **ai)
            p.platforms = [x for x in p.platforms if x in platforms] or platforms  # type: ignore[assignment]
            broken += found
            if not found:
                kept.append(p)
        if not broken:
            break
        note = " Your last answer broke these rules, so fix them: " + " ".join(dict.fromkeys(broken))
    if not kept:
        raise Invalid("The posts written for this plan did not meet Meta's rules. Try a different theme.")
    return SocialPlan(theme=plan.theme, posts=kept), total


def make_media(db: Session, format_: str, design: dict[str, Any], *, order: bool = True) -> MediaAsset | MediaJob:
    d = PostDesign.model_validate(design)
    if format_ != "reel":
        return creative.picture(db, d.image, order=order)
    return creative.clip(db, d.clip, order=order) if d.clip.scene.strip() else creative.reel(db, d.scenes)


def _media_ids(got: MediaAsset | MediaJob) -> dict[str, uuid.UUID | None]:
    return {"media_id": None, "media_job_id": got.id} if isinstance(got, MediaJob) else {"media_id": got.id, "media_job_id": None}


def media_ready(db: Session, job: MediaJob) -> None:
    """An order for a picture or video is finished. Put it on what waited for it, and let the approval go ahead."""
    waiting = list(db.scalars(select(SocialPost).where(SocialPost.media_job_id == job.id, SocialPost.media_id.is_(None), SocialPost.status == "draft").with_for_update()))
    for p in waiting:
        for k, v in _media_ids(make_media(db, p.format, dict(p.design), order=False)).items():
            setattr(p, k, v)
    for c in db.scalars(select(Campaign).where(Campaign.id.in_({p.campaign_id for p in waiting}))) if waiting else []:
        camp.refresh_approval(db, c)


def create_plan(db: Session, *, name: str, theme: str, posts: list[PlannedPost], per_week: int = 4, times: list[datetime] | None = None, start: date | None = None,
                rationale: str = "", landing_page_id: uuid.UUID | None = None, run_id: uuid.UUID | None = None, timing: str = "") -> Campaign:
    """`timing` is set for a post the owner asked for: "now" goes out on approval, "fixed" keeps its time or is
    not published at all, and "auto" may move like any planned post. Those posts carry no added link."""
    if not posts:
        raise Invalid("Add at least one post")
    for p in posts:
        meta_policy.require(meta_policy.post_problems(p.caption, p.hashtags, p.design.model_dump(), extra=" " * 200))
    times = times or free_slots(db, len(posts), per_week, start)
    c = camp.create_campaign(db, name=name, channel="social", segment="b2c", content={"theme": theme}, days=max(1, (times[-1] - now(db)).days + 1), rationale=rationale, run_id=run_id, landing_page_id=landing_page_id)
    page = db.get(LandingPage, landing_page_id) if landing_page_id else None
    link = "" if timing else camp.page_url(db, page, c) if page else db.scalar(select(BusinessProfile.website)) or ""
    c.content = {**dict(c.content), "per_week": per_week, "link": link, **({"timing": timing} if timing else {})}
    for p, at in zip(posts, times, strict=True):
        media = make_media(db, p.format, p.design.model_dump())
        for platform in dict.fromkeys(p.platforms):
            db.add(SocialPost(org_id=org_of(db), campaign_id=c.id, platform=platform, format=p.format, caption=p.caption, hashtags=list(p.hashtags), design=p.design.model_dump(),
                              alt_text=p.alt_text or p.design.image.headline or p.design.clip.headline, **_media_ids(media), scheduled_at=at, simulated=c.simulated, created_at=now(db)))
    db.flush()
    return c


def plan_with_ai(db: Session, *, theme: str, count: int, per_week: int, reels: int, platforms: list[str], name: str = "", run_id: uuid.UUID | None = None) -> Campaign:
    llm = get_llm(org_mode(db))
    plan, usage = write_plan(db, llm, theme=theme, count=count, reels=reels, platforms=platforms)
    charge(db, "ai", "social_plan", usage.cost, simulated=llm.simulated)
    return create_plan(db, name=name or plan.theme, theme=plan.theme, posts=plan.posts, per_week=per_week, rationale=theme, landing_page_id=landing_page(db), run_id=run_id)


def landing_page(db: Session) -> uuid.UUID | None:
    return db.scalar(select(LandingPage.id).where(LandingPage.status == "published", LandingPage.kind == "landing").order_by(LandingPage.published_at.desc()).limit(1))


# ---------------------------------------------------------------- approval


def text_for(db: Session, p: SocialPost) -> str:
    """Exactly what will be posted. Facebook makes links clickable; Instagram does not, so it gets none."""
    parts = [p.caption]
    if p.platform == "facebook" and (link := db.get_one(Campaign, p.campaign_id).content.get("link")):
        parts.append(link)
    if p.hashtags:
        parts.append(" ".join(f"#{h}" for h in p.hashtags))
    return "\n\n".join(parts)


def payload(db: Session, p: SocialPost) -> dict[str, Any]:
    return {"id": str(p.id), "platform": p.platform, "format": p.format, "text": text_for(db, p), "media_id": str(p.media_id) if p.media_id else None, "alt_text": p.alt_text, "at": p.scheduled_at.astimezone(ZoneInfo("UTC")).isoformat(),
            **({"media_job": str(p.media_job_id)} if p.media_id is None and p.media_job_id else {})}


def posts_of(db: Session, campaign_id: uuid.UUID, *statuses: str) -> list[SocialPost]:
    q = select(SocialPost).where(SocialPost.campaign_id == campaign_id).order_by(SocialPost.scheduled_at, SocialPost.platform)
    return list(db.scalars(q.where(SocialPost.status.in_(statuses)) if statuses else q))


def check_time(db: Session, c: Campaign) -> None:
    """A time the owner chose is never quietly replaced by another one."""
    if c.content.get("timing") == "fixed" and any(p.scheduled_at <= now(db) for p in posts_of(db, c.id, "draft")):
        raise Conflict("The time chosen for this post has passed. Edit the post and choose a new time.")


def check_plan(db: Session, c: Campaign) -> None:
    check_time(db, c)
    posts = posts_of(db, c.id, "draft")
    for p in posts:
        meta_policy.require(meta_policy.post_problems(p.caption, list(p.hashtags), dict(p.design), extra=" " * 200))
        if p.media_id is None and p.media_job_id is None:
            raise Invalid("One of these posts has no picture. Edit it to make one.")
    if not posts and not c.content.get("posts"):
        raise Invalid("This plan has no posts left. Add one before asking for approval.")


def schedule(db: Session, c: Campaign) -> dict[str, Any]:
    """The plan was approved. Times that passed while it waited move to the next free ones, unless the owner chose them."""
    posts = posts_of(db, c.id, "draft")
    require_connection(db, {p.platform for p in posts})
    if any(p.media_id is None for p in posts):
        raise Conflict("A picture or video in this plan is not finished")
    t, moved, timing = now(db), 0, c.content.get("timing")
    if timing == "now":
        for p in posts:
            p.scheduled_at = t
    groups: dict[datetime, list[SocialPost]] = defaultdict(list)
    for p in posts:
        groups[p.scheduled_at].append(p)
    late = [at for at in sorted(groups) if at <= t] if timing not in ("now", "fixed") else []
    for at, fresh in zip(late, free_slots(db, len(late), int(c.content.get("per_week", 7)), moving=late), strict=True) if late else []:
        for p in groups[at]:
            p.scheduled_at = fresh
            moved += 1
    for p in posts:
        p.status, p.approved_hash = "scheduled", content_hash(payload(db, p))
    return {"scheduled": len(posts), "moved": moved, "first": min(p.scheduled_at for p in posts).isoformat() if posts else None}


def edit_post(db: Session, p: SocialPost, changes: dict[str, Any], *, may_approve: bool, actor: str) -> SocialPost:
    """Drafts can be edited freely. A post that was already approved can be changed only by someone who may
    approve, because saving the change is the approval of it."""
    if p.status not in ("draft", "scheduled", "failed"):
        raise Conflict("This post is already being published")
    if p.status != "draft" and not may_approve:
        raise Conflict("This post was approved. Ask an owner or admin to change it.")
    design = PostDesign.model_validate(changes.get("design") or dict(p.design))
    planned = PlannedPost(platforms=[p.platform], format=p.format, caption=changes.get("caption") or p.caption, hashtags=p.hashtags if changes.get("hashtags") is None else changes["hashtags"],  # type: ignore[arg-type,list-item]
                          design=design, alt_text=p.alt_text if changes.get("alt_text") is None else changes["alt_text"])
    c = db.get_one(Campaign, p.campaign_id)
    at = changes.get("scheduled_at") or p.scheduled_at
    waits = p.status == "draft" and c.content.get("timing") == "now" and at == p.scheduled_at  # goes out on approval, so its time means nothing yet
    if at <= now(db) and not waits:
        raise Invalid("Choose a time in the future")
    if c.content.get("timing") and at != p.scheduled_at:
        c.content = {**dict(c.content), "timing": "fixed"}
    meta_policy.require(meta_policy.post_problems(planned.caption, planned.hashtags, design.model_dump(), extra=" " * 200))
    p.caption, p.hashtags, p.design, p.alt_text, p.scheduled_at = planned.caption, list(planned.hashtags), design.model_dump(), planned.alt_text, at
    got = make_media(db, p.format, design.model_dump())
    if isinstance(got, MediaJob) and p.status != "draft":
        raise Conflict(f"Make the new {'video' if p.format == 'reel' else 'picture'} first. Saving approves it, so you have to see it before.")
    for k, v in _media_ids(got).items():
        setattr(p, k, v)
    if p.status == "draft":
        camp.invalidate_approvals(db, p.campaign_id)
        if c.status == "pending_approval":
            c.status = "draft"
    else:
        p.status, p.error, p.stage, p.container_ref, p.attempts, p.next_check_at = "scheduled", "", "", "", 0, None
        if c.status == "completed":
            c.status, c.ended_at = "active", None
        db.flush()
        p.approved_hash = content_hash(payload(db, p))
        audit(db, actor, "post.changed_after_approval", p, platform=p.platform, at=at.isoformat())
    db.flush()
    return p


def cancel_post(db: Session, p: SocialPost, *, actor: str) -> None:
    if p.status not in ("draft", "scheduled", "failed"):
        raise Conflict("This post can no longer be withdrawn here. Delete it on Facebook or Instagram.")
    was = p.status
    p.status = "cancelled"
    if was == "draft":
        camp.invalidate_approvals(db, p.campaign_id)
        c = db.get_one(Campaign, p.campaign_id)
        if c.status == "pending_approval":
            c.status = "draft"
    audit(db, actor, "post.cancelled", p, platform=p.platform)
    db.flush()
    _finish_plan(db, p.campaign_id)


# ---------------------------------------------------------------- publishing


def due_ids(db: Session, limit: int = 20) -> list[uuid.UUID]:
    """Posts whose time has come, and posts that a lost worker left part-way."""
    if get_org(db).automation_paused:
        return []
    t = now(db)
    return list(db.scalars(select(SocialPost.id).join(Campaign, Campaign.id == SocialPost.campaign_id).where(
        Campaign.status == "active", or_((SocialPost.status == "scheduled") & (SocialPost.scheduled_at <= t),
                                         (SocialPost.status == "publishing") & (SocialPost.next_check_at <= t)))
        .order_by(SocialPost.scheduled_at).limit(limit)))


def _hold(db: Session, p: SocialPost, minutes: int, **changes: Any) -> None:
    """Commit progress before talking to Meta. Nobody else touches the post until the time given, and if this
    worker dies the post comes back by itself."""
    for k, v in changes.items():
        setattr(p, k, v)
    p.next_check_at = now(db) + timedelta(minutes=minutes)
    db.commit()


def _fail(db: Session, p: SocialPost, message: str) -> None:
    p.status, p.error, p.next_check_at = "failed", message, None
    activity(db, "error", f"A {PLATFORM[p.platform]} post was not published", body=message, campaign_id=p.campaign_id)
    _finish_plan(db, p.campaign_id)


def _done(db: Session, p: SocialPost, got: Published | None) -> None:
    p.status, p.stage, p.error, p.next_check_at = "published", "", "", None
    p.provider_ref, p.permalink = (got.ref or None, got.permalink) if got else (None, "")
    p.published_at = p.scheduled_at if p.simulated else now(db)
    activity(db, "campaign", f"Posted on {PLATFORM[p.platform]}" + (" (simulated)" if p.simulated else ""), body=p.caption[:140], campaign_id=p.campaign_id, actor="agent")
    if got and got.note:
        p.error = got.note
        activity(db, "error", f"One thing left to do for a {PLATFORM[p.platform]} post", body=got.note, campaign_id=p.campaign_id)
    _finish_plan(db, p.campaign_id)


def _finish_plan(db: Session, campaign_id: uuid.UUID) -> None:
    db.flush()
    c = db.get_one(Campaign, campaign_id)
    if c.status == "active" and not db.scalar(select(SocialPost.id).where(SocialPost.campaign_id == campaign_id, SocialPost.status.in_(OPEN)).limit(1)):
        c.status, c.ended_at = "completed", now(db)


def publish(db: Session, post_id: uuid.UUID) -> str:
    """Move one post forward as far as it will go. Safe to call repeatedly and from several workers."""
    if post_id not in due_ids(db, 500):
        return "not_due"
    p = db.scalar(select(SocialPost).where(SocialPost.id == post_id).with_for_update(skip_locked=True).execution_options(populate_existing=True))
    t = now(db)
    if p is None or not (p.status == "scheduled" or (p.status == "publishing" and p.next_check_at and p.next_check_at <= t)):
        return "busy"  # another worker has it
    if content_hash(payload(db, p)) != p.approved_hash:
        _fail(db, p, "The post changed after it was approved, so it was not published. Open it, check it and save it to approve the new version.")
        db.commit()
        return p.status
    timing = db.get_one(Campaign, p.campaign_id).content.get("timing")
    if p.status == "scheduled" and t - p.scheduled_at > LATE and timing in ("now", "fixed") and not p.simulated:
        _fail(db, p, "This post could not go out at the time you chose, and the news in it may be old by now, so it was not published. Edit it and choose a new time to publish it.")
        db.commit()
        return p.status
    if p.status == "scheduled" and t - p.scheduled_at > LATE and not p.simulated:
        same = list(db.scalars(select(SocialPost).where(SocialPost.campaign_id == p.campaign_id, SocialPost.scheduled_at == p.scheduled_at, SocialPost.media_id == p.media_id, SocialPost.status == "scheduled")))
        fresh = free_slots(db, 1, int(db.get_one(Campaign, p.campaign_id).content.get("per_week", 7)), moving=[p.scheduled_at])[0]
        for x in same:  # the same post on the other platform moves with it
            honest = x.approved_hash == content_hash(payload(db, x))
            x.scheduled_at = fresh
            if honest:
                x.approved_hash = content_hash(payload(db, x))
        activity(db, "campaign", f"A late {PLATFORM[p.platform]} post moved to the next free time", body=p.caption[:140], campaign_id=p.campaign_id)
        db.commit()
        return "moved"
    media = get_or_404(db, MediaAsset, p.media_id, "The picture for this post")
    spec = PostSpec(p.platform, p.format, text_for(db, p), public_media_url(media), p.alt_text, media.ai)
    try:
        api = get_adapter(db, "meta_social")
        if p.stage == "":
            _hold(db, p, 10, status="publishing")
            p.container_ref = api.create(spec)
            _hold(db, p, 10, stage="created")
        if p.stage == "finishing" and not _resolve(db, p, api, spec):
            return p.status
        if p.stage == "created":
            _hold(db, p, 2)
            state = api.state(spec, p.container_ref)
            if state == "published":
                _done(db, p, api.find(spec, p.container_ref))
            elif state == "working":
                if p.attempts >= GIVE_UP:
                    raise ProviderError(f"{PLATFORM[p.platform]} did not finish processing this {p.format} in time")
                _hold(db, p, 1, attempts=p.attempts + 1)
                return p.status
            else:
                _hold(db, p, 10, stage="finishing", attempts=0)
                try:
                    _done(db, p, api.publish(spec, p.container_ref))
                except ProviderError as e:
                    if not _uncertain(e):
                        p.stage = "created"  # refused, so nothing was posted
                        raise
                    _hold(db, p, 1, error="Waiting to hear from Meta whether this was posted")
                    return p.status
    except DomainError as e:
        if e.retryable and p.attempts < 6:
            p.attempts += 1
            p.error = e.message
            p.next_check_at = now(db) + timedelta(minutes=2 ** p.attempts)
        else:
            _fail(db, p, e.message)
    db.commit()
    return p.status


def _uncertain(e: ProviderError) -> bool:
    """True when Meta may have carried out the request although we got no clear answer."""
    return bool(e.details.get("outcome_unknown")) or int(e.details.get("http_status") or 0) >= 500


def _resolve(db: Session, p: SocialPost, api: Any, spec: PostSpec) -> bool:
    """The last call may or may not have posted. Returns True only when Meta says it is safe to try again."""
    if got := api.find(spec, p.container_ref):
        _done(db, p, got)
        db.commit()
        return False
    state = api.state(spec, p.container_ref) if p.container_ref else "unknown"
    if state == "published":
        _done(db, p, None)
        db.commit()
        return False
    if state == "ready":
        p.stage = "created"
        return True
    if p.attempts >= 3:
        _fail(db, p, f"Meta did not confirm this post, so it may already be on your {PLATFORM[p.platform]} page. Check there first. It was not posted again.")
        db.commit()
        return False
    _hold(db, p, 2, attempts=p.attempts + 1)
    return False


# ---------------------------------------------------------------- results


def refresh_insights(db: Session, limit: int = 40) -> int:
    """Read reach and engagement for posts from the last 30 days, a few times a day."""
    t, n = now(db), 0
    rows = list(db.scalars(select(SocialPost).where(SocialPost.status == "published", SocialPost.provider_ref.is_not(None), SocialPost.published_at > t - timedelta(days=30),
                                                    or_(SocialPost.metrics_at.is_(None), SocialPost.metrics_at < t - timedelta(hours=6)))
                           .order_by(SocialPost.metrics_at.asc().nulls_first()).limit(limit)))
    for p in rows:
        c = db.get_one(Campaign, p.campaign_id)
        try:
            api = get_adapter(db, "meta_social", story=f"{get_org(db).slug}:{c.name}:{p.platform}:{p.format}:{p.caption[:60]}", age_days=(t - (p.published_at or t)).total_seconds() / 86400)
            got = api.insights(p.platform, p.format, p.provider_ref or "")
        except DomainError as e:
            log.info("no insights for post %s: %s", p.id, e.code)
            p.metrics_at = t
            continue
        p.metrics = {**dict(p.metrics), **got}
        p.metrics_at = t
        n += 1
    db.flush()
    return n


def cancel_open(db: Session, campaign_id: uuid.UUID) -> None:
    db.execute(update(SocialPost).where(SocialPost.campaign_id == campaign_id, SocialPost.status.in_(("draft", "scheduled"))).values(status="cancelled"))


def upcoming(db: Session, days: int = 7) -> int:
    """How many separate posts are already on the calendar. The same post on two platforms counts once."""
    t = now(db)
    return db.scalar(select(func.count(func.distinct(SocialPost.scheduled_at))).where(SocialPost.status.in_(OPEN), SocialPost.scheduled_at.between(t, t + timedelta(days=days)))) or 0
