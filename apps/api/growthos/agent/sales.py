"""Inbound sales assistant for website chat and WhatsApp.

The model chooses what to say; tools do anything that matters. Estimates, slots and bookings always come
from deterministic services, and a reply that quotes a price we cannot trace is replaced.
"""
import json
import logging
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters.registry import org_mode
from growthos.agent.llm import UNTRUSTED_RULE, get_llm, untrusted
from growthos.core.db import now, org_of
from growthos.core.errors import DomainError, Invalid
from growthos.industries.base import get_industry
from growthos.models import Conversation, Lead, Message
from growthos.services import appointments, knowledge
from growthos.services.common import activity, charge, get_org
from growthos.services.followups import cancel_followups, schedule
from growthos.services.leads import capture_lead, record_consent, suppress
from growthos.services.messaging import deliver, is_opt_out, queue_message
from growthos.services.scoring import score_lead

log = logging.getLogger(__name__)
MAX_STEPS = 6
CONSENT_WORDING = "Shared their contact details in chat to be contacted about this enquiry."


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchKnowledge(Strict):
    """Search the business's approved facts. Use before answering any question about products, prices, policies or service."""
    query: str


class SaveDetails(Strict):
    """Save what the customer told you. Only include details they actually stated."""
    name: str = ""
    phone: str = ""
    email: str = ""
    locality: str = ""
    requirement: str = ""
    timeline: str = ""
    is_business: bool | None = None
    company: str = ""
    whatsapp_opt_in: bool | None = Field(default=None, description="True only if they clearly agreed to WhatsApp updates")
    attributes: dict[str, Any] = Field(default_factory=dict, description="Answers to qualifying questions and estimate inputs")


class GetEstimate(Strict):
    """Calculate an indicative estimate. Never work out prices, sizes or savings yourself."""
    inputs: dict[str, Any]


class ListSlots(Strict):
    """Get real available appointment times."""
    days: int = Field(default=7, ge=1, le=14)


class BookSlot(Strict):
    """Book a time returned by list_slots, after the customer chose it and shared a phone number or email."""
    start: str


class HandOff(Strict):
    """Pass the conversation to a person: when asked, for complaints, for binding quotes, or when you cannot help."""
    reason: str


TOOLS: dict[str, type[Strict]] = {"search_knowledge": SearchKnowledge, "save_details": SaveDetails, "get_estimate": GetEstimate,
                                  "list_slots": ListSlots, "book_slot": BookSlot, "hand_off": HandOff}

SYSTEM = """You are the sales assistant for {name}, replying to a customer in {channel}. Say you are an AI assistant if asked.

How to help:
- Reply in the customer's language ({language}). Support English and Tamil. Keep replies under 80 words, in plain sentences.
- Answer factual questions only from search_knowledge results. If nothing relevant comes back, say you will check and offer a person.
- Learn what they need one question at a time. Save details as they share them.
- Never state a price, saving, size or subsidy unless it came from a tool in this conversation. Call estimates indicative.
- Suggest a {appointment} once you understand the need. Offer up to three real times. Ask for a name and phone number before booking.
- Ask before sending WhatsApp updates. Never ask for identity documents, payment details or health history.
- {untrusted}

CONTEXT_JSON: {context}"""


def tool_schemas(industry: Any) -> list[dict[str, Any]]:
    out = []
    for name, model in TOOLS.items():
        if name == "get_estimate" and not industry.estimator:
            continue
        schema = model.model_json_schema()
        schema.pop("title", None)
        out.append({"name": name, "description": schema.pop("description"), "input_schema": schema})
    return out


