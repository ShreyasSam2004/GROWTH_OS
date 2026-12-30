"""Emails the owner asks for in their own words: who gets them, what they say, and that nothing goes out unasked."""
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import add_lead, connect
from sqlalchemy import func, select

from growthos.agent import email_agent, orchestrator, owner_email
from growthos.agent.simulated import SimulatedLLM
from growthos.core.db import now
from growthos.core.errors import ProviderError
from growthos.models import (
    AgentRun,
    AgentSchedule,
    Approval,
    Campaign,
    Contact,
    FollowUp,
    Lead,
    Message,
    Suppression,
)
from growthos.services import campaigns as camp
from growthos.services import email_marketing as em
from growthos.services.common import get_org
from growthos.services.leads import record_consent, suppress
from growthos.services.messaging import receive_email

TZ = ZoneInfo("Asia/Kolkata")


def person(t, name="Asha R", agreed=True, stage="won", **kw):
    lid = add_lead(t, type="b2c", name=name, email=kw.pop("email", f"{uuid.uuid4().hex[:8]}@example.com"), source="import", stage=stage, **kw)
    if agreed:
        with t.session() as db:
            record_consent(db, db.get_one(Lead, lid), "email", True, "form")
    return lid


def ask(c, request):
    r = c.post("/api/email/requests", json={"request": request})
    assert r.status_code == 200, r.text
    return c.get("/api/email").json()


def approve(c, w):
    return c.post(f"/api/approvals/{w['approval']['id']}/decision", json={"approve": True})


def sent(db):
    return db.scalar(select(func.count()).select_from(Message).where(Message.direction == "out", Message.status == "sent"))


def test_new_customers_are_found_written_to_and_mailed_after_approval(org, client_for):
    c = client_for(org)
    o = ask(c, "Find 6 new hotels in Chennai and offer them a free site survey")
    (w,) = o["waiting"]
    assert o["run"]["status"] == "waiting_approval" and o["run"]["steps"] and w["who"] == "New hotels in Chennai"
    assert len(w["messages"]) == 6 and len({m["body"] for m in w["messages"]}) == 6 and all("free site survey" in m["body"] for m in w["messages"])
    with org.session() as db:
        assert sent(db) == 0
        got = list(db.scalars(select(Lead).where(Lead.id.in_([uuid.UUID(m["lead_id"]) for m in w["messages"]]))))
        assert {x.category for x in got} == {"hotels"} and {x.email_status for x in got} <= {"valid", "accept_all"}
        assert all(db.scalar(select(Contact.id).where(Contact.lead_id == x.id, Contact.email == x.email)) for x in got)  # no address is made up
    assert all(len(m["follow_ups"]) == 2 and "{" not in "".join(m["follow_ups"]) for m in w["messages"])
    assert approve(c, w).status_code == 200
    with org.session() as db:
        assert sent(db) == 6 and db.scalar(select(func.count()).select_from(FollowUp).where(FollowUp.status == "scheduled")) == 12
    o = c.get("/api/email").json()
    assert o["waiting"] == [] and o["campaigns"][0]["sent"] == 6 and o["campaigns"][0]["progress"] == "following_up"


def test_asking_again_finds_businesses_not_written_to_yet(org, client_for):
    c = client_for(org)
    first = ask(c, "Find 8 new hotels in Chennai")["waiting"][0]
    second = next(w for w in ask(c, "Find 8 new hotels in Chennai")["waiting"] if w["id"] != first["id"])
    assert len(second["messages"]) == 8 and not {m["to_address"] for m in first["messages"]} & {m["to_address"] for m in second["messages"]}


def test_a_kind_of_business_outside_the_usual_segments(org, client_for):
    (w,) = ask(client_for(org), "Find 3 new bakeries in Chennai and invite them to our open day")["waiting"]
    with org.session() as db:
        assert set(db.scalars(select(Lead.category).where(Lead.id.in_([uuid.UUID(m["lead_id"]) for m in w["messages"]])))) == {"bakeries"}


