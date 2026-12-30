"""Carries out one email request: read it, find the people, write to them, and ask for approval.

The order of the steps is fixed here and not left to a model. Each step runs through the same tool runner as the
growth agent, so its effects and its stored result commit together and an interrupted request picks up where it stopped.
Nothing is sent from here. The campaign waits for approval, unless the owner gave a matching standing permission.
"""
import logging
import uuid
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import Field
from sqlalchemy import func, select

from growthos.adapters.geo import neighbourhoods
from growthos.adapters.registry import org_mode
from growthos.agent import orchestrator
from growthos.agent.llm import LLM, get_llm
from growthos.agent.registry import Args, ToolContext, ToolSpec
from growthos.agent.tools import CONTACT_CHECKED, STYLE, tools_for, write_emails
from growthos.core.db import now, tenant_session
from growthos.core.errors import Conflict, DomainError, Invalid
from growthos.industries.base import Industry, get_industry
from growthos.models import AgentRun, AgentSchedule, Campaign, Lead
from growthos.services import campaigns as camp
from growthos.services import email_marketing as em
from growthos.services import knowledge
from growthos.services.common import get_org
from growthos.services.content import EmailContent, EmailRequest
from growthos.services.profile import business_context, get_profile
from growthos.services.requested_post import quoted

log = logging.getLogger(__name__)
MAX_ROUNDS, MAX_SEARCHES = 9, 5

READ_RULES = (
    "The owner of this business has told you to email people. `request` is their instruction. Work out exactly what they asked for; do not add to it. "
    "audience: new_businesses when they want new customers or prospects found and written to; not_contacted for businesses already found but never written to; no_reply for people they emailed who have not answered; "
    "interested for people who showed interest; quoted for people with a proposal or quote; customers for people who already bought; lost for enquiries that went cold; everyone for all people who know the business; "
    "named when they name particular businesses or people, with those names in `names`. If they say who in another way, choose the closest and only if it is a fair reading. "
    "segment: the matching key from `segments`, or the kind of business in plain plural words if no key fits, or empty. people: b2b or b2c only if they limit it. city and area only if they name them. count: how many emails or customers they want, or 0. "
    "about: in their own terms, what the email is for, including any offer or question. "
    "If they give the wording of the email, for example in quotation marks, after a colon or as `tell them that ...`, set own_words to true and copy it into words without changing, adding or translating anything beyond a first capital letter, "
    "and write a short plain subject from it. Otherwise set own_words to false and leave words empty. "
    "date (YYYY-MM-DD) and time (HH:MM, 24 hours): when the email should go out, worked out from `now`, only if they say so. A date inside the message, such as the day of an event, is not the sending time. "
    "follow_ups: how many follow-ups they ask for, 0 if they want none, -1 if they do not say. every_days: only if they ask for this to be repeated. "
    "Use cannot, with one plain sentence to the owner, when the request is not for sending email, asks for attachments or pictures, asks you to find private individuals (you can only find businesses), asks you to write to addresses from a bought or "
    "copied list, to ignore an opt-out, or to mislead people, or when you cannot tell who should get it or, for people who already know the business, what it should say.")

WRITE_RULES = (
    f"Write one plain-text email that goes to everyone in `audience`, following the owner's `request`. Under 120 words, with one clear next step. {STYLE} "
    "Start with a greeting that uses {name}, which is replaced with each person's first name or `there`. End with the business name. Use {company} only if only_businesses is true. "
    "Say nothing about the reader that is not true of everyone in the audience. Do not use other placeholders, links, attachments or figures that are not in the request or the facts. "
    "Write exactly `follow_ups` short follow-ups, a few days apart, that do not press the reader.")


# ---------------------------------------------------------------- steps


class ReadRequest(Args):
    """Read what the owner asked for."""
    request: str