class Assistant:
    def __init__(self, db: Session, conv: Conversation) -> None:
        self.db, self.conv = db, conv
        self.org = get_org(db)
        self.industry = get_industry(self.org.industry)
        self.state: dict[str, Any] = dict(conv.state)
        self.seen: list[str] = []  # everything a price could legitimately come from

    # -- tools

    def run_tool(self, name: str, raw: dict[str, Any]) -> dict[str, Any]:
        try:
            args = TOOLS[name].model_validate(raw)
            result = getattr(self, f"_{name}")(args)
        except KeyError:
            result = {"error": f"Unknown tool {name}"}
        except ValidationError as e:
            result = {"error": f"Invalid input: {e.errors()[0]['msg']}"}
        except DomainError as e:
            result = {"error": e.message}
        self.seen.append(json.dumps(result, ensure_ascii=False, default=str))
        return result

    def _search_knowledge(self, a: SearchKnowledge) -> dict[str, Any]:
        return {"results": [{"title": r["title"], "content": r["content"]} for r in knowledge.search(self.db, a.query, limit=3)]}

    def _save_details(self, a: SaveDetails) -> dict[str, Any]:
        d = {**self.state.get("details", {}), **{k: v for k, v in a.model_dump(exclude={"attributes", "whatsapp_opt_in"}).items() if v not in ("", None)}}
        attrs = {**self.state.get("attributes", {}), **{str(k)[:40]: v for k, v in a.attributes.items() if isinstance(v, str | int | float | bool)}}
        self.state |= {"details": d, "attributes": attrs}
        if self.conv.channel == "whatsapp":
            d.setdefault("phone", self.conv.external_id)
        lead = self._lead()
        if lead is None and (d.get("phone") or d.get("email")):
            business = bool(d.get("is_business"))
            lead, _ = capture_lead(self.db, {
                "type": "b2b" if business else "b2c", "name": (d.get("company") if business else "") or d.get("name") or "Website visitor",
                "phone": d.get("phone"), "email": d.get("email"), "locality": d.get("locality", ""), "city": (self.state.get("city") or ""),
                "source": f"{self.conv.channel}_chat", "campaign_id": self.conv.campaign_id, "attributes": attrs, "timeline": d.get("timeline", ""),
                "language": self.conv.language}, consent={"phone": bool(d.get("phone")), "email": bool(d.get("email"))}, wording=CONSENT_WORDING,
                requirement=d.get("requirement", ""))
            self.conv.lead_id = lead.id
            for m in self.db.scalars(select(Message).where(Message.conversation_id == self.conv.id, Message.lead_id.is_(None))):
                m.lead_id = lead.id
        elif lead is not None:
            lead.attributes = {**lead.attributes, **attrs}
            for f in ("timeline", "locality"):
                if d.get(f):
                    setattr(lead, f, d[f])
            if d.get("name") and lead.name in ("Website visitor", "Unnamed enquiry", "WhatsApp contact"):
                lead.name = d["name"]
            if d.get("requirement"):
                lead.intent = "stated"
            score_lead(self.db, lead)
        if lead is not None and a.whatsapp_opt_in is not None and lead.phone:
            record_consent(self.db, lead, "whatsapp", a.whatsapp_opt_in, f"{self.conv.channel}_chat", "Agreed to WhatsApp updates in chat")
        return {"saved": True, "has_contact": lead is not None}

    def _get_estimate(self, a: GetEstimate) -> dict[str, Any]:
        est = self.industry.estimator
        if est is None:
            raise Invalid("Estimates are not available for this business")
        result = est.compute(a.inputs, self.org.settings.get("assumptions") or {})
        self.state["estimate"] = result["raw"]
        self.state["attributes"] = {**self.state.get("attributes", {}), **{k: v for k, v in a.inputs.items() if isinstance(v, str | int | float)}}
        if lead := self._lead():
            lead.attributes = {**lead.attributes, **self.state["attributes"], "estimate": result["raw"]}
            activity(self.db, "estimate", result["headline"], lead_id=lead.id, actor="ai", body=result["disclaimer"])
            score_lead(self.db, lead)
        return {k: result[k] for k in ("headline", "figures", "assumptions", "missing", "disclaimer")}

    def _list_slots(self, a: ListSlots) -> dict[str, Any]:
        slots = appointments.available_slots(self.db, days=a.days)
        # Spread the offer over different days rather than three hours in a row.
        picked, days = [], set()
        for s in slots:
            if s["start"][:10] not in days:
                days.add(s["start"][:10])
                picked.append(s)
            if len(picked) == 3:
                break
        self.state["offered"] = picked
        return {"slots": picked}

    def _book_slot(self, a: BookSlot) -> dict[str, Any]:
        lead = self._lead()
        if lead is None:
            raise Invalid("Ask for a name and phone number first")
        try:
            start = datetime.fromisoformat(a.start)
        except ValueError as e:
            raise Invalid("Use a start time returned by list_slots") from e
        appt = appointments.book(self.db, lead, start, key=f"chat:{self.conv.id}:{a.start}", notes=self.state.get("details", {}).get("requirement", ""))
        label = next((s["label"] for s in self.state.get("offered", []) if s["start"] == a.start), appt.starts_at.isoformat())
        self.state["booked"] = {"start": a.start, "label": label}
        return {"booked": True, "when": label, "type": appt.kind}

    def _hand_off(self, a: HandOff) -> dict[str, Any]:
        self.conv.status = "human"
        self.conv.unread += 1
        if self.conv.lead_id:
            cancel_followups(self.db, self.conv.lead_id, "A person has taken over")
        activity(self.db, "handoff", "Customer needs a person", lead_id=self.conv.lead_id, body=a.reason, actor="ai")
        return {"handed_off": True}

    def _lead(self) -> Lead | None:
        return self.db.get(Lead, self.conv.lead_id) if self.conv.lead_id else None

    # -- conversation

    def reply(self) -> str:
        llm = get_llm(org_mode(self.db))
        history = list(self.db.scalars(select(Message).where(Message.conversation_id == self.conv.id, Message.status != "draft")
                                       .order_by(Message.at.desc(), Message.created_at.desc()).limit(20)))[::-1]
        lead = self._lead()
        est = self.industry.estimator
        context = {
            "language": self.conv.language, "known": self.state.get("details", {}), "attributes": self.state.get("attributes", {}),
            "has_contact": lead is not None, "offered_slots": self.state.get("offered", []), "booked": self.state.get("booked"),
            "estimate_given": bool(self.state.get("estimate")), "qualifying_questions": [list(q) for q in self.industry.qualifying],
            "estimator_fields": [{"key": f.key, "label": f.label, "label_ta": f.label_ta, "required": f.required} for f in est.fields] if est else [],
            "appointment": {"en": self.industry.appointment_label, "ta": self.industry.appointment_label_ta}}
        system = SYSTEM.format(name=self.org.name, channel="website chat" if self.conv.channel == "web" else "WhatsApp",
                               language="Tamil" if self.conv.language == "ta" else "English", appointment=self.industry.appointment_label.lower(),
                               untrusted=UNTRUSTED_RULE, context=json.dumps(context, ensure_ascii=False, default=str))
        messages: list[dict[str, Any]] = []
        for m in history:
            self.seen.append(m.body)
            messages.append({"role": "user", "content": untrusted("customer", m.body)} if m.direction == "in" else {"role": "assistant", "content": m.body})
        while messages and messages[0]["role"] == "assistant":
            messages.pop(0)
        tools = tool_schemas(self.industry)
        for _ in range(MAX_STEPS):
            turn = llm.turn(system, messages, tools)
            charge(self.db, "ai", "sales_assistant", turn.usage.cost, simulated=llm.simulated)
            if not turn.tool_uses:
                self.conv.state = self.state
                return self._safe(turn.text)
            messages.append({"role": "assistant", "content": turn.raw})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(self.run_tool(u.name, u.input), ensure_ascii=False, default=str)}
                for u in turn.tool_uses]})
        self._hand_off(HandOff(reason="The assistant could not finish this request"))
        self.conv.state = self.state
        return FALLBACK[self.conv.language]

    def _safe(self, text: str) -> str:
        """Refuse to send rupee amounts that no tool, fact or customer message contains."""
        known = {_digits(x) for x in re.findall(r"(?:₹|Rs\.?|INR)\s?[\d,.]+|\b\d[\d,.]*\b", " ".join(self.seen))}
        quoted = {_digits(x) for x in re.findall(r"(?:₹|Rs\.?|INR)\s?[\d,.]+", text)}
        if quoted - known:
            log.warning("assistant quoted an unsupported amount")
            self._hand_off(HandOff(reason="The assistant was about to quote a price it could not verify"))
            return FALLBACK[self.conv.language]
        return text or FALLBACK[self.conv.language]