def test_customers_get_exactly_the_owners_words(org, client_for):
    person(org, "Asha R")
    person(org, "Unnamed enquiry")
    (w,) = ask(client_for(org), "Email our customers tomorrow at 9 am: Our office is closed on 14 January for Pongal.")["waiting"]
    bodies = sorted(m["body"] for m in w["messages"])
    with org.session() as db:
        name = get_org(db).name
        assert datetime.fromisoformat(w["send_at"]) == datetime.combine(now(db).astimezone(TZ).date() + timedelta(days=1), datetime.min.time(), TZ).replace(hour=9)
    assert bodies == [f"Hello {who},\n\nOur office is closed on 14 January for Pongal.\n\nRegards,\n{name}" for who in ("Asha", "there")] and w["own_words"] and w["content"]["follow_ups"] == []


def test_a_planned_email_waits_for_its_time(org, client_for):
    person(org)
    c = client_for(org)
    (w,) = ask(c, "Email our customers tomorrow at 9 am: We have moved to a new office in Adyar")["waiting"]
    assert approve(c, w).status_code == 200
    with org.session() as db:
        cid = uuid.UUID(w["id"])
        assert camp.send_campaign_batch(db, cid) == 0 and sent(db) == 0
        get_org(db).demo_clock_days += 2
        db.flush()
        db.info.pop("clock_days", None)
        assert camp.send_campaign_batch(db, cid) == 1


def test_who_is_left_out_and_why(org, client_for):
    person(org, "Yes")
    person(org, "No consent", agreed=False)
    add_lead(org, type="b2c", name="No address", phone="+919840011111", stage="won")
    gone = person(org, "Opted out", email="gone@example.com")
    busy, recent = person(org, "Talking"), person(org, "Recent")
    with org.session() as db:
        suppress(db, "email", "gone@example.com", "asked")
        record_consent(db, db.get_one(Lead, gone), "email", True, "import")  # a later import does not undo an opt-out
        c0 = Campaign(org_id=org.id, name="old", channel="email", status="active", content={}, audience={}, simulated=True)
        db.add(c0)
        db.flush()
        for lid, direction, key in ((busy, "in", "a"), (recent, "out", "b")):
            db.add(Message(org_id=org.id, lead_id=lid, campaign_id=c0.id, direction=direction, channel="email", body="x", status="sent" if direction == "out" else "received", idempotency_key=key, at=now(db)))
    (w,) = ask(client_for(org), "Email our customers about our new office in Adyar")["waiting"]
    assert [m["lead"] for m in w["messages"]] == ["Yes"]
    assert {x["reason"]: x["count"] for x in w["left_out"]} == {
        "Have not agreed to emails": 1, "No email address": 1, "Opted out or their address does not work": 1, "Wrote to you in the last 3 days": 1, "Had an email from you in the last 7 days": 1}


def test_the_early_rules_agree_with_the_gate_that_guards_sending(org):
    from growthos.core.errors import DomainError
    from growthos.services.messaging import check_contact_allowed

    people = [person(org), person(org, agreed=False), person(org, email="gone@example.com"), add_lead(org, email="a@b.example.com"), add_lead(org, email="c@d.example.com", email_status="invalid")]
    with org.session() as db:
        suppress(db, "email", "gone@example.com", "asked")
        k = em.known(db)
        for lid in people:
            x = db.get_one(Lead, lid)
            try:
                check_contact_allowed(db, x, "email", x.email)
                allowed = True
            except DomainError:
                allowed = False
            assert (em.why_not(x, k) == "") == allowed


@pytest.mark.parametrize(("request_", "says"), [
    ("Find 20 homeowners in Adyar and email them about solar", "do not look up private people"),
    ("Send an email about our offer", "who should get the email"),
    ("Email our customers", "what the email should say"),
    ("Email our customers on 31 February at 9 am: hello to all of you", "that date"),
    ("Email our customers about our new office", "nobody on file"),
    ("Send a WhatsApp to our customers about our new office", "only send emails"),
])
def test_requests_that_cannot_be_carried_out(org, client_for, request_, says):
    o = ask(client_for(org), request_)
    assert o["run"]["status"] == "failed" and says in o["run"]["error"] and o["waiting"] == []