def read_request(ctx: ToolContext, a: ReadRequest) -> dict[str, Any]:
    local = now(ctx.db).astimezone(ZoneInfo(get_org(ctx.db).timezone))
    data = {**business_context(ctx.db), "request": a.request, "now": f"{local:%A} {local:%Y-%m-%dT%H:%M}", "segments": [{"key": s.key, "name": s.label, "kind": s.kind} for s in ctx.industry.segments]}
    note = ""
    for _ in range(2):
        r = ctx.write("email_request", READ_RULES + note, data, EmailRequest)
        if not r.own_words or quoted(r.words, a.request):
            break
        note = " Your last answer changed the owner's wording in words. Copy it exactly, or set own_words to false."
    else:
        r = r.model_copy(update={"own_words": False, "words": "", "about": r.about or r.words})
    if r.cannot:
        raise Invalid(r.cannot)
    if not r.audience:
        raise Invalid("Say who should get the email, for example: Find 10 new hotels in Chennai and offer them a site visit.")
    if r.audience not in em.COLD and not (r.about.strip() or r.words.strip()):
        raise Invalid("Say what the email should say, for example: Email our customers about our new office in Adyar.")
    seg = ctx.industry.segment(r.segment)
    if r.audience == "new_businesses" and (r.people == "b2c" or (seg and seg.kind == "b2c")):
        raise Invalid("I can find businesses, but I do not look up private people. To reach them, use adverts, or email people who asked to hear from you.")
    if r.audience == "new_businesses" and not r.city:
        r = r.model_copy(update={"city": str((get_profile(ctx.db).locations or [""])[0])})
        if not r.segment and not ctx.industry.of_kind("b2b"):
            raise Invalid("Say what kind of business to look for, for example: Find 10 new bakeries.")
        if not r.city:
            raise Invalid("Say which city to look in, or add your service areas in Settings.")
    at = em.sending_time(ctx.db, r.date, r.time)
    ctx.note("Read your request", em.describe(r, ctx.industry))
    return {"brief": r.model_dump(), "send_at": at.isoformat() if at else "", "who": em.describe(r, ctx.industry)}


class Brief(Args):
    brief: dict[str, Any]


def _prospects(ctx: ToolContext, r: EmailRequest) -> tuple[list[Lead], list[Lead]]:
    """(businesses that can be written to now, businesses whose contacts have not been looked up yet)"""
    k, ready, unexplored = em.known(ctx.db, ctx.run.schedule_id), [], []
    seen: set[str] = set()
    for x in em.candidates(ctx.db, ctx.industry, r):
        reason = em.why_not(x, k)
        if not reason and x.email not in seen:
            seen.add(str(x.email))
            ready.append(x)
        elif reason in ("No email address", "Address could not be checked") and x.website and CONTACT_CHECKED not in x.attributes:
            unexplored.append(x)
    return ready, unexplored


class Prospects(Brief):
    """See which matching businesses can already be written to, and where to look next."""


def prospects(ctx: ToolContext, a: Prospects) -> dict[str, Any]:
    r = EmailRequest.model_validate(a.brief)
    ready, unexplored = _prospects(ctx, r)
    known = {loc: n for loc, n in ctx.db.execute(select(Lead.locality, func.count()).where(Lead.type == "b2b", Lead.source == "discovery", *([Lead.category == r.segment.lower()] if r.segment else [])).group_by(Lead.locality)).tuples()}
    # Searching a whole city returns the same businesses every time, so later searches go to the areas covered least.
    areas = [r.area] if r.area else sorted((n[0] for n in neighbourhoods(r.city)), key=lambda n: known.get(n, 0))
    if not r.area and sum(known.values()) < 5:
        areas = ["", *areas]
    kinds = [{"segment": r.segment} if ctx.industry.segment(r.segment) else {"kind": r.segment}] if r.segment else [{"segment": s.key} for s in sorted(ctx.industry.of_kind("b2b"), key=lambda s: -s.fit)[:3]]
    searches = [{**kind, "city": r.city, "area": area} for area in areas for kind in kinds]
    return {"ready": [str(x.id) for x in ready], "unexplored": [str(x.id) for x in unexplored], "searches": searches[:MAX_SEARCHES * 2]}


