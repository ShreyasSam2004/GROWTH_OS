from datetime import timedelta
from decimal import Decimal

from conftest import GOOGLE_COPY, add_ads
from sqlalchemy import func, select

from growthos.adapters.types import AdMetrics
from growthos.core.db import now, utcnow
from growthos.models import (
    AgentRun,
    AgentSchedule,
    Approval,
    Campaign,
    Experiment,
    Lead,
    Message,
    Recommendation,
)
from growthos.services import campaigns as camp
from growthos.services import optimiser, simulator
from growthos.services.analytics import compare_rates, report
from growthos.services.common import get_org
from growthos.services.leads import capture_lead, move_stage
from growthos.worker import jobs


def live_ads(org, name, clicks, spend, qualified, budget=6000, **kw):
    with org.session() as db:
        c = camp.create_campaign(db, name=name, channel="google_ads", segment="b2c", content=GOOGLE_COPY, budget_total=Decimal(budget), **kw)
        a = camp.request_approval(db, c)
        camp.decide(db, a.id, True, user_id=org.user_id, actor="o")
        camp.execute_approval(db, a.id)
        camp.store_metrics(db, c, [AdMetrics(now(db).date(), clicks * 20, clicks, spend)])
        for i in range(qualified):
            capture_lead(db, {"name": f"{name} {i}", "phone": f"+9198{sum(map(ord, name)):04d}{i:04d}", "city": "Chennai", "campaign_id": c.id, "timeline": "this month", "attributes": {"monthly_bill": 8000}},
                         consent={"phone": True}, wording="w")
        return c.id


def test_report_counts_and_ratios(org):
    cid = live_ads(org, "Alpha", 200, 4000, 8)
    with org.session() as db:
        lead = db.scalar(select(Lead))
        lead.deal_value = Decimal(200000)
        move_stage(db, lead, "won")
        r = report(db, 30)
        row = next(c for c in r["campaigns"] if c["id"] == str(cid))
        assert row["qualified"] == 8 and row["cost_per_qualified"] == 500 and row["acquisition_cost"] == 4000 and row["roas"] == 50
        assert r["totals"]["won"] == 1 and sum(d["leads"] for d in r["daily"]) == 8 and sum(d["spend"] for d in r["daily"]) == 4000


def test_recommendations_carry_evidence_and_only_spend_when_accepted(org, client_for):
    good = live_ads(org, "Alpha", 200, 4000, 16)
    live_ads(org, "Beta", 200, 5500, 5)
    c = client_for(org)
    recs = c.post("/api/recommendations/refresh").json()
    shift = next(r for r in recs if r["action"].get("type") == "increase_budget")
    assert shift["evidence"] and shift["data_quality"] == "sufficient" and shift["action"]["campaign_id"] == str(good)
    with org.session() as db:
        assert db.get_one(Campaign, good).budget_total == 6000
    assert client_for(org, "marketer").post(f"/api/recommendations/{shift['id']}/accept").status_code == 409
    assert c.post(f"/api/recommendations/{shift['id']}/accept").status_code == 200
    assert c.post(f"/api/recommendations/{shift['id']}/accept").status_code == 409
    with org.session() as db:
        assert db.get_one(Campaign, good).budget_total > 6000
        assert db.scalar(select(func.count()).select_from(Approval).where(Approval.kind == "change_budget")) == 1


def test_dismissed_recommendation_stays_away_and_ids_are_stable(org, client_for):
    live_ads(org, "Alpha", 200, 2000, 5)
    c = client_for(org)
    first = {r["title"]: r["id"] for r in c.post("/api/recommendations/refresh").json()}
    assert first == {r["title"]: r["id"] for r in c.post("/api/recommendations/refresh").json()}
    title, rid = next(iter(first.items()))
    c.post(f"/api/recommendations/{rid}/dismiss")
    assert title not in {r["title"] for r in c.post("/api/recommendations/refresh").json()}


def test_automatic_rule_only_acts_when_enabled(make_org):
    t = make_org()
    cid = live_ads(t, "Alpha", 300, 4000, 0)
    with t.session() as db:
        assert optimiser.auto_rules(db) == 0
        get_org(db).settings = {**get_org(db).settings, "auto_rules": {"pause_no_results": {"enabled": True, "min_spend": 3000}}}
        assert optimiser.auto_rules(db) == 1 and db.get_one(Campaign, cid).status == "paused"