@pytest.mark.parametrize(("text", "expected"), [
    ("Find 10 new factories in Chennai and offer them a visit", {"audience": "new_businesses", "segment": "factories", "count": 10, "city": "Chennai", "about": "offer them a visit"}),
    ("find new customers and mail them", {"audience": "new_businesses", "segment": "", "count": 0}),
    ("Email everyone who has a proposal and ask if they have any questions about it", {"audience": "quoted", "about": "ask if they have any questions about it"}),
    ("Email our customers, thank them, and ask if they know a friend or neighbour who would like our help", {"audience": "customers"}),
    ("Write to people who have not replied and ask if they are still interested", {"audience": "no_reply"}),
    ("Email enquiries that went cold and ask if now is a better time", {"audience": "lost"}),
    ("Email businesses we found but never wrote to and offer a visit", {"audience": "not_contacted"}),
    ("Every week, find 5 new schools in Guindy and invite them for a visit, no follow-ups", {"every_days": 7, "segment": "schools", "area": "Guindy", "count": 5}),
    ("Email our customers about our holiday on 14 January", {"audience": "customers", "date": "", "about": "our holiday on 14 January"}),
    ("Email Marina Residency and tell them we can visit on Monday", {"audience": "named", "names": ["Marina Residency"], "own_words": True, "words": "We can visit on Monday"}),
])
def test_how_the_demo_reads_requests(org, text, expected):
    from growthos.industries.base import get_industry

    segs = [{"key": s.key, "name": s.label, "kind": s.kind} for s in get_industry("solar").segments]
    got = owner_email.read({"request": text, "now": "Wednesday 2026-12-30T10:00", "segments": segs, "locations": ["Chennai"], "business": "B"})
    assert {k: got.get(k) for k in expected} == expected, got


class Writes(SimulatedLLM):
    """The scripted model, except for the email text."""

    def __init__(self, *bodies):
        self.bodies, self.notes = list(bodies), []

    def structured(self, task, instructions, data, schema):
        if task != "email_template":
            return super().structured(task, instructions, data, schema)
        self.notes.append(instructions)
        body = self.bodies.pop(0) if len(self.bodies) > 1 else self.bodies[0]
        return schema.model_validate({"subject": "Our news", "body": body, "follow_ups": []}), super().structured("email_template", "", {**data, "follow_ups": 0}, schema)[1]


def run_with(org, llm, request="Email our customers about our new office"):
    with org.session() as db:
        rid = orchestrator.create_run(db, request, user_id=org.user_id, kind="email").id
    status = email_agent.execute(org.id, rid, llm)
    with org.session() as db:
        return status, db.get_one(AgentRun, rid).error


def test_invented_prices_and_links_are_refused(org):
    person(org)
    bad = "Hello {name}, get 40% off for \u20b999,000 at www.offer.example.com today."
    llm = Writes(bad, "Hello {name}, we have a new office. Come and see us.")
    assert run_with(org, llm)[0] == "waiting_approval" and "40" in llm.notes[1] and "www.offer" in llm.notes[1]
    with org.session() as db:
        camp.set_status(db, db.scalar(select(Campaign)), "cancelled", actor="t")
    status, error = run_with(org, Writes(bad))
    assert status == "failed" and "did not say" in error
    assert not em.problems(["Get 10% off, {name}"], "tell them they get 10% off", only_businesses=False)
    assert em.problems(["Dear {name} at {company}"], "", only_businesses=False) and em.problems(["Hello [First Name]"], "", only_businesses=True)


def test_a_request_that_was_interrupted_carries_on(org, monkeypatch):
    calls = []
    real = email_agent.write_campaign

    def dies(ctx, a):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return real(ctx, a)

    monkeypatch.setattr(email_agent, "STEPS", tuple(s if s.name != "write_email_campaign" else type(s)(**{**s.__dict__, "handler": dies}) for s in email_agent.STEPS))
    with org.session() as db:
        rid = orchestrator.create_run(db, "Find 4 new hotels in Chennai", user_id=org.user_id, kind="email").id
    with pytest.raises(KeyboardInterrupt):
        email_agent.execute(org.id, rid)
    with org.session() as db:
        db.get_one(AgentRun, rid).heartbeat_at = now(db) - timedelta(hours=1)
        found = db.scalar(select(func.count()).select_from(Lead))
    from growthos.worker.jobs import recover

    recover(org.id)
    with org.session() as db:
        assert db.get_one(AgentRun, rid).status == "waiting_approval" and db.scalar(select(func.count()).select_from(Lead)) == found and db.scalar(select(func.count()).select_from(Campaign)) == 1