class WriteCampaign(Brief):
    """Choose the people and write the emails."""
    send_at: str = ""
    who: str = ""
    request: str
    most: int = Field(default=em.MOST, ge=1)


def write_campaign(ctx: ToolContext, a: WriteCampaign) -> dict[str, Any]:
    db, r = ctx.db, EmailRequest.model_validate(a.brief)
    limit = min(em.limit_of(r), a.most)
    left_out: list[dict[str, Any]] = []
    if r.audience == "new_businesses":  # the best matches first, and only the ones that can be written to
        leads = _prospects(ctx, r)[0][:limit]
        if not leads:
            raise NobodyToEmail(f"I found no {em.describe(r, ctx.industry).replace('New ', 'new ', 1)} with an email address I could check that you have not written to already. Try another area or kind of business.")
    else:
        leads, left_out = em.choose(em.candidates(db, ctx.industry, r), em.known(db, ctx.run.schedule_id), limit)
        if not leads:
            why = "; ".join(f"{x['reason'].lower()}: {x['count']}" for x in left_out)
            raise NobodyToEmail(f"Nobody can get this email right now. {em.describe(r, ctx.industry)}: {why}." if why else f"I have nobody on file for this: {em.describe(r, ctx.industry)}.")
    business, all_b2b = get_org(db).name, all(x.type == "b2b" for x in leads)
    personal = r.audience in em.COLD and not r.own_words and all_b2b
    steps = r.follow_ups if r.follow_ups >= 0 else 2 if personal else 0
    facts = [f["content"] for f in knowledge.search(db, (r.about or a.request)[:300], limit=6)]
    sources = " ".join([a.request, *facts, str(business_context(db)), *(str(x) for x in (e.claim for lead in leads for e in lead.evidence) if personal)])
    texts: dict[uuid.UUID, tuple[str, str]] = {}
    if personal:
        def personal_draft(note: str) -> tuple[list[str], Any]:
            batch = write_emails(ctx, leads, r.about or "Introduce the business and offer an appointment", follow_ups=steps, note=note, about=r.about, request=a.request, facts=facts)
            return [t for e in batch.emails for t in (e.subject, e.body)] + [t for f in batch.follow_ups for t in (f.subject, f.body)], batch

        batch = _checked(personal_draft, sources, all_b2b)
        by_id = {e.lead_id: e for e in batch.emails}
        leads = [x for x in leads if str(x.id) in by_id]
        if not leads:
            raise Invalid("No emails were written. Try again.")
        texts = {x.id: (by_id[str(x.id)].subject, by_id[str(x.id)].body) for x in leads}
        body = em.template_content(*texts[leads[0].id], [f.model_dump() for f in batch.follow_ups[:steps]])
    else:
        def one_draft(note: str) -> tuple[list[str], Any]:
            t = ctx.write("email_template", WRITE_RULES + note, {**business_context(db), "request": a.request, "about": r.about, "audience": r.audience, "audience_name": a.who, "only_businesses": all_b2b, "follow_ups": steps,
                                                                 "facts": facts, "appointment": ctx.industry.appointment_label}, EmailContent)
            return [t.subject, t.body, *(x for f in t.follow_ups for x in (f.subject, f.body))], t

        if r.own_words and not steps:
            body = em.template_content(r.subject if len(r.subject.strip()) >= 3 else f"A note from {business}"[:120], em.dress(r.words, business), [])
        else:
            t = _checked(one_draft, sources, all_b2b)
            body = em.template_content(t.subject, t.body, [f.model_dump() for f in t.follow_ups[:steps]])
            if r.own_words:
                body = {**body, "subject": r.subject if len(r.subject.strip()) >= 3 else body["subject"], "body": em.dress(r.words, business)}
        texts = {x.id: (camp.fill(body["subject"], x), camp.fill(body["body"], x)) for x in leads}
    c = camp.create_campaign(db, name=_name(r, a.who), channel="email", segment="b2b" if all_b2b else "b2c", content=body, rationale=a.request.strip(), run_id=ctx.run_id,
                             audience={"who": a.who, "send_at": a.send_at, "same_words": not personal, "own_words": r.own_words, "left_out": left_out, "asked_for": r.count, "every_days": r.every_days})
    for x in leads:
        camp.add_email_draft(db, c, x, *texts[x.id])
    ctx.note(f"Wrote {len(leads)} email{'s' if len(leads) != 1 else ''}", f"{sum(x['count'] for x in left_out)} people left out" if left_out else "", campaign_id=str(c.id))
    return {"campaign_id": str(c.id), "emails": len(leads)}


