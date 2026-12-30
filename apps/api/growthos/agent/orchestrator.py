"""Durable plan-execute-observe-evaluate loop.

State lives in Postgres. Each model turn and each tool call is committed before moving on, so a run can be
resumed by any worker: finished tool calls return their stored result instead of running twice.
"""
import json
import logging
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from growthos.adapters.registry import PROVIDERS, is_connected, org_mode
from growthos.agent.llm import LLM, UNTRUSTED_RULE, get_llm
from growthos.agent.registry import ToolContext, ToolSpec
from growthos.agent.tools import tools_for
from growthos.config import get_settings
from growthos.core.db import now, org_of, tenant_session, utcnow
from growthos.core.errors import AutomationPaused, BudgetExceeded, DomainError
from growthos.core.http import with_backoff
from growthos.core.money import inr
from growthos.industries.base import Industry, get_industry
from growthos.models import AgentEvent, AgentRun, Approval, Campaign, Lead, ToolCall
from growthos.services.common import charge, ensure_not_paused, get_org
from growthos.services.profile import business_context
from growthos.services.scoring import STRONG

log = logging.getLogger(__name__)
TERMINAL = ("completed", "failed", "cancelled", "waiting_approval")

SYSTEM = """You are GrowthOS, the growth marketer for one small business. You work towards the owner's objective using tools, and you are judged on qualified customers and revenue, not on clicks or volume.

How you work:
1. Start with search_business_knowledge and update_plan so the owner sees what you intend to do.
2. Research before you recommend. For businesses: discover, read their websites, find contacts, then score. For individuals: study areas and search demand. You may run independent tool calls together.
3. Create one strategy that rests on what you found, then draft only the campaigns it needs.
   If the owner only asks for one particular post, skip the research and strategy: call create_requested_post with their words, then request_approval.
   For Facebook and Instagram, use create_social_posts for organic posts and reels, and create_ad_campaign for paid adverts. Give paid campaigns several versions and audiences so they can be compared.
4. Ask for approval for every campaign and page you want live. You cannot publish, send or spend without it, and you must never say something is live unless a tool result says so.
5. Finish with a short summary for the owner: what you found, what you recommend and why, what needs their decision, and what you could not find out.

Rules:
- Stay inside the budget. Never invent contacts, measurements, prices, bills or results. If a tool reports missing data or an integration that is not connected, say so and carry on with what is available.
- Never try to identify the people who live at a residential address. Consumer demand comes from ads, content and enquiries.
- A good fit is not the same as interest. Only call someone interested if they said so.
- Write for a busy owner, in plain words. No jargon, no hype.
- {untrusted}"""


def emit(db: Session, run_id: uuid.UUID, type_: str, title: str, detail: str = "", **data: Any) -> None:
    db.add(AgentEvent(org_id=org_of(db), run_id=run_id, type=type_, title=title, detail=detail, data=data))
    db.flush()


def create_run(db: Session, objective: str, *, user_id: uuid.UUID | None, schedule_id: uuid.UUID | None = None, kind: str = "growth") -> AgentRun:
    s = get_settings()
    ensure_not_paused(db)
    if db.scalar(select(AgentRun.id).where(AgentRun.status.in_(("queued", "running"))).limit(1)):
        from growthos.core.errors import Conflict

        raise Conflict("The agent is already working on something. Wait for it to finish or stop it first.")
    limit = Decimal(str(get_org(db).settings.get("run_cost_limit", 300)))
    run = AgentRun(org_id=org_of(db), kind=kind, objective=objective.strip(), created_by=user_id, schedule_id=schedule_id, max_iterations=s.agent_max_iterations, cost_limit=limit, created_at=now(db))
    db.add(run)
    db.flush()
    emit(db, run.id, "queued", "Objective received" if kind == "growth" else "Request received", objective)
    return run