def test_editing_once_changes_everyones_email_and_needs_a_new_approval(org, client_for):
    person(org, "Asha R"), person(org, "Bala K")
    c = client_for(org)
    (w,) = ask(c, "Email our customers: We are open til 8 every evening this week")["waiting"]
    body = w["content"]["body"].replace("til", "till")
    at = (datetime.now(TZ) + timedelta(days=3)).isoformat()
    assert c.patch(f"/api/campaigns/{w['id']}", json={"content": {**w["content"], "body": body}, "send_at": at}).status_code == 200
    assert approve(c, w).status_code == 409
    (again,) = c.get("/api/email").json()["waiting"]
    assert again["approval"] is None and {m["body"].split(",")[0] for m in again["messages"]} == {"Hello Asha", "Hello Bala"} and all("till 8" in m["body"] for m in again["messages"])
    assert datetime.fromisoformat(again["send_at"]) == datetime.fromisoformat(at)
    assert c.patch(f"/api/campaigns/{w['id']}", json={"send_at": "2020-01-01T09:00:00+05:30"}).status_code == 422
    assert c.patch(f"/api/campaigns/{w['id']}", json={"send_at": ""}).status_code == 200
    a = c.post(f"/api/campaigns/{w['id']}/submit").json()
    assert "2 emails as soon as you approve it" in a["summary"] and approve(c, {"approval": a}).status_code == 200
    with org.session() as db:
        assert sent(db) == 2


def test_a_test_email_goes_only_to_the_person_asking(org, client_for, monkeypatch):
    from growthos.adapters import simulated

    out = []
    monkeypatch.setattr(simulated.SimEmail, "send", lambda self, m: out.append(m) or m.message_id)
    person(org)
    c = client_for(org)
    (w,) = ask(c, "Email our customers about our new office in Adyar")["waiting"]
    assert c.post(f"/api/email/campaigns/{w['id']}/test").json() == {"to": org.email, "sent": False}
    assert [m.to for m in out] == [org.email] and out[0].subject.startswith("[Test]") and "/u/" not in out[0].body
    with org.session() as db:
        assert db.scalar(select(Message.status)) == "draft"


def test_a_repeat_writes_to_each_person_once_and_asks_every_time(org, client_for):
    person(org, "First")
    c = client_for(org)
    (w,) = ask(c, "Email our customers and ask them for a review")["waiting"]
    assert approve(c, w).status_code == 200
    assert c.post("/api/email/repeats", json={"request": w["request"], "every_days": 14, "campaign_id": w["id"]}).status_code == 200
    person(org, "Second")
    for days, waiting in ((13, []), (2, ["Second"]), (15, ["Second"])):  # early, due, and not piled up while undecided
        for _ in range(days):
            assert c.post("/api/demo/advance").status_code == 200
        assert [m["lead"] for x in c.get("/api/email").json()["waiting"] for m in x["messages"] if m["lead"] in ("First", "Second")] == waiting


def test_standing_permission_sends_within_its_terms_only(org, client_for):
    c = client_for(org)
    r = {"request": "Find 5 new hotels in Chennai and offer them a visit", "every_days": 7, "auto": True, "max_emails": 3}
    assert client_for(org, "marketer").post("/api/email/repeats", json=r).status_code == 403
    assert c.post("/api/email/repeats", json=r).status_code == 200
    from growthos.worker.jobs import email_repeats

    email_repeats(org.id)
    with org.session() as db:
        assert sent(db) == 3 and "Standing permission" in db.scalar(select(Approval.decision_note).where(Approval.kind == "launch_campaign"))
        s = db.scalar(select(AgentSchedule))
        s.max_emails, s.next_run_at = 9, now(db)  # changed behind the owner's back
    email_repeats(org.id)
    with org.session() as db:
        assert sent(db) == 3 and db.scalar(select(func.count()).select_from(Approval).where(Approval.status == "pending")) == 1


def test_pause_stops_repeats_and_requests(org, client_for):
    c = client_for(org)
    c.post("/api/email/repeats", json={"request": "Find 5 new hotels in Chennai", "every_days": 7, "auto": True, "max_emails": 3})
    with org.session() as db:
        get_org(db).automation_paused = True
    from growthos.worker.jobs import email_repeats

    email_repeats(org.id)
    assert c.post("/api/email/requests", json={"request": "Find 5 new hotels"}).status_code == 409
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(AgentRun)) == 0