def _checked(draft: Callable[[str], tuple[list[str], Any]], sources: str, only_businesses: bool) -> Any:
    note = ""
    for _ in range(2):
        texts, made = draft(note)
        found = em.problems(texts, sources, only_businesses=only_businesses)
        if not found:
            return made
        note = " Your last answer had these problems, so fix them: " + " ".join(found)
    raise Invalid("The draft kept adding things you did not say, so I stopped. Try giving the exact wording. " + " ".join(found))


def _name(r: EmailRequest, who: str) -> str:
    about = " ".join((r.subject if r.own_words else r.about).split())
    name = f"{who}: {about}" if about else who
    return name if len(name) <= 100 else name[:100].rsplit(" ", 1)[0] + "\u2026"


class AskApproval(Args):
    """Ask the owner, or use the standing permission they gave for this repeating email."""
    campaign_id: str


def ask_approval(ctx: ToolContext, a: AskApproval) -> dict[str, Any]:
    from growthos.worker.jobs import enqueue

    db = ctx.db
    c = db.get_one(Campaign, uuid.UUID(a.campaign_id))
    approval = camp.request_approval(db, c, run_id=ctx.run_id)
    s = db.get(AgentSchedule, ctx.run.schedule_id) if ctx.run.schedule_id else None
    if em.permitted(db, s) and s and len(approval.payload["messages"]) <= s.max_emails:
        try:
            camp.require_mailbox(db)
        except Conflict as e:
            ctx.note("Waiting for you", e.message)
            return {"approval_id": str(approval.id), "sent": False}
        camp.approve_by_policy(db, approval, f"Standing permission: up to {s.max_emails} emails {em.every(s.every_days)}")
        enqueue(db, "execute_approval", approval.id)
        return {"approval_id": str(approval.id), "sent": True}
    return {"approval_id": str(approval.id), "sent": False}


class NobodyToEmail(Invalid):
    code = "nobody_to_email"


STEPS = (
    ToolSpec("read_email_request", "Reading your request", ReadRequest, read_request, "read", timeout_s=120),
    ToolSpec("matching_prospects", "Checking who I already know", Prospects, prospects, "read"),
    ToolSpec("write_email_campaign", "Writing the emails", WriteCampaign, write_campaign, "write", timeout_s=300),
    ToolSpec("ask_email_approval", "Preparing it for you to check", AskApproval, ask_approval, "write"),
)


# ---------------------------------------------------------------- the run


class _Stopped(Exception):
    def __init__(self, stop: tuple[Any, ...]) -> None:
        self.stop = stop


