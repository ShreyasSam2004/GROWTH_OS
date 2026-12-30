"""Create the Power World Solar demonstration organisation.

Nothing is inserted as a finished screen: the seed runs the real agent, approvals, sending, inbound assistant
and optimiser against the simulated providers, starting 30 days ago and moving the demo clock forward.
Every business, person, phone number and result is synthetic.
"""
import argparse
import random
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid5

from sqlalchemy import select

from growthos.agent import orchestrator
from growthos.config import get_settings
from growthos.core.db import now, system_session, tenant_session
from growthos.core.security import hash_password, public_key
from growthos.models import (
    Appointment,
    Approval,
    BusinessProfile,
    Campaign,
    Conversation,
    Knowledge,
    Lead,
    Membership,
    Message,
    Organization,
    Recommendation,
    SocialPost,
    User,
)
from growthos.services import autopilot, campaigns, profile, simulator
from growthos.services.appointments import available_slots, book
from growthos.services.common import activity
from growthos.services.leads import move_stage

EMAIL, PASSWORD, SLUG = "demo@example.com", "demo-growthos", "power-world-solar"
OBJECTIVE = ("Find new residential and commercial solar customers in Chennai. My monthly marketing budget is ₹20,000. "
             "Prioritise qualified enquiries and booked site visits.")
TEAM = (("sales@example.com", "Kavitha (Sales)", "sales"), ("marketing@example.com", "Arun (Marketing)", "marketer"))


def create_org(days: int) -> tuple[UUID, UUID]:
    with system_session() as db:
        if old := db.scalar(select(Organization).where(Organization.slug == SLUG)):
            if old.mode != "demo":
                raise SystemExit(f"{SLUG} exists and is not a demo organisation, so it was left alone")
            db.delete(old)
            db.flush()
        users = []
        for email, name, _ in ((EMAIL, "Demo Owner", "owner"), *TEAM):
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                u = User(email=email, name=name)
                db.add(u)
            u.password_hash = hash_password(PASSWORD)
            db.flush()
            users.append(u)
        org = Organization(id=uuid5(NAMESPACE_DNS, SLUG), name="Power World Solar", slug=SLUG, industry="solar", mode="demo", widget_key=public_key(), demo_clock_days=-days, settings={
            "monthly_budget": 20000, "postal_address": "Demo address, Chennai", "auto_follow_up": True,
            "auto_rules": {"pause_no_results": {"enabled": True, "min_spend": 4000}}, "brand": {"primary": "#14573f", "accent": "#f2b134", "handle": "powerworldsolar.example.com", "logo_id": ""}})
        db.add(org)
        db.flush()
        for u, role in zip(users, ("owner", *(r for _, _, r in TEAM)), strict=True):
            db.add(Membership(org_id=org.id, user_id=u.id, role=role))
        db.add(BusinessProfile(
            org_id=org.id, website="https://powerworldsolar.example.com", description="Rooftop solar design, installation and maintenance for homes and businesses in Chennai.",
            products=["Residential rooftop solar", "Commercial rooftop solar", "Annual maintenance"], customer_types=["Homeowners", "Schools", "Hospitals", "Factories", "Hotels", "Apartment associations"],
            locations=["Chennai"], pricing_notes="Prices depend on a site survey. Homes usually need 3 to 6 kW. We share a written quotation after the visit.",
            avg_deal_b2b=Decimal(900000), avg_deal_b2c=Decimal(220000), brand_voice="Clear, honest and helpful. No pressure.",
            objectives="More qualified enquiries and booked site visits", channels=["email", "google_ads", "meta_ads", "seo", "referral"]))
        return org.id, users[0].id


def approve_all(org_id: UUID, user_id: UUID) -> None:
    """Approve what the agent asked for, pages first because adverts link to them."""
    with tenant_session(org_id) as db:
        pending = sorted(db.scalars(select(Approval).where(Approval.status == "pending")), key=lambda a: a.kind != "publish_page")
        for a in pending:
            campaigns.decide(db, a.id, True, user_id=user_id, actor="Demo Owner")
            db.commit()
            campaigns.execute_approval(db, a.id)
            orchestrator.refresh_after_decision(db, a.run_id)


