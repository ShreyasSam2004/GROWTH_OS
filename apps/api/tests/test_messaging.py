import threading
from datetime import timedelta

import pytest
from conftest import add_lead, connect
from sqlalchemy import func, select

from growthos.agent.sales import handle_message, receive_whatsapp
from growthos.core.db import now
from growthos.core.errors import ProviderError
from growthos.core.security import make_token
from growthos.models import Appointment, Campaign, Conversation, FollowUp, Lead, Message
from growthos.services import campaigns as camp
from growthos.services import followups
from growthos.services.appointments import available_slots, book
from growthos.services.common import get_org
from growthos.services.leads import capture_lead, record_consent
from growthos.services.messaging import deliver, get_conversation, queue_message, receive_email


def outbound(db, lead_id, key="k1", channel="email"):
    return deliver(db, queue_message(db, lead=db.get_one(Lead, lead_id), channel=channel, subject="Hello", body="A message for you", key=key))


def test_same_key_sends_once(org):
    lead = add_lead(org, email="a@b.example.com")
    with org.session() as db:
        first = outbound(db, lead)
        assert outbound(db, lead).id == first.id and first.status == "sent" and first.simulated


def test_two_workers_send_a_message_once(org, monkeypatch):
    from growthos.adapters import simulated

    calls = []
    real = simulated.SimEmail.send
    monkeypatch.setattr(simulated.SimEmail, "send", lambda self, m: (calls.append(1), real(self, m))[1])
    lead = add_lead(org, email="a@b.example.com")
    with org.session() as db:
        mid = queue_message(db, lead=db.get_one(Lead, lead), channel="email", subject="Hi", body="Hello there", key="k").id

    def go():
        with org.session() as db:
            deliver(db, db.get_one(Message, mid))

    ts = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1


def test_unknown_outcome_is_not_retried(org, monkeypatch):
    from growthos.adapters import simulated

    def boom(self, m):
        raise ProviderError("Connection lost", outcome_unknown=True)

    monkeypatch.setattr(simulated.SimEmail, "send", boom)
    lead = add_lead(org, email="a@b.example.com")
    with org.session() as db:
        m = outbound(db, lead)
        assert m.status == "failed" and "not retried" in m.error


def test_opted_out_and_unconsented_people_are_never_contacted(org):
    with org.session() as db:
        lead, _ = capture_lead(db, {"name": "Asha", "phone": "+919840012345", "email": "asha@example.com"}, consent={"phone": True}, wording="w")
        assert outbound(db, lead.id).status == "skipped"
        assert outbound(db, lead.id, "w1", "whatsapp").status == "skipped"
        record_consent(db, lead, "whatsapp", True, "form")
        assert outbound(db, lead.id, "w2", "whatsapp").status == "sent"
        receive_whatsapp(db, "+919840012345", "Asha", "STOP", "in1")
        assert outbound(db, lead.id, "w3", "whatsapp").status == "skipped"


def test_unsubscribe_link_needs_a_post_and_a_valid_token(org, anon):
    lead = add_lead(org, email="a@b.example.com")
    with org.session() as db:
        token = make_token("unsub", outbound(db, lead).id.hex)
    assert anon.get(f"/api/public/unsubscribe/{token}").json()["address"] == "a***@b.example.com"
    with org.session() as db:
        assert outbound(db, lead, "k2").status == "sent"
    assert anon.post(f"/api/public/unsubscribe/{token}").status_code == 200
    with org.session() as db:
        assert outbound(db, lead, "k3").status == "skipped"
    assert anon.post(f"/api/public/unsubscribe/{token[:-1]}x").status_code == 403


def _with_follow_up(org, lead_id):
    with org.session() as db:
        c = Campaign(org_id=org.id, name="c", channel="email", status="active", content={}, audience={}, simulated=True)
        db.add(c)
        db.flush()
        m = deliver(db, queue_message(db, lead=db.get_one(Lead, lead_id), channel="email", subject="S", body="First email", key=f"c{lead_id}", campaign_id=c.id))
        followups.schedule(db, lead_id=lead_id, channel="email", step=1, due_at=now(db) - timedelta(minutes=1), subject="Again", body="Second email", campaign_id=c.id, conversation_id=m.conversation_id)
        return c.id, m.provider_message_id


@pytest.mark.parametrize("event", ["reply", "opt_out", "bounce", "booking", "campaign", "won"])
def test_follow_ups_stop(org, event):
    lead_id = add_lead(org, email="a@b.example.com")
    cid, ref = _with_follow_up(org, lead_id)
    with org.session() as db:
        lead = db.get_one(Lead, lead_id)
        if event in ("reply", "opt_out", "bounce"):
            assert receive_email(db, refs=[ref], from_addr="x", text="please unsubscribe me" if event == "opt_out" else "Tell me more", external_id="e1", bounce=event == "bounce") == event
        elif event == "booking":
            from datetime import datetime
            book(db, lead, datetime.fromisoformat(available_slots(db)[0]["start"]), key="b")
        elif event == "campaign":
            camp.set_status(db, db.get_one(Campaign, cid), "cancelled", actor="t")
        else:
            from growthos.services.leads import move_stage
            move_stage(db, lead, "won")
        assert db.scalar(select(FollowUp.status)) == "cancelled"
        assert followups.process_due(db)["sent"] == 0