def _opening(db: Session, run: AgentRun, industry: Industry) -> str:
    brief = {
        "objective": run.objective, "today": str(now(db).date()), "business": business_context(db),
        "segments": [{"key": s.key, "name": s.label, "kind": s.kind} for s in industry.segments], "keywords": list(industry.keywords),
        "has_estimator": industry.estimator is not None, "module_tools": [t.name for t in industry.tools],
        "not_connected": [p.name for p in PROVIDERS.values() if not p.shares and (not p.module or p.module == industry.key) and not is_connected(db, p.key)]}
    return f"Work on this objective.\n\n<brief>\n{json.dumps(brief, ensure_ascii=False, default=str)}\n</brief>"


def claim(org_id: uuid.UUID, run_id: uuid.UUID) -> bool:
    """Take ownership of a run. A run whose worker stopped sending heartbeats can be taken over."""
    stale = utcnow() - timedelta(seconds=get_settings().agent_stall_seconds)
    with tenant_session(org_id) as db:
        got = db.execute(update(AgentRun).where(AgentRun.id == run_id, or_(
            AgentRun.status == "queued", (AgentRun.status == "running") & (AgentRun.heartbeat_at < stale))).values(
                status="running", heartbeat_at=utcnow(), started_at=func.coalesce(AgentRun.started_at, now(db)), attempts=AgentRun.attempts + 1).returning(AgentRun.id)).scalar()
        return got is not None


def execute_run(org_id: uuid.UUID, run_id: uuid.UUID, llm: LLM | None = None) -> str:
    if not claim(org_id, run_id):
        return "not_claimed"
    try:
        with tenant_session(org_id) as db:
            run = db.get_one(AgentRun, run_id)
            if run.attempts > 3:
                raise DomainError("This run stopped unexpectedly several times")
            llm = llm or get_llm(org_mode(db))
            industry = get_industry(get_org(db).industry)
            run.provider = llm.name
            if not run.transcript:
                run.transcript = [{"role": "user", "content": _opening(db, run, industry)}]
                emit(db, run_id, "started", "Started working", "Reviewing your business and objective")
            else:
                emit(db, run_id, "resumed", "Picked up where I left off")
        return _loop(org_id, run_id, llm, industry)
    except DomainError as e:
        return finish(org_id, run_id, "failed", error=e.message)
    except Exception:
        log.exception("agent run %s crashed", run_id)
        return finish(org_id, run_id, "failed", error="Something went wrong on our side. Your work so far is saved. Try again.")


def _loop(org_id: uuid.UUID, run_id: uuid.UUID, llm: LLM, industry: Industry) -> str:
    specs = tools_for(industry)
    schemas = [t.schema() for t in specs.values()]  # stable order keeps the prompt cache warm
    system = SYSTEM.format(untrusted=UNTRUSTED_RULE)
    nudged = False
    while True:
        with tenant_session(org_id) as db:
            run = db.get_one(AgentRun, run_id)
            stop = _should_stop(db, run)
            transcript = list(run.transcript)
        if stop:
            return finish(org_id, run_id, *stop)

        if transcript[-1]["role"] == "assistant":  # resumed with tool calls outstanding
            uses = [(b["id"], b["name"], b.get("input") or {}) for b in transcript[-1]["content"] if b.get("type") == "tool_use"]
            text, done = "", not uses
        else:
            turn = with_backoff(lambda t=transcript: llm.turn(system, t, schemas), base=2, cap=30)  # type: ignore[misc]
            uses, text, done = [(u.id, u.name, u.input) for u in turn.tool_uses], turn.text, turn.done
            with tenant_session(org_id) as db:
                run = db.get_one(AgentRun, run_id)
                run.transcript = [*transcript, {"role": "assistant", "content": turn.raw}]
                run.iterations += 1
                run.tokens_in += turn.usage.tokens_in
                run.tokens_out += turn.usage.tokens_out
                run.cost += charge(db, "ai", "agent", turn.usage.cost, simulated=llm.simulated, run_id=run_id)
                run.heartbeat_at = utcnow()
                if text and not done:
                    emit(db, run_id, "message", text[:500])
            transcript = [*transcript, {"role": "assistant", "content": turn.raw}]
        if done:
            with tenant_session(org_id) as db:
                missing = [] if nudged else gaps(db, db.get_one(AgentRun, run_id))
                if missing:
                    nudged = True
                    emit(db, run_id, "check", "Checked progress against the objective", "; ".join(missing))
                    db.get_one(AgentRun, run_id).transcript = [*transcript, {"role": "user", "content": "Before you finish, a progress check found: " + "; ".join(missing) + ". Complete what you can, or explain why it is not possible."}]
                    continue
            return finish(org_id, run_id, "completed", summary=text)

        results = []
        for use_id, name, raw in uses:
            output, ok = run_tool(org_id, run_id, use_id, name, raw, specs, llm, industry)
            results.append({"type": "tool_result", "tool_use_id": use_id, "content": json.dumps(output, ensure_ascii=False, default=str), **({} if ok else {"is_error": True})})
        with tenant_session(org_id) as db:
            db.get_one(AgentRun, run_id).transcript = [*transcript, {"role": "user", "content": results}]