FALLBACK = {"en": "I want to get this right, so I have asked a colleague to join. They will reply here shortly.",
            "ta": "சரியான தகவலைத் தர, எங்கள் குழுவினரை அழைத்துள்ளேன். அவர்கள் விரைவில் இங்கே பதிலளிப்பார்கள்."}
OPTED_OUT = {"en": "Understood. We will not message you again.", "ta": "சரி. இனி உங்களுக்குச் செய்தி அனுப்ப மாட்டோம்."}


def _digits(v: str) -> str:
    return re.sub(r"\D", "", v.rstrip(".").removesuffix(".00"))


def is_tamil(text: str) -> bool:
    return any("\u0b80" <= ch <= "\u0bff" for ch in text)


def handle_message(db: Session, conv: Conversation, text: str, *, external_id: str) -> Message | None:
    """Store a customer's message and, if the AI is in charge, answer it. Duplicate deliveries are ignored."""
    key = f"in:{external_id}"
    if db.scalar(select(Message.id).where(Message.idempotency_key == key)):
        return None
    text = text.strip()[:2000]
    if is_tamil(text):
        conv.language = "ta"
    db.add(Message(org_id=org_of(db), conversation_id=conv.id, lead_id=conv.lead_id, campaign_id=conv.campaign_id, direction="in", channel=conv.channel,
                   sender="customer", body=text, status="received", idempotency_key=key, at=now(db), simulated=org_mode(db) == "demo"))
    conv.last_message_at = conv.last_inbound_at = now(db)
    db.flush()
    if conv.lead_id:
        cancel_followups(db, conv.lead_id, "Customer replied")
    if conv.channel == "whatsapp" and is_opt_out(text):
        if conv.lead_id:
            suppress(db, "whatsapp", conv.external_id, "asked to stop on WhatsApp")
        conv.status = "closed"
        return None
    if conv.status == "human":
        conv.unread += 1
        return None
    if conv.status == "closed":
        conv.status = "ai"
    if get_org(db).automation_paused:
        conv.status = "human"
        conv.unread += 1
        return None
    try:
        body = Assistant(db, conv).reply()
    except DomainError as e:
        # A broken AI provider must not lose the customer: hand over to a person.
        log.warning("assistant unavailable: %s", e.code)
        conv.status, body = "human", FALLBACK[conv.language]
        conv.unread += 1
    return send_reply(db, conv, body, key=f"reply:{external_id}", sender="ai")


