import threading
from decimal import Decimal

import pytest
from conftest import GOOGLE_COPY, add_ads, add_lead
from sqlalchemy import func, select

from growthos.core.errors import BudgetExceeded, Conflict, DomainError
from growthos.models import Approval, BudgetEntry, Campaign, Message, UsageRecord
from growthos.services import campaigns as camp
from growthos.services.common import charge


def approve(t, cid):
    with t.session() as db:
        a = camp.request_approval(db, db.get_one(Campaign, cid))
        camp.decide(db, a.id, True, user_id=t.user_id, actor="Owner")
        return a.id


def test_nothing_launches_without_approval(org):
    cid = add_ads(org)
    with org.session() as db:
        a = camp.request_approval(db, db.get_one(Campaign, cid))
        with pytest.raises(DomainError) as e:
            camp.execute_approval(db, a.id)
        assert e.value.code == "approval_required"
        assert db.get_one(Campaign, cid).status == "pending_approval"
        assert camp.committed(db) == 0


def test_edit_after_approval_blocks_launch(org):
    cid = add_ads(org)
    aid = approve(org, cid)
    with org.session() as db:
        db.get_one(Campaign, cid).content = {**GOOGLE_COPY, "headlines": ["Changed", "After", "Approval"]}
    with org.session() as db:
        a = camp.execute_approval(db, aid)
        assert a.status == "failed" and "changed after approval" in a.result["error"]
        assert db.get_one(Campaign, cid).provider_ref is None and camp.committed(db) == 0


def test_edit_through_api_withdraws_request(org, client_for):
    cid, c = add_ads(org), client_for(org)
    first = c.post(f"/api/campaigns/{cid}/submit").json()
    assert c.patch(f"/api/campaigns/{cid}", json={"budget_total": 6000}).status_code == 200
    assert c.post(f"/api/approvals/{first['id']}/decision", json={"approve": True}).status_code == 409
    second = c.post(f"/api/campaigns/{cid}/submit").json()
    assert second["id"] != first["id"] and Decimal(second["amount"]) == 6000
    assert c.post(f"/api/approvals/{second['id']}/decision", json={"approve": True}).status_code == 200
    done = c.get(f"/api/campaigns/{cid}").json()
    assert done["status"] == "active" and done["simulated"] and done["provider_confirmed_at"]


def test_execution_happens_once_under_concurrency(org):
    cid = add_ads(org)
    aid = approve(org, cid)
    errors = []

    def go():
        try:
            with org.session() as db:
                camp.execute_approval(db, aid)
        except Exception as e:
            errors.append(e)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(BudgetEntry)) == 1
        assert db.get_one(Approval, aid).status == "executed"


def test_concurrent_launches_cannot_pass_the_budget(make_org):
    t = make_org(budget=10000)
    ids = [approve(t, add_ads(t, 4000)) for _ in range(5)]

    def go(aid):
        with t.session() as db:
            camp.execute_approval(db, aid)

    ts = [threading.Thread(target=go, args=(i,)) for i in ids]
    [x.start() for x in ts]
    [x.join() for x in ts]
    with t.session() as db:
        assert camp.committed(db) == 8000
        states = sorted(a.status for a in db.scalars(select(Approval)))
        assert states == ["executed", "executed", "failed", "failed", "failed"]
        assert "only ₹2,000" in db.scalar(select(Campaign.last_error).where(Campaign.status == "failed").limit(1))


def test_unspent_money_returns_when_campaign_ends(org):
    from datetime import date

    from growthos.adapters.types import AdMetrics

    cid = add_ads(org, 5000)
    aid = approve(org, cid)
    with org.session() as db:
        camp.execute_approval(db, aid)
        c = db.get_one(Campaign, cid)
        camp.commit_budget(db, c, Decimal(1000), "increase")
        camp.store_metrics(db, c, [AdMetrics(date.today(), 100, 10, 1500)])
        camp.set_status(db, c, "completed", actor="t")
        assert camp.committed(db) == 1500