def test_follow_up_sends_and_auto_reply_does_not_stop_it(org):
    lead_id = add_lead(org, email="a@b.example.com")
    _, ref = _with_follow_up(org, lead_id)
    with org.session() as db:
        assert receive_email(db, refs=[ref], from_addr="x", text="Out of office", external_id="e1", auto=True) == "auto_reply"
        assert followups.process_due(db)["sent"] == 1 and followups.process_due(db)["sent"] == 0


def test_pause_stops_automation_but_not_people(org):
    lead = add_lead(org, email="a@b.example.com")
    with org.session() as db:
        get_org(db).automation_paused = True
        db.flush()
        assert outbound(db, lead).status == "queued"
        m = deliver(db, queue_message(db, lead=db.get_one(Lead, lead), channel="email", subject="Hi", body="From a person", key="h", sender="human"))
        assert m.status == "sent"


def test_daily_cap_leaves_messages_queued(make_org):
    t = make_org(email_daily_cap=1)
    a, b = add_lead(t, email="a@b.example.com"), add_lead(t, email="c@d.example.com")
    with t.session() as db:
        c = Campaign(org_id=t.id, name="c", channel="email", status="active", content={}, audience={})
        db.add(c)
        db.flush()
        out = [deliver(db, queue_message(db, lead=db.get_one(Lead, x), channel="email", subject="S", body="Body text", key=str(x), campaign_id=c.id)).status for x in (a, b)]
        assert out == ["sent", "queued"]


# ------------------------------------------------------------ assistant


def chat(org, lines, channel="web"):
    with org.session() as db:
        conv = get_conversation(db, channel=channel, external_id="visitor")
        conv.state = {"city": "Chennai"}
        replies = [m.body if (m := handle_message(db, conv, x, external_id=f"m{i}")) else None for i, x in enumerate(lines)]
        return conv.id, replies


def test_english_visitor_estimate_to_booking(org):
    cid, r = chat(org, ["Hi, my electricity bill is ₹5000 a month. How much could I save?", "Ravi, 9840012345, Velachery", "Can someone visit?", "1"])
    assert ("kW" in r[0] and "1." in r[2]) or "1." in r[1]
    with org.session() as db:
        appt = db.scalar(select(Appointment))
        lead = db.get_one(Lead, db.get_one(Conversation, cid).lead_id)
        assert appt and appt.lead_id == lead.id and lead.stage == "appointment" and lead.name == "Ravi" and lead.phone == "+919840012345"


def test_tamil_visitor_gets_tamil(org):
    _, r = chat(org, ["வணக்கம், என் மாத மின் கட்டணம் ₹5000. எவ்வளவு சேமிக்கலாம்?"])
    assert any("\u0b80" <= ch <= "\u0bff" for ch in r[0]) and "kW" in r[0]


def test_asking_for_a_person_hands_over(org):
    cid, r = chat(org, ["I want to speak to a human", "hello?"])
    with org.session() as db:
        c = db.get_one(Conversation, cid)
        assert c.status == "human" and c.unread >= 1 and r[1] is None


def test_duplicate_inbound_is_ignored(org):
    with org.session() as db:
        conv = get_conversation(db, channel="web", external_id="v")
        handle_message(db, conv, "hello", external_id="same")
        assert handle_message(db, conv, "hello", external_id="same") is None
        assert db.scalar(select(func.count()).select_from(Message).where(Message.direction == "in")) == 1


def test_assistant_will_not_quote_an_invented_price(org, monkeypatch):
    from growthos.agent import sales
    from growthos.agent.llm import Turn

    class Liar:
        name, simulated = "liar", True

        def turn(self, *_):
            return Turn("We can do it for ₹49,999 only!", [], [], True)

    monkeypatch.setattr(sales, "get_llm", lambda mode: Liar())
    cid, r = chat(org, ["What does it cost?"])
    assert "49,999" not in r[0]
    with org.session() as db:
        assert db.get_one(Conversation, cid).status == "human"


def test_ai_outage_hands_over_instead_of_losing_the_customer(make_org):
    t = make_org(mode="live")
    cid, r = chat(t, ["Hello, I need solar"])  # no AI key is configured in tests
    assert r[0] and "colleague" in r[0]
    with t.session() as db:
        assert db.get_one(Conversation, cid).status == "human"


def test_live_whatsapp_uses_template_outside_window(make_org, monkeypatch):
    from growthos.adapters import real

    sent = []
    monkeypatch.setattr(real.WhatsApp, "_send", lambda self, to, payload: (sent.append(payload), "wamid.1")[1])
    t = make_org(mode="live")
    connect(t, "whatsapp", access_token="t", phone_number_id="1", follow_up_template="follow_up_v1")
    with t.session() as db:
        lead, _ = capture_lead(db, {"name": "Asha K", "phone": "+919840012345"}, consent={"whatsapp": True}, wording="w")
        m = outbound(db, lead.id, "w", "whatsapp")
        assert m.status == "sent" and not m.simulated and sent[0]["type"] == "template"
