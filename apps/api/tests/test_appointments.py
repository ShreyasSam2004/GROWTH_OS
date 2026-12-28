import threading
from datetime import datetime, timedelta

import pytest
from conftest import add_lead
from sqlalchemy import func, select

from growthos.core.errors import Conflict, ProviderError
from growthos.models import Appointment, Lead
from growthos.services.appointments import available_slots, book, cancel, sync_calendar


def test_only_one_of_many_simultaneous_bookings_wins(org):
    leads = [add_lead(org) for _ in range(8)]
    with org.session() as db:
        start = datetime.fromisoformat(available_slots(db)[0]["start"])
    results = []

    def go(lid):
        try:
            with org.session() as db:
                book(db, db.get_one(Lead, lid), start, key=str(lid))
            results.append("ok")
        except Conflict:
            results.append("taken")

    ts = [threading.Thread(target=go, args=(x,)) for x in leads]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["ok"] + ["taken"] * 7


def test_partial_overlap_is_refused_and_cancelled_slots_reopen(org):
    a, b = add_lead(org), add_lead(org)
    with org.session() as db:
        start = datetime.fromisoformat(available_slots(db)[2]["start"])
        first = book(db, db.get_one(Lead, a), start, key="a", by="human")
        with pytest.raises(Conflict):
            book(db, db.get_one(Lead, b), start + timedelta(minutes=30), key="b", by="human")
        assert start.isoformat() not in [s["start"] for s in available_slots(db)]
        cancel(db, first, actor="t")
        assert book(db, db.get_one(Lead, b), start, key="c").status == "booked"


def test_retry_returns_the_same_appointment(org):
    lead = add_lead(org)
    with org.session() as db:
        start = datetime.fromisoformat(available_slots(db)[0]["start"])
        x = db.get_one(Lead, lead)
        assert book(db, x, start, key="same").id == book(db, x, start, key="same").id
        assert db.scalar(select(func.count()).select_from(Appointment)) == 1


def test_assistant_cannot_book_outside_working_hours(org):
    lead = add_lead(org)
    with org.session() as db:
        start = datetime.fromisoformat(available_slots(db)[0]["start"]).replace(hour=3)
        with pytest.raises(Conflict):
            book(db, db.get_one(Lead, lead), start + timedelta(days=1), key="x")


def test_booking_stands_when_the_calendar_is_down(org, monkeypatch):
    from growthos.adapters import simulated

    lead = add_lead(org)

    def down(self, *a):
        raise ProviderError("Calendar is down", retryable=True)

    with org.session() as db:
        with monkeypatch.context() as m:
            m.setattr(simulated.SimCalendar, "create", down)
            appt = book(db, db.get_one(Lead, lead), datetime.fromisoformat(available_slots(db)[0]["start"]), key="x")
            assert appt.status == "booked" and appt.calendar_status == "failed"
        sync_calendar(db, appt)
        assert appt.calendar_status == "simulated"