def test_experiments_wait_for_enough_data(org):
    with org.session() as db:
        x = Experiment(org_id=org.id, name="Message", hypothesis="h", dimension="message", status="running")
        db.add(x)
        db.flush()
        xid = x.id
    live_ads(org, "Alpha", 50, 500, 5, experiment_id=xid, variant="A")
    live_ads(org, "Beta", 250, 500, 5, experiment_id=xid, variant="B")
    with org.session() as db:
        x = db.get_one(Experiment, xid)
        assert not optimiser.verdict(x, optimiser.results(db, x))["ready"]
    assert compare_rates(30, 300, 10, 300) < .01 < compare_rates(5, 300, 4, 300)


def test_demo_clock_drives_the_loop(org):
    cid = add_ads(org, 9000)
    with org.session() as db:
        a = camp.request_approval(db, db.get_one(Campaign, cid))
        camp.decide(db, a.id, True, user_id=org.user_id, actor="o")
        camp.execute_approval(db, a.id)
    for _ in range(4):
        with org.session() as db:
            simulator.advance_day(db)
    with org.session() as db:
        assert camp.spent(db, cid) > 0 and (now(db) - utcnow()).days in (3, 4)
        assert all(p.startswith("+9100000") for p in db.scalars(select(Lead.phone)))
        assert set(db.scalars(select(Message.simulated))) <= {True}


def test_live_orgs_cannot_use_the_demo_clock(make_org, client_for):
    assert client_for(make_org(mode="live")).post("/api/demo/advance").status_code == 403


def test_due_schedule_starts_a_run_once(org):
    with org.session() as db:
        db.add(AgentSchedule(org_id=org.id, objective="Review results and suggest improvements", every_days=7, next_run_at=utcnow() - timedelta(minutes=1)))
    jobs.tick(org.id)
    jobs.tick(org.id)
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(AgentRun)) == 1


def test_recovery_restarts_lost_work_and_never_resends_uncertain_messages(org):
    with org.session() as db:
        t = now(db) - timedelta(minutes=30)
        db.add(AgentRun(org_id=org.id, objective="Review results", status="queued", created_at=utcnow() - timedelta(minutes=5)))
        db.add(Message(org_id=org.id, direction="out", channel="email", body="x", status="sending", idempotency_key="u", at=t))
    cid = add_ads(org)
    with org.session() as db:
        a = camp.request_approval(db, db.get_one(Campaign, cid))
        camp.decide(db, a.id, True, user_id=org.user_id, actor="o")
        a.status, a.decided_at = "executing", now(db) - timedelta(minutes=20)
    jobs.recover(org.id)
    with org.session() as db:
        assert db.scalar(select(AgentRun.status)) not in ("queued", "running")
        assert db.scalar(select(Message.status).where(Message.idempotency_key == "u")) == "failed"
        assert db.scalar(select(Approval.status).where(Approval.subject_id == cid)) == "executed"


def test_retention_deletes_old_records_and_expires_provider_content(org):
    from sqlalchemy import text

    with org.session() as db:
        a = Lead(org_id=org.id, type="b2b", name="Old")
        b = Lead(org_id=org.id, type="b2b", name="Google", lat=1, lng=1, address="x", provider_content_expires_at=now(db) - timedelta(days=1))
        db.add_all([a, b])
        db.flush()
        db.execute(text("UPDATE leads SET updated_at = now() - interval '900 days' WHERE name = 'Old'"))
    assert jobs.retention(org.id) == {"deleted": 1, "expired": 1}
    with org.session() as db:
        left = db.scalar(select(Lead))
        assert left.name == "Google" and left.lat is None and left.address == ""


def test_onboarding_to_dashboard(anon):
    import time

    h = {"X-Requested-With": "growthos"}
    anon.post("/api/auth/signup", json={"email": f"o{time.time_ns()}@example.com", "password": "long-enough-1", "name": "Meena"})
    anon.post("/api/orgs", json={"name": "Glow Interiors", "industry": "interior_design", "mode": "demo"}, headers=h)
    assert anon.put("/api/profile", json={"description": "Home interiors", "products": ["Modular kitchens"], "locations": ["Chennai"], "monthly_budget": 15000}, headers=h).status_code == 200
    assert anon.post("/api/runs", json={"objective": "Find new customers in Chennai"}, headers=h).status_code == 422
    intel = anon.post("/api/profile/analyse", headers=h).json()
    assert intel["facts"] and {f["basis"] for f in intel["facts"]} <= {"website", "owner", "inferred"}
    assert anon.post("/api/profile/confirm", json={"intelligence": intel, "confirmed_facts": ["We offer free site visits"]}, headers=h).status_code == 200
    assert any(k["content"] == "We offer free site visits" and k["status"] == "approved" for k in anon.get("/api/knowledge").json())
    assert anon.get("/api/overview").json()["budget"]["limit"] in ("15000.00", 15000, "15000")
    assert anon.get("/api/settings").json()["assumptions"] is None
    assert Recommendation