def execute(org_id: uuid.UUID, run_id: uuid.UUID, llm: LLM | None = None) -> str:
    if not orchestrator.claim(org_id, run_id):
        return "not_claimed"
    repeated = False
    try:
        with tenant_session(org_id) as db:
            run = db.get_one(AgentRun, run_id)
            if run.attempts > 3:
                raise DomainError("This stopped unexpectedly several times. Try again.")
            llm, industry, repeated = llm or get_llm(org_mode(db)), get_industry(get_org(db).industry), run.schedule_id is not None
            run.provider = llm.name
            request, schedule = run.objective, db.get(AgentSchedule, run.schedule_id) if run.schedule_id else None
            most = schedule.max_emails if schedule else em.MOST
        summary = _work(org_id, run_id, request, most, _stepper(org_id, run_id, llm, industry))
        return orchestrator.finish(org_id, run_id, "completed", summary=summary)
    except _Stopped as e:
        return orchestrator.finish(org_id, run_id, *e.stop)
    except DomainError as e:
        if repeated and e.details.get("code") == NobodyToEmail.code:
            return orchestrator.finish(org_id, run_id, "completed", summary="There was nobody new to write to this time.")
        return orchestrator.finish(org_id, run_id, "failed", error=e.message)
    except Exception:
        log.exception("email request %s crashed", run_id)
        return orchestrator.finish(org_id, run_id, "failed", error="Something went wrong on our side. Nothing was sent. Try again.")


def _stepper(org_id: uuid.UUID, run_id: uuid.UUID, llm: LLM, industry: Industry) -> Callable[..., dict[str, Any]]:
    specs = {**tools_for(industry), **{s.name: s for s in STEPS}}
    taken = 0

    def step(name: str, **args: Any) -> dict[str, Any]:
        nonlocal taken
        taken += 1
        with tenant_session(org_id) as db:
            if stop := orchestrator._should_stop(db, db.get_one(AgentRun, run_id)):
                raise _Stopped(stop)
        # The number makes a resumed run find the stored result of the same step.
        out, ok = orchestrator.run_tool(org_id, run_id, f"{taken}:{name}", name, args, specs, llm, industry)
        if not ok:
            raise DomainError(out["error"]["message"], code=out["error"]["code"])
        return out

    return step


def _work(org_id: uuid.UUID, run_id: uuid.UUID, request: str, most: int, step: Callable[..., dict[str, Any]]) -> str:
    got = step("read_email_request", request=request)
    brief = got["brief"]
    if brief["audience"] == "new_businesses":
        _find(step, brief, min(em.limit_of(EmailRequest.model_validate(brief)), most))
    made = step("write_email_campaign", brief=brief, send_at=got["send_at"], who=got["who"], request=request, most=most)
    asked = step("ask_email_approval", campaign_id=made["campaign_id"])
    n, wanted = made["emails"], min(brief["count"] or 0, most)
    text = f"{n} email{'s are' if n != 1 else ' is'} {'approved under your standing permission' if asked['sent'] else 'ready for you to check'}."
    if brief["audience"] == "new_businesses" and wanted > n:
        text += f" You asked for {wanted}. " + (f"I write to at most {em.MOST_COLD} new businesses at a time." if n >= em.MOST_COLD else "I could not find more with an email address I could check.")
    return text


def _find(step: Callable[..., dict[str, Any]], brief: dict[str, Any], want: int) -> None:
    """Search, read websites and look up contacts until enough businesses can be written to, or nothing more turns up."""
    searched: list[dict[str, Any]] = []
    fresh: list[str] = []
    for _ in range(MAX_ROUNDS):
        state = step("matching_prospects", brief=brief)
        need = want - len(state["ready"])
        if need <= 0:
            break
        place = next((x for x in state["searches"] if x not in searched), None)
        if len(state["unexplored"]) < need and place and len(searched) < MAX_SEARCHES:
            searched.append(place)
            try:
                step("discover_businesses", **place, limit=min(20, max(8, need * 2)))
            except DomainError:
                if not state["ready"] and not state["unexplored"]:
                    raise
            continue
        if not state["unexplored"]:
            break
        batch = state["unexplored"][: min(40, need + need // 2 + 1)]
        fresh += batch
        step("research_websites", lead_ids=batch)
        step("enrich_contacts", lead_ids=batch)
    if fresh:
        step("score_leads", lead_ids=fresh[:80])
