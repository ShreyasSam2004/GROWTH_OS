"""Leads, conversations and appointments."""
import csv
import io
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, UploadFile
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import case, func, or_, select

from growthos.agent import sales
from growthos.core.db import now, org_of
from growthos.core.errors import Conflict, DomainError, Invalid
from growthos.industries.base import get_industry
from growthos.models import (
    STAGES,
    Activity,
    Appointment,
    Campaign,
    Consent,
    Contact,
    Conversation,
    Evidence,
    FollowUp,
    Lead,
    LeadIdentity,
    Membership,
    Message,
    Suppression,
)
from growthos.routers.deps import Db, Me, Principal, dump, need
from growthos.services import appointments
from growthos.services.common import activity, audit, get_or_404, get_org, norm_email, norm_phone
from growthos.services.followups import cancel_followups
from growthos.services.leads import (
    add_evidence,
    has_consent,
    is_suppressed,
    merge_leads,
    move_stage,
    record_consent,
    suppress,
    upsert_lead,
)
from growthos.services.messaging import deliver, get_conversation
from growthos.services.scoring import score_lead

router = APIRouter(tags=["Customers"])
Seller = Annotated[Principal, Depends(need("leads"))]
Talker = Annotated[Principal, Depends(need("conversations"))]
Stage = Literal["discovered", "qualified", "contacted", "interested", "appointment", "proposal", "won", "lost"]

LEAD = ("id", "type", "name", "category", "stage", "score", "confidence", "intent", "email", "email_status", "phone", "website", "locality", "city", "source", "campaign_id", "owner_id",
        "deal_value", "tags", "timeline", "language", "created_at", "updated_at")


def _row(x: Lead) -> dict[str, Any]:
    d = x.score_detail
    return dump(x, *LEAD, next_action=d.get("next_action", ""), channel=d.get("channel", ""), explanation=d.get("explanation", ""), missing=d.get("missing", []))


def _filtered(q: Any, p: dict[str, Any]) -> Any:
    if s := (p.get("search") or "").strip():
        like = f"%{s.replace('%', '').replace('_', '')}%"
        q = q.where(or_(Lead.name.ilike(like), Lead.email.ilike(like), Lead.phone.ilike(like), Lead.locality.ilike(like), Lead.category.ilike(like)))
    for f in ("type", "stage", "intent", "source", "locality", "category"):
        if p.get(f):
            q = q.where(getattr(Lead, f) == p[f])
    for f in ("owner_id", "campaign_id", "run_id"):
        if p.get(f):
            q = q.where(getattr(Lead, f) == p[f])
    if p.get("tag"):
        q = q.where(Lead.tags.contains([p["tag"]]))
    if p.get("min_score"):
        q = q.where(Lead.score >= p["min_score"])
    return q


class Filters(BaseModel):
    search: str = Field(default="", max_length=100)
    type: Literal["b2b", "b2c"] | None = None
    stage: Stage | None = None
    intent: Literal["none", "engaged", "stated"] | None = None
    source: str | None = None
    locality: str | None = None
    category: str | None = None
    tag: str | None = None
    owner_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    min_score: int | None = Field(default=None, ge=0, le=100)


class Listing(Filters):
    sort: Literal["score", "recent", "value", "name"] = "score"
    page: int = Field(default=1, ge=1, le=10000)
    size: int = Field(default=50, ge=1, le=200)


ORDER: dict[str, Any] = {"score": Lead.score.desc(), "recent": Lead.updated_at.desc(), "value": Lead.deal_value.desc(), "name": func.lower(Lead.name)}


@router.get("/leads")
def list_leads(db: Db, _: Me, f: Annotated[Listing, Query()]) -> dict[str, Any]:
    p = f.model_dump()
    total = db.scalar(_filtered(select(func.count()).select_from(Lead), p)) or 0
    rows = db.scalars(_filtered(select(Lead), p).order_by(ORDER[f.sort], Lead.id).offset((f.page - 1) * f.size).limit(f.size))
    stages = db.execute(_filtered(select(Lead.stage, func.count(), func.sum(Lead.deal_value)), {**p, "stage": None}).group_by(Lead.stage)).all()
    return {"total": total, "leads": [_row(x) for x in rows], "stages": {s: {"count": n, "value": v} for s, n, v in stages}}