def test_a_campaign_that_runs_into_the_next_month_counts_there_too(make_org):
    from datetime import timedelta

    from growthos.adapters.types import AdMetrics
    from growthos.models import BudgetEntry
    from growthos.services.common import month_of

    t = make_org(budget=10000)
    cid = add_ads(t, 8000)
    aid = approve(t, cid)
    with t.session() as db:
        camp.execute_approval(db, aid)
        before = month_of(db) - timedelta(days=1)  # as if it had been launched last month
        db.scalars(select(BudgetEntry)).one().month = before.replace(day=1)
        db.flush()
        assert camp.committed(db) == 8000
        c = db.get_one(Campaign, cid)
        camp.store_metrics(db, c, [AdMetrics(before, 100, 10, 3000), AdMetrics(month_of(db), 100, 10, 500)])
        assert camp.committed(db) == 5000
        other = camp.create_campaign(db, name="More ads", channel="google_ads", segment="b2c", content=GOOGLE_COPY, budget_total=Decimal(5001))
        with pytest.raises(BudgetExceeded):
            camp.commit_budget(db, other, Decimal(5001), "too much")
        c.status = "completed"
        camp.release_unspent(db, c)
        assert camp.committed(db) == 500


def test_spend_reaching_the_approved_budget_stops_the_campaign(org):
    from datetime import date

    from growthos.adapters.types import AdMetrics

    cid = add_ads(org, 2000)
    aid = approve(org, cid)
    with org.session() as db:
        camp.execute_approval(db, aid)
        c = db.get_one(Campaign, cid)
        camp.store_metrics(db, c, [AdMetrics(date.today(), 100, 10, 2000)])
        camp.enforce_budget(db, c)
        assert c.status == "completed"


def test_api_spending_limit_counts_only_real_usage(make_org):
    t = make_org(mode="live", monthly_api_limit=10)
    with t.session() as db:
        charge(db, "x", "sim", Decimal(500), simulated=True)
        charge(db, "x", "real", Decimal(9), simulated=False)
        with pytest.raises(BudgetExceeded):
            charge(db, "x", "real", Decimal(2), simulated=False)
        assert db.scalar(select(func.count()).select_from(UsageRecord)) == 2


def test_budget_cannot_drop_below_commitments(org, client_for):
    with org.session() as db:
        camp.commit_budget(db, camp.create_campaign(db, name="x ads", channel="google_ads", segment="b2c", content=GOOGLE_COPY, budget_total=Decimal(9000)), Decimal(9000), "k")
    r = client_for(org).patch("/api/settings", json={"monthly_budget": 5000})
    assert r.status_code == 422 and "already committed" in r.json()["error"]["message"]


def test_ads_wait_for_their_page(org):
    with org.session() as db:
        page = camp.create_page(db, title="Solar visits", content={"headline": "Rooftop solar in Chennai"})
        c = camp.create_campaign(db, name="Ads", channel="google_ads", segment="b2c", content=GOOGLE_COPY, budget_total=Decimal(1000), landing_page_id=page.id)
        a = camp.request_approval(db, c)
        with pytest.raises(Conflict, match="Approve the page"):
            camp.decide(db, a.id, True, user_id=org.user_id, actor="o")


def test_email_campaign_sends_once_and_schedules_follow_ups(org, client_for):
    lead = add_lead(org, email="buyer@factory.example.com")
    c = client_for(org)
    content = {"subject": "Solar for {company}", "body": "Hello {name}, could we visit you next week?", "follow_ups": [{"after_days": 3, "subject": "Again", "body": "Hello {name}, checking in."}]}
    cid = c.post("/api/campaigns", json={"name": "Intro", "channel": "email", "segment": "b2b", "content": content, "lead_ids": [str(lead)]}).json()["id"]
    a = c.post(f"/api/campaigns/{cid}/submit").json()
    assert c.post(f"/api/approvals/{a['id']}/decision", json={"approve": True}).status_code == 200
    with org.session() as db:
        camp.send_campaign_batch(db, cid)
        assert db.scalar(select(func.count()).select_from(Message).where(Message.direction == "out", Message.status == "sent")) == 1
    detail = c.get(f"/api/leads/{lead}").json()
    assert detail["stage"] == "contacted" and detail["campaign"]["id"] == cid and detail["follow_ups"][0]["status"] == "scheduled"