def _should_stop(db: Session, run: AgentRun) -> tuple[Any, ...] | None:
    s = get_settings()
    if run.cancel_requested:
        return ("cancelled", "", "You stopped this run")
    try:
        ensure_not_paused(db)
    except AutomationPaused as e:
        return ("cancelled", "", e.message)
    if run.iterations >= run.max_iterations:
        return ("failed", "", f"Stopped after {run.iterations} steps, the limit for one run. Everything found so far is saved.")
    if run.tokens_in + run.tokens_out >= s.agent_max_tokens_per_run:
        return ("failed", "", "Stopped at the AI usage limit for one run. Everything found so far is saved.")
    if run.cost >= run.cost_limit:
        return ("failed", "", f"Stopped at your {inr(run.cost_limit)} limit for one run. Everything found so far is saved.")
    return None


def run_tool(org_id: uuid.UUID, run_id: uuid.UUID, use_id: str, name: str, raw: dict[str, Any], specs: dict[str, ToolSpec], llm: LLM, industry: Industry) -> tuple[dict[str, Any], bool]:
    """Run one tool call. Its effects and its stored result commit together, so it happens once or not at all."""
    with tenant_session(org_id) as db:
        prior = db.scalar(select(ToolCall).where(ToolCall.run_id == run_id, ToolCall.tool_use_id == use_id))
        if prior and prior.status != "running":
            return dict(prior.output), prior.status == "ok"
        spec = specs.get(name)
        if prior is None:
            db.add(ToolCall(org_id=org_id, run_id=run_id, tool_use_id=use_id, name=name, input=raw))
            emit(db, run_id, "tool_start", spec.label if spec else name, tool=name)
        db.get_one(AgentRun, run_id).heartbeat_at = utcnow()
    started = time.monotonic()
    error: DomainError
    if spec is None:
        error = DomainError(f"There is no tool called {name}")
        attempts = 0
    else:
        attempts = 0
        while True:
            attempts += 1
            try:
                args = spec.args.model_validate(raw)
                with tenant_session(org_id) as db:
                    ensure_not_paused(db)
                    ctx = ToolContext(db=db, run_id=run_id, industry=industry, llm=llm, simulated=org_mode(db) == "demo", deadline=time.monotonic() + spec.timeout_s)
                    output = json.loads(json.dumps(spec.handler(ctx, args), default=str))
                    run = db.get_one(AgentRun, run_id)
                    run.cost += ctx.cost
                    run.heartbeat_at = utcnow()
                    _record(db, run_id, use_id, "ok", output, started, attempts, ctx.cost)
                    for title, detail, data in ctx.notes:
                        emit(db, run_id, "progress", title, detail, tool=name, **data)
                    emit(db, run_id, "tool_end", spec.label, tool=name, ok=True)
                return output, True
            except ValidationError as e:
                error = DomainError("; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5]))
                error.code = "invalid_input"
                break
            except DomainError as e:
                error = e
                if not e.retryable or attempts >= spec.attempts:
                    break
                time.sleep(min(4, 0.5 * 2**attempts))
    output = {"error": error.as_dict()}
    with tenant_session(org_id) as db:
        _record(db, run_id, use_id, "error", output, started, attempts, Decimal(0))
        emit(db, run_id, "tool_error", f"{spec.label if spec else name}: could not finish", error.message, tool=name, code=error.code)
    if isinstance(error, BudgetExceeded | AutomationPaused):
        log.info("run %s hit a limit: %s", run_id, error.code)
    return output, False


def _record(db: Session, run_id: uuid.UUID, use_id: str, status: str, output: dict[str, Any], started: float, attempts: int, cost: Decimal) -> None:
    row = db.scalar(select(ToolCall).where(ToolCall.run_id == run_id, ToolCall.tool_use_id == use_id))
    assert row is not None
    row.status, row.output, row.attempts, row.cost = status, output, max(attempts, 1), cost
    row.duration_ms = int((time.monotonic() - started) * 1000)


def outcome(db: Session, run: AgentRun) -> dict[str, Any]:
    leads = list(db.scalars(select(Lead).where(Lead.run_id == run.id)))
    drafts = list(db.scalars(select(Campaign).where(Campaign.run_id == run.id)))
    return {"prospects": len(leads), "strong": sum(x.score >= STRONG for x in leads), "contactable": sum(x.email_status == "valid" for x in leads), "campaigns": len(drafts),
            "budget_planned": float(sum((c.budget_total for c in drafts), Decimal(0))),
            "approvals": db.scalar(select(func.count()).select_from(Approval).where(Approval.run_id == run.id)) or 0}


def gaps(db: Session, run: AgentRun) -> list[str]:
    """Deterministic evaluation: does the work match an acquisition objective?"""
    names = set(db.scalars(select(ToolCall.name).where(ToolCall.run_id == run.id, ToolCall.status == "ok")))
    text = run.objective.lower()
    if not any(w in text for w in ("find", "customer", "lead", "campaign", "acquire", "launch", "get more")):
        return []
    out = []
    if "create_strategy" not in names:
        out.append("no strategy has been created")
    drafted = {n for n in names if n.startswith("create_") and n != "create_strategy"}
    if not drafted:
        out.append("no campaign has been drafted")
    elif "request_approval" not in names:
        out.append("drafts exist but approval was not requested")
    return out


def finish(org_id: uuid.UUID, run_id: uuid.UUID, status: str, summary: str = "", error: str = "") -> str:
    with tenant_session(org_id) as db:
        run = db.get_one(AgentRun, run_id)
        run.outcome = outcome(db, run)
        if status == "completed":
            pending = db.scalar(select(func.count()).select_from(Approval).where(Approval.run_id == run_id, Approval.status == "pending")) or 0
            if pending:
                status = "waiting_approval"
        run.status, run.summary, run.error, run.finished_at = status, summary or run.summary, error, now(db)
        if status in ("completed", "waiting_approval"):
            run.plan = [{**s, "status": "done" if s["status"] in ("todo", "doing") else s["status"]} for s in run.plan]
        title = {"completed": "Finished", "waiting_approval": "Ready for your decisions", "failed": "Stopped early", "cancelled": "Stopped"}[status]
        emit(db, run_id, status, title, error or summary, outcome=dict(run.outcome))
        return status


def refresh_after_decision(db: Session, run_id: uuid.UUID | None) -> None:
    """Once the owner has decided on everything a run asked for, the run is complete."""
    if run_id is None:
        return
    run = db.get(AgentRun, run_id)
    if run and run.status == "waiting_approval" and not db.scalar(select(Approval.id).where(Approval.run_id == run_id, Approval.status == "pending").limit(1)):
        run.status = "completed"
        emit(db, run_id, "completed", "All decisions made")