@router.get("/leads/options")
def lead_options(db: Db, _: Me) -> dict[str, Any]:
    def distinct(col: Any) -> list[str]:
        return [v for v in db.scalars(select(col).distinct().order_by(col)) if v]

    industry = get_industry(get_org(db).industry)
    segs, est = industry.segments, industry.estimator
    return {"sources": distinct(Lead.source), "localities": distinct(Lead.locality), "categories": [{"key": s.key, "label": s.label, "kind": s.kind} for s in segs],
            "tags": sorted({t for ts in db.scalars(select(Lead.tags)) for t in ts}), "stages": STAGES,
            "estimator": {"title": est.title, "fields": [vars(f) for f in est.fields]} if est else None}


class LeadIn(BaseModel):
    type: Literal["b2b", "b2c"]
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=30)
    website: str = Field(default="", max_length=300)
    address: str = Field(default="", max_length=400)
    locality: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=100)
    category: str = Field(default="", max_length=60)


def _check_contact(email: str, phone: str) -> None:
    if email and not norm_email(email):
        raise Invalid("That email address does not look right")
    if phone and not norm_phone(phone):
        raise Invalid("That phone number does not look right")


@router.post("/leads")
def add_lead(body: LeadIn, db: Db, p: Seller) -> dict[str, Any]:
    _check_contact(body.email, body.phone)
    lead, new = upsert_lead(db, {**{k: v or None for k, v in body.model_dump().items()}, "source": "manual"})
    if new:
        activity(db, "created", "Added by hand", lead_id=lead.id, actor=p.name)
    score_lead(db, lead)
    return {"id": lead.id, "created": new}