def sales_team(org_id: UUID, r: random.Random) -> None:
    """What a small sales team would do on a normal day."""
    with tenant_session(org_id) as db:
        t = now(db)
        for a in db.scalars(select(Appointment).where(Appointment.status == "booked", Appointment.ends_at < t).order_by(Appointment.starts_at)):
            a.status = "completed" if r.random() < .88 else "no_show"
            activity(db, "appointment", "Site visit completed" if a.status == "completed" else "Customer was not available", lead_id=a.lead_id, actor="Kavitha (Sales)")
            lead = db.get_one(Lead, a.lead_id)
            if a.status == "completed":
                bill = float(lead.attributes.get("monthly_bill") or 4000)
                lead.deal_value = Decimal(round(max(150000, bill * 42) / 5000) * 5000) if lead.type == "b2c" else Decimal(r.choice((650000, 900000, 1400000)))
                move_stage(db, lead, "proposal", actor="Kavitha (Sales)", forward_only=True)
        for lead in db.scalars(select(Lead).where(Lead.stage == "proposal").order_by(Lead.created_at, Lead.name)):
            roll = r.random()
            if roll < (.035 if lead.type == "b2c" else .01):
                move_stage(db, lead, "won", actor="Kavitha (Sales)")
            elif roll < .06:
                move_stage(db, lead, "lost", actor="Kavitha (Sales)", reason="Chose to wait")
        for lead in db.scalars(select(Lead).where(Lead.stage == "qualified", Lead.intent == "stated").order_by(Lead.created_at, Lead.name)):
            if r.random() < .45:
                activity(db, "call", "Called the customer", lead_id=lead.id, actor="Kavitha (Sales)", body="Discussed electricity use and roof type")
                move_stage(db, lead, r.choice(("contacted", "interested", "interested")), actor="Kavitha (Sales)", forward_only=True)
        for lead in list(db.scalars(select(Lead).where(Lead.stage == "interested").order_by(Lead.created_at, Lead.name))):
            if r.random() < .18 and (slots := available_slots(db, days=6, limit=40)):
                slot = datetime.fromisoformat(r.choice(slots)["start"])
                book(db, lead, slot, key=f"seed:{lead.id}:{slot.date()}", by="human")
        # Answer some email replies using the assistant's draft.
        for conv in db.scalars(select(Conversation).where(Conversation.unread > 0, Conversation.last_message_at < t - timedelta(days=1)).order_by(Conversation.last_message_at)):
            if r.random() < .7:
                conv.unread = 0
                draft = db.scalar(select(Message).where(Message.conversation_id == conv.id, Message.status == "draft"))
                if draft:
                    from growthos.services.messaging import deliver

                    draft.status, draft.sender, draft.at = "queued", "human", t
                    db.flush()
                    deliver(db, draft)


def seed(days: int = 30, out: Any = print) -> UUID:
    started = time.monotonic()
    r = random.Random(7)
    org_id, user_id = create_org(days)
    with tenant_session(org_id) as db:
        intel = profile.analyse(db)
        profile.confirm(db, intel, [f["statement"] for f in intel["facts"] if f["basis"] != "inferred"])
        for k in db.scalars(select(Knowledge).where(Knowledge.status == "draft", Knowledge.kind == "faq")):
            k.status = "approved"
        autopilot.save_policy(db, autopilot.Policy(enabled=True, publish="auto", posts_per_week=4, scale=True, scale_limit=Decimal(3000), scale_step=20, target_cpl=Decimal(700)), user_id=user_id, actor="Demo Owner")
        run_id = orchestrator.create_run(db, OBJECTIVE, user_id=user_id).id
    status = orchestrator.execute_run(org_id, run_id)
    if status != "waiting_approval":
        raise SystemExit(f"The demo agent run ended as {status}")
    approve_all(org_id, user_id)
    for _ in range(days):
        with tenant_session(org_id) as db:
            simulator.advance_day(db)
        sales_team(org_id, r)
    with tenant_session(org_id) as db:
        counts = {m.__tablename__: len(list(db.scalars(select(m.id)))) for m in (Lead, Campaign, Message, Conversation, Appointment, SocialPost, Recommendation)}
    out(f"Demo ready in {time.monotonic() - started:.0f}s: {counts}")
    return org_id


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--if-missing", action="store_true", help="do nothing when the demo organisation exists")
    a = p.parse_args()
    if get_settings().environment == "production":
        sys.exit("Refusing to create demo accounts with a known password in production")
    if a.if_missing:
        with system_session() as db:
            if db.scalar(select(Organization.id).where(Organization.slug == SLUG)):
                return
    seed(a.days)
    print(f"Sign in with {EMAIL} / {PASSWORD}")


if __name__ == "__main__":
    main()