def test_a_live_business_needs_a_mailbox_before_approval(make_org, client_for):
    t = make_org("live")
    lid = add_lead(t, email="a@b.example.com")
    with t.session() as db:
        c0 = camp.create_campaign(db, name="Hello", channel="email", segment="b2b", content={"subject": "Hello", "body": "A message that is long enough"})
        camp.add_email_draft(db, c0, db.get_one(Lead, lid), "Hello", "A message that is long enough")
        w = {"approval": {"id": str(camp.request_approval(db, c0).id)}}
    c = client_for(t)
    assert "mailbox" in approve(c, w).json()["error"]["message"] and not c.get("/api/email").json()["connected"]
    connect(t, "email", host="localhost", from_email="me@biz.example.com")
    with t.session() as db:
        camp.require_mailbox(db)


def test_results_count_people(org, client_for):
    for n in ("A", "B", "C"):
        person(org, n)
    c = client_for(org)
    assert approve(c, ask(c, "Email our customers about our new office")["waiting"][0]).status_code == 200
    with org.session() as db:
        a, b, _ = db.scalars(select(Message).where(Message.direction == "out").order_by(Message.id))
        receive_email(db, refs=[a.provider_message_id], from_addr="x", text="Tell me more", external_id="1")
        receive_email(db, refs=[a.provider_message_id], from_addr="x", text="And the price", external_id="2")
        receive_email(db, refs=[b.provider_message_id], from_addr="x", text="unsubscribe", external_id="3")
        assert db.scalar(select(func.count()).select_from(Suppression)) == 1
    (r,) = c.get("/api/email").json()["campaigns"]
    assert (r["sent"], r["replied"], r["opted_out"], r["progress"]) == (3, 2, 1, "finished")


def test_ideas_only_offer_what_reaches_someone(org, client_for):
    c = client_for(org)
    assert [i["key"] for i in c.get("/api/email").json()["ideas"]] == ["new"]
    person(org, stage="proposal")
    quoted = next(i for i in c.get("/api/email").json()["ideas"] if i["key"] == "quoted")
    assert quoted["people"] == 1 and len(ask(c, quoted["request"])["waiting"][0]["messages"]) == 1


def test_every_idea_reaches_the_number_of_people_it_promises(org, client_for):
    for stage in ("proposal", "interested", "won", "lost", "discovered"):
        person(org, f"Person {stage}", stage=stage)
    for n in range(3):
        add_lead(org, name=f"Found {n}", email=f"info@found{n}.example.com", source="manual")
    c = client_for(org)
    ideas = [i for i in c.get("/api/email").json()["ideas"] if i["key"] != "new"]
    assert {i["key"] for i in ideas} >= {"quoted", "interested", "customers", "lost", "not_contacted"}
    for i in ideas:
        w = next(w for w in ask(c, i["request"])["waiting"] if w["request"] == i["request"])
        assert len(w["messages"]) == i["people"], i
        assert c.post(f"/api/campaigns/{w['id']}/status", json={"status": "cancelled"}).status_code == 200


def test_permission_can_be_recorded_with_an_import(org, client_for):
    csv = b"name,email\nAsha,asha@example.com\nGone,gone@example.com\n"
    with org.session() as db:
        suppress(db, "email", "gone@example.com", "asked")
    assert client_for(org).post("/api/leads/import?type=b2c&existing=true&agreed=true", files={"file": ("c.csv", csv)}).json()["created"] == 2
    (w,) = ask(client_for(org), "Email our customers about our new office")["waiting"]
    assert [m["lead"] for m in w["messages"]] == ["Asha"]


def test_viewers_cannot_ask(org, client_for):
    c = client_for(org, "viewer")
    assert c.get("/api/email").status_code == 200 and c.post("/api/email/requests", json={"request": "Find 5 new hotels"}).status_code == 403


def test_a_failed_search_is_told_plainly(org, client_for, monkeypatch):
    from growthos.adapters import simulated

    monkeypatch.setattr(simulated.SimPlaces, "search", lambda *a: (_ for _ in ()).throw(ProviderError("Google Places is down")))
    o = ask(client_for(org), "Find 5 new hotels in Chennai")
    assert o["run"]["status"] == "failed" and "down" in o["run"]["error"]