SAFE_CSV = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(v: Any) -> str:
    """Stop spreadsheet programs from running cell contents as formulas."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(SAFE_CSV) and not s.lstrip("+").isdigit() else s


@router.get("/leads/export")
def export(db: Db, p: Annotated[Principal, Depends(need("export"))], f: Annotated[Filters, Query()]) -> Response:
    cols = ("name", "type", "category", "stage", "score", "confidence", "intent", "email", "phone", "website", "locality", "city", "source", "deal_value", "tags", "created_at")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    rows = list(db.scalars(_filtered(select(Lead), f.model_dump()).order_by(Lead.created_at)))
    for x in rows:
        w.writerow([csv_safe(", ".join(x.tags) if c == "tags" else getattr(x, c)) for c in cols])
    audit(db, p.name, "leads.exported", None, count=len(rows))
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="customers.csv"'})


ALIASES = {"company": "name", "business": "name", "business name": "name", "full name": "name", "mobile": "phone", "phone number": "phone", "email address": "email",
           "area": "locality", "url": "website", "segment": "category", "notes": "note"}


@router.post("/leads/import")
def import_csv(file: UploadFile, db: Db, p: Seller, type: Literal["b2b", "b2c"] = "b2b", existing: bool = False, agreed: bool = False) -> dict[str, Any]:
    raw = file.file.read(5_000_001)
    if len(raw) > 5_000_000:
        raise Invalid("The file is larger than 5 MB")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as e:
        raise Invalid("Save the file as CSV (UTF-8) and try again") from e
    if len(rows) > 5000:
        raise Invalid("Import up to 5,000 rows at a time")
    names = {c: ALIASES.get(c.strip().lower(), c.strip().lower()) for c in reader.fieldnames or []}
    if "name" not in names.values():
        raise Invalid("The first row must include a column called name")
    created = merged = 0
    errors: list[dict[str, Any]] = []
    for i, r in enumerate(rows, 2):
        d = {names[k]: str(v).strip() for k, v in r.items() if k in names and v and str(v).strip()}
        try:
            if not d.get("name"):
                raise Invalid("Name is missing")
            _check_contact(d.get("email", ""), d.get("phone", ""))
            kind = d["type"].lower() if d.get("type", "").lower() in ("b2b", "b2c") else type
            lead, new = upsert_lead(db, {**{k: d.get(k) for k in ("name", "email", "phone", "website", "address", "locality", "city", "category")}, "type": kind, "source": "import"})
            if existing and new:
                lead.stage, lead.won_at = "won", now(db)
            if agreed and lead.email and not has_consent(db, lead.id, "email") and not is_suppressed(db, "email", lead.email):
                record_consent(db, lead, "email", True, f"import (recorded by {p.name})", "Agreed to emails, as stated by the person who imported the file")
            if d.get("note"):
                activity(db, "note", "Imported note", lead_id=lead.id, body=d["note"][:2000], actor=p.name)
            score_lead(db, lead)
            created, merged = created + new, merged + (not new)
        except DomainError as e:
            errors.append({"row": i, "message": e.message})
    audit(db, p.name, "leads.imported", None, created=created, merged=merged, errors=len(errors), agreed=agreed)
    return {"created": created, "merged": merged, "errors": errors[:50], "error_count": len(errors)}


@router.get("/leads/{lid}")
def read_lead(lid: uuid.UUID, db: Db, _: Me) -> dict[str, Any]:
    x = get_or_404(db, Lead, lid, "Customer")
    c = db.get(Campaign, x.campaign_id) if x.campaign_id else None
    consents: dict[str, Any] = {}
    for k in db.scalars(select(Consent).where(Consent.lead_id == lid).order_by(Consent.at)):
        consents[k.channel] = dump(k, "channel", "status", "source", "at")
    addresses = [a for a in (x.email, x.phone) if a]
    return {**_row(x), "address": x.address, "attributes": {k: v for k, v in x.attributes.items() if not isinstance(v, dict)}, "lost_reason": x.lost_reason, "score_detail": x.score_detail,
            "estimate": x.attributes.get("estimate"), "campaign": dump(c, "id", "name", "channel") if c else None,
            "contacts": [dump(k, "id", "name", "role", "email", "email_status", "phone", "source", "source_url", "confidence", "retrieved_at") for k in db.scalars(select(Contact).where(Contact.lead_id == lid).order_by(Contact.confidence.desc()))],
            "evidence": [dump(e, "id", "kind", "claim", "source", "source_url", "confidence", "verification", "retrieved_at") for e in db.scalars(select(Evidence).where(Evidence.lead_id == lid).order_by(Evidence.retrieved_at.desc()))],
            "history": [dump(a, "id", "type", "title", "body", "actor", "at") for a in db.scalars(select(Activity).where(Activity.lead_id == lid).order_by(Activity.at.desc(), Activity.created_at.desc()).limit(100))],
            "conversations": [dump(k, "id", "channel", "status", "subject", "last_message_at") for k in db.scalars(select(Conversation).where(Conversation.lead_id == lid).order_by(Conversation.last_message_at.desc()))],
            "appointments": [_appt(a) for a in db.scalars(select(Appointment).where(Appointment.lead_id == lid).order_by(Appointment.starts_at.desc()))],
            "follow_ups": [dump(f, "id", "channel", "step", "body", "due_at", "status", "reason") for f in db.scalars(select(FollowUp).where(FollowUp.lead_id == lid).order_by(FollowUp.due_at))],
            "consents": list(consents.values()), "suppressed": [dump(s, "channel", "reason", "created_at") for s in db.scalars(select(Suppression).where(Suppression.value.in_(addresses)))]}


class LeadEdit(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=30)
    website: str | None = Field(default=None, max_length=300)
    locality: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=60)
    timeline: str | None = Field(default=None, max_length=100)
    deal_value: Decimal | None = Field(default=None, ge=0, le=10**10)
    tags: list[Annotated[str, Field(max_length=40)]] | None = Field(default=None, max_length=20)
    owner_id: uuid.UUID | None = None
    stage: Stage | None = None
    lost_reason: str = Field(default="", max_length=300)
    attributes: dict[str, str | float | bool | None] | None = None


@router.patch("/leads/{lid}")
def edit_lead(lid: uuid.UUID, body: LeadEdit, db: Db, p: Seller) -> dict[str, Any]:
    x = get_or_404(db, Lead, lid, "Customer")
    data = body.model_dump(exclude_unset=True)
    _check_contact(data.get("email") or "", data.get("phone") or "")
    if data.get("owner_id") and not db.scalar(select(Membership.id).where(Membership.user_id == data["owner_id"])):
        raise Invalid("Choose someone on your team")
    x.updated_at = now(db)
    stage, reason, attrs = data.pop("stage", None), data.pop("lost_reason", ""), data.pop("attributes", None)
    for kind, norm in (("email", norm_email), ("phone", norm_phone)):
        if kind in data:
            value = norm(data[kind])
            if value != getattr(x, kind):
                other = db.scalar(select(LeadIdentity).where(LeadIdentity.kind == kind, LeadIdentity.value == value)) if value else None
                if other and other.lead_id != x.id:
                    raise Conflict(f"Another customer already has this {kind}. Merge the two records instead.", other_id=str(other.lead_id))
                for old in db.scalars(select(LeadIdentity).where(LeadIdentity.lead_id == x.id, LeadIdentity.kind == kind, LeadIdentity.value == getattr(x, kind))):
                    db.delete(old)
                if value and not other:
                    db.add(LeadIdentity(org_id=org_of(db), lead_id=x.id, kind=kind, value=value))
                if kind == "email":
                    x.email_status = "unknown"
            data[kind] = value
    for k, v in data.items():
        setattr(x, k, v if v is not None or k in ("owner_id", "email", "phone", "website") else getattr(x, k))
    if attrs is not None:
        x.attributes = {**x.attributes, **{k[:40]: v for k, v in attrs.items()}}
        x.attributes = {k: v for k, v in x.attributes.items() if v is not None}
    if stage:
        move_stage(db, x, stage, actor=p.name, reason=reason)
    if "owner_id" in data:
        activity(db, "assigned", "Assigned to a team member" if data["owner_id"] else "Unassigned", lead_id=x.id, actor=p.name)
    score_lead(db, x)
    return _row(x)


class NoteIn(BaseModel):
    kind: Literal["note", "call", "stated"] = "note"
    text: str = Field(min_length=1, max_length=4000)


@router.post("/leads/{lid}/notes")
def add_note(lid: uuid.UUID, body: NoteIn, db: Db, p: Seller) -> dict[str, bool]:
    x = get_or_404(db, Lead, lid, "Customer")
    if body.kind == "stated":
        add_evidence(db, x, "stated", f"Said: {body.text[:500]}", f"Recorded by {p.name}", confidence=80, verification="recorded by your team")
        x.intent = "stated"
        score_lead(db, x)
    activity(db, body.kind, {"note": "Note", "call": "Logged a call", "stated": "Recorded what the customer said"}[body.kind], lead_id=lid, body=body.text, actor=p.name)
    return {"ok": True}


class EstimateIn(BaseModel):
    inputs: dict[str, str | float | None] = Field(max_length=10)


@router.post("/leads/{lid}/estimate")
def estimate_for_lead(lid: uuid.UUID, body: EstimateIn, db: Db, p: Seller) -> dict[str, Any]:
    """Work out an estimate from figures the customer gave, for places automatic data does not cover."""
    x, org = get_or_404(db, Lead, lid, "Customer"), get_org(db)
    est = get_industry(org.industry).estimator
    if est is None:
        raise Invalid("There is no calculator for this industry")
    given = {f.key: body.inputs[f.key] for f in est.fields if body.inputs.get(f.key) not in (None, "")}
    result = est.compute(given, org.settings.get("assumptions") or {})
    x.attributes = {**x.attributes, **given, "estimate": result["raw"]}
    add_evidence(db, x, "stated", "Estimate from figures they gave: " + result["headline"], f"Entered by {p.name}", confidence=75, verification="recorded by your team")
    activity(db, "estimate", "Worked out an estimate", lead_id=x.id, body=result["headline"], actor=p.name)
    score_lead(db, x)
    return result


class ConsentIn(BaseModel):
    channel: Literal["email", "whatsapp", "phone"]
    granted: bool
    source: str = Field(min_length=3, max_length=200)


@router.post("/leads/{lid}/consent")
def set_consent(lid: uuid.UUID, body: ConsentIn, db: Db, p: Seller) -> dict[str, bool]:
    x = get_or_404(db, Lead, lid, "Customer")
    address = x.email if body.channel == "email" else x.phone
    if not body.granted and address:
        suppress(db, body.channel, address, body.source)
    else:
        record_consent(db, x, body.channel, body.granted, f"{body.source} (recorded by {p.name})")
    audit(db, p.name, "consent.recorded", x, channel=body.channel, granted=body.granted)
    return {"ok": True}


class MergeIn(BaseModel):
    other_id: uuid.UUID


@router.post("/leads/{lid}/merge")
def merge(lid: uuid.UUID, body: MergeIn, db: Db, p: Seller) -> dict[str, bool]:
    keep, drop = get_or_404(db, Lead, lid, "Customer"), get_or_404(db, Lead, body.other_id, "Customer")
    if keep.id == drop.id or keep.type != drop.type:
        raise Invalid("Choose two different records of the same type")
    audit(db, p.name, "lead.merged", keep, merged=str(drop.id))
    merge_leads(db, keep, drop)
    score_lead(db, keep)
    return {"ok": True}


@router.delete("/leads/{lid}")
def delete_lead(lid: uuid.UUID, db: Db, p: Annotated[Principal, Depends(need("export"))], forget: bool = True) -> dict[str, bool]:
    """Erase a customer. Their address stays on the do-not-contact list so they are not contacted again by accident."""
    x = get_or_404(db, Lead, lid, "Customer")
    if forget:
        for channel, address in (("email", x.email), ("phone", x.phone), ("whatsapp", x.phone)):
            if address:
                suppress(db, channel, address, "record erased")
    db.delete(x)
    audit(db, p.name, "lead.deleted", None, id=str(lid))
    return {"ok": True}


# ---------------------------------------------------------------- conversations


@router.get("/conversations")
def conversations(db: Db, _: Me, channel: str = "", state: Literal["all", "waiting", "human", "ai"] = "all", search: str = "") -> list[dict[str, Any]]:
    last = select(Message.body, Message.sender).where(Message.conversation_id == Conversation.id, Message.status != "draft").order_by(Message.at.desc(), Message.created_at.desc()).limit(1).lateral()
    q = select(Conversation, Lead.name, last.c.body, last.c.sender).outerjoin(Lead, Lead.id == Conversation.lead_id).outerjoin(last, last.c.body.is_not(None))
    if channel:
        q = q.where(Conversation.channel == channel)
    if state == "waiting":
        q = q.where(Conversation.unread > 0)
    elif state != "all":
        q = q.where(Conversation.status == state)
    if search.strip():
        q = q.where(Lead.name.ilike(f"%{search.strip()[:80]}%"))
    q = q.order_by(case((Conversation.unread > 0, 0), else_=1), Conversation.last_message_at.desc()).limit(200)
    return [dump(c, "id", "channel", "status", "language", "unread", "subject", "last_message_at", "lead_id", name=n or "Website visitor", preview=(b or "")[:140], last_sender=s) for c, n, b, s in db.execute(q)]


@router.get("/conversations/{cid}")
def read_conversation(cid: uuid.UUID, db: Db, _: Me) -> dict[str, Any]:
    c = get_or_404(db, Conversation, cid, "Conversation")
    lead = db.get(Lead, c.lead_id) if c.lead_id else None
    msgs = db.scalars(select(Message).where(Message.conversation_id == cid).order_by(Message.at, Message.created_at).limit(500))
    rows = [dump(m, "id", "direction", "sender", "body", "subject", "status", "error", "at", "simulated") for m in msgs]
    return dump(c, "id", "channel", "status", "language", "unread", "subject", "last_message_at", "last_inbound_at", lead=_row(lead) if lead else None,
                messages=[m for m in rows if m["status"] != "draft"], draft=next((m for m in reversed(rows) if m["status"] == "draft"), None))


@router.post("/conversations/{cid}/read")
def mark_read(cid: uuid.UUID, db: Db, _: Talker) -> dict[str, bool]:
    get_or_404(db, Conversation, cid, "Conversation").unread = 0
    return {"ok": True}


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    key: str = Field(min_length=8, max_length=64)  # made by the browser so a double click sends once
    draft_id: uuid.UUID | None = None


@router.post("/conversations/{cid}/reply")
def reply(cid: uuid.UUID, body: ReplyIn, db: Db, p: Talker) -> dict[str, Any]:
    c = db.scalar(select(Conversation).where(Conversation.id == cid).with_for_update()) or get_or_404(db, Conversation, cid, "Conversation")
    c.unread = 0
    if c.channel != "email":
        c.status = "human"  # a person replying means the assistant steps back
    lead = db.get(Lead, c.lead_id) if c.lead_id else None
    if body.draft_id and (d := db.get(Message, body.draft_id)) and d.status == "draft" and d.conversation_id == cid:
        db.delete(d)
        db.flush()
    if lead:
        cancel_followups(db, lead.id, "A person replied")
    m = sales.send_reply(db, c, body.text.strip(), key=f"human:{cid}:{body.key}", sender="human")
    if m.status in ("failed", "skipped"):
        raise Conflict(m.error or "The message could not be sent")
    return dump(m, "id", "status", "body", "at")


class ModeIn(BaseModel):
    status: Literal["ai", "human", "closed"]


@router.post("/conversations/{cid}/status")
def conversation_status(cid: uuid.UUID, body: ModeIn, db: Db, p: Talker) -> dict[str, bool]:
    c = get_or_404(db, Conversation, cid, "Conversation")
    c.status = body.status
    if body.status != "ai" and c.lead_id:
        cancel_followups(db, c.lead_id, "A person has taken over" if body.status == "human" else "Conversation closed")
    if body.status == "closed":
        c.unread = 0
    if c.lead_id:
        activity(db, "conversation", {"ai": "Handed back to the assistant", "human": "Took over the conversation", "closed": "Closed the conversation"}[body.status], lead_id=c.lead_id, actor=p.name)
    return {"ok": True}


class SendIn(BaseModel):
    channel: Literal["email", "whatsapp"]
    subject: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=5000)
    key: str = Field(min_length=8, max_length=64)


@router.post("/leads/{lid}/message")
def message_lead(lid: uuid.UUID, body: SendIn, db: Db, p: Talker) -> dict[str, Any]:
    from growthos.services.messaging import queue_message

    x = get_or_404(db, Lead, lid, "Customer")
    if body.channel == "email" and not body.subject.strip():
        raise Invalid("Add a subject")
    address = (x.email if body.channel == "email" else x.phone) or ""
    conv = get_conversation(db, channel=body.channel, external_id=address, lead_id=x.id, subject=body.subject) if address else None
    m = deliver(db, queue_message(db, lead=x, channel=body.channel, body=body.text, subject=body.subject, key=f"direct:{lid}:{body.key}", sender="human", conversation_id=conv.id if conv else None))
    if m.status in ("failed", "skipped", "bounced"):
        raise Conflict(m.error or "The message could not be sent")
    return {"status": m.status}


# ---------------------------------------------------------------- appointments


def _appt(a: Appointment, **extra: Any) -> dict[str, Any]:
    return dump(a, "id", "lead_id", "kind", "starts_at", "ends_at", "status", "notes", "calendar_status", "booked_by", **extra)


@router.get("/appointments")
def list_appointments(db: Db, _: Me, start: AwareDatetime | None = None, end: AwareDatetime | None = None) -> list[dict[str, Any]]:
    q = select(Appointment, Lead.name, Lead.phone, Lead.locality).join(Lead, Lead.id == Appointment.lead_id).where(Appointment.status != "cancelled").order_by(Appointment.starts_at).limit(300)
    if start:
        q = q.where(Appointment.ends_at >= start)
    if end:
        q = q.where(Appointment.starts_at < end)
    return [_appt(a, lead=n, phone=ph, locality=loc) for a, n, ph, loc in db.execute(q)]


@router.get("/slots")
def slots(db: Db, _: Me, days: int = 7) -> list[dict[str, Any]]:
    return appointments.available_slots(db, days=max(1, min(days, 30)))


class BookIn(BaseModel):
    lead_id: uuid.UUID
    start: datetime
    notes: str = Field(default="", max_length=1000)


@router.post("/appointments")
def book(body: BookIn, db: Db, p: Seller) -> dict[str, Any]:
    lead = get_or_404(db, Lead, body.lead_id, "Customer")
    return _appt(appointments.book(db, lead, body.start, key=f"manual:{lead.id}:{body.start.isoformat()}", by="human", notes=body.notes))


class ApptEdit(BaseModel):
    status: Literal["completed", "no_show", "cancelled"]


@router.patch("/appointments/{aid}")
def edit_appointment(aid: uuid.UUID, body: ApptEdit, db: Db, p: Seller) -> dict[str, Any]:
    a = get_or_404(db, Appointment, aid, "Appointment")
    if body.status == "cancelled":
        appointments.cancel(db, a, actor=p.name)
    else:
        if a.status != "booked":
            raise Conflict("This appointment is already closed")
        a.status = body.status
        activity(db, "appointment", f"{a.kind} {'completed' if body.status == 'completed' else 'missed by the customer'}", lead_id=a.lead_id, actor=p.name)
    db.flush()
    return _appt(a)