def receive_whatsapp(db: Session, phone: str, name: str, text: str, external_id: str, campaign_id: Any = None) -> Conversation:
    from growthos.services.leads import upsert_lead
    from growthos.services.messaging import get_conversation

    lead, _ = upsert_lead(db, {"type": "b2c", "name": name or "WhatsApp contact", "phone": phone, "source": "whatsapp", "intent": "engaged", "campaign_id": campaign_id})
    conv = get_conversation(db, channel="whatsapp", external_id=phone, lead_id=lead.id, campaign_id=campaign_id)
    handle_message(db, conv, text, external_id=external_id)
    schedule_inbound_followup(db, conv)
    return conv


def send_reply(db: Session, conv: Conversation, body: str, *, key: str, sender: str) -> Message:
    if conv.channel == "web":  # the visitor's browser reads it from us
        m = Message(org_id=org_of(db), conversation_id=conv.id, lead_id=conv.lead_id, direction="out", channel="web", sender=sender, body=body, status="sent",
                    idempotency_key=key, at=now(db), simulated=org_mode(db) == "demo")
        db.add(m)
        conv.last_message_at = now(db)
        db.flush()
        return m
    lead = db.get(Lead, conv.lead_id) if conv.lead_id else None
    if lead is None:
        raise Invalid("This conversation is not linked to a customer")
    msg = queue_message(db, lead=lead, channel=conv.channel, body=body, key=key, conversation_id=conv.id, sender=sender, to=conv.external_id,
                        subject=f"Re: {conv.subject}" if conv.channel == "email" and conv.subject else "")
    return deliver(db, msg)


def schedule_inbound_followup(db: Session, conv: Conversation) -> None:
    """If an interested customer goes quiet, check in twice. Needs opt-in and the owner's setting."""
    from datetime import timedelta

    org = get_org(db)
    if not org.settings.get("auto_follow_up", True) or conv.status != "ai" or conv.state.get("booked") or not conv.lead_id:
        return
    lead = db.get(Lead, conv.lead_id)
    from growthos.services.leads import has_consent

    if lead is None or not lead.phone or not has_consent(db, lead.id, "whatsapp"):
        return
    first = lead.name.split()[0]
    for step, (days, en, ta) in enumerate((
            (1, f"Hi {first}, this is {org.name}. Would you like to pick a time for a visit? Reply here and I will share what is free.",
             f"வணக்கம் {first}, {org.name}. நேரில் பார்க்க ஒரு நேரத்தைத் தேர்வு செய்யலாமா? இங்கே பதிலளியுங்கள்."),
            (4, f"Hi {first}, checking in once more about your enquiry with {org.name}. Reply STOP and we will not message again.",
             f"வணக்கம் {first}, உங்கள் விசாரணை பற்றி மீண்டும் கேட்கிறோம். வேண்டாமெனில் STOP என பதிலளியுங்கள்.")), 1):
        schedule(db, lead_id=lead.id, channel="whatsapp", step=step, due_at=now(db) + timedelta(days=days), body=ta if conv.language == "ta" else en,
                 conversation_id=conv.id)


