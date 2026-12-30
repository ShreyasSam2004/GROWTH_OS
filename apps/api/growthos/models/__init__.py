"""Database models. Every tenant table carries org_id and is protected by row-level security
(see alembic/versions/0002)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBED_DIM = 512


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s",
        "pk": "pk_%(table_name)s"})
    type_annotation_map = {
        datetime: DateTime(timezone=True), str: Text, Decimal: Numeric(14, 2), uuid.UUID: UUID(as_uuid=True),
        dict[str, Any]: JSONB, list[Any]: JSONB, date: Date, float: Float, bool: Boolean,
    }


def pk() -> Any:
    return mapped_column(primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()"))


def created() -> Any:
    return mapped_column(server_default=func.now())


def jdict() -> Any:
    return mapped_column(MutableDict.as_mutable(JSONB), default=dict, server_default=text("'{}'::jsonb"))


def jlist() -> Any:
    return mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))


def ref(target: str, *, null: bool = True, cascade: bool = False) -> Any:
    return mapped_column(ForeignKey(target, ondelete="CASCADE" if cascade else "SET NULL"), nullable=null)


def one_of(col: str, *values: str) -> CheckConstraint:
    return CheckConstraint(f"{col} IN ({', '.join(repr(v) for v in values)})", name=col)


# ---------------------------------------------------------------- identity


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    password_hash: Mapped[str | None]
    external_id: Mapped[str | None] = mapped_column(unique=True)
    sessions_from: Mapped[datetime | None]  # sessions issued before this are refused, so a new password signs everyone else out
    created_at: Mapped[datetime] = created()


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (one_of("mode", "demo", "live"),)
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    industry: Mapped[str] = mapped_column(default="local_services")
    mode: Mapped[str] = mapped_column(default="demo")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    timezone: Mapped[str] = mapped_column(default="Asia/Kolkata")
    widget_key: Mapped[str] = mapped_column(unique=True)
    automation_paused: Mapped[bool] = mapped_column(default=False)
    demo_clock_days: Mapped[int] = mapped_column(default=0)
    onboarded_at: Mapped[datetime | None]
    settings: Mapped[dict[str, Any]] = jdict()
    created_at: Mapped[datetime] = created()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id"),
                      one_of("role", "owner", "admin", "marketer", "sales", "viewer"))
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = ref("organizations.id", null=False, cascade=True)
    user_id: Mapped[uuid.UUID] = ref("users.id", null=False, cascade=True)
    role: Mapped[str]
    created_at: Mapped[datetime] = created()


class Tenant:
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = created()


# ---------------------------------------------------------------- knowledge


class BusinessProfile(Tenant, Base):
    __tablename__ = "business_profiles"
    __table_args__ = (UniqueConstraint("org_id"),)
    website: Mapped[str] = mapped_column(default="")
    description: Mapped[str] = mapped_column(default="")
    products: Mapped[list[Any]] = jlist()
    customer_types: Mapped[list[Any]] = jlist()
    locations: Mapped[list[Any]] = jlist()
    pricing_notes: Mapped[str] = mapped_column(default="")
    avg_deal_b2b: Mapped[Decimal] = mapped_column(default=0)
    avg_deal_b2c: Mapped[Decimal] = mapped_column(default=0)
    brand_voice: Mapped[str] = mapped_column(default="")
    objectives: Mapped[str] = mapped_column(default="")
    channels: Mapped[list[Any]] = jlist()
    intelligence: Mapped[dict[str, Any]] = jdict()
    confirmed_at: Mapped[datetime | None]


class Knowledge(Tenant, Base):
    """Facts, FAQs, documents and agent memories. Only `approved` rows may be used in replies."""

    __tablename__ = "knowledge"
    __table_args__ = (one_of("kind", "fact", "faq", "document", "memory"),
                      one_of("status", "draft", "approved", "archived"),
                      Index("ix_knowledge_embedding", "embedding", postgresql_using="hnsw",
                            postgresql_ops={"embedding": "vector_cosine_ops"}))
    kind: Mapped[str]
    title: Mapped[str]
    content: Mapped[str]
    source: Mapped[str] = mapped_column(default="owner")
    source_url: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="draft")
    embedding: Mapped[Any] = mapped_column(Vector(EMBED_DIM), nullable=True)
    embedder: Mapped[str] = mapped_column(default="")
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")


# ---------------------------------------------------------------- customers


STAGES = ("discovered", "qualified", "contacted", "interested", "appointment", "proposal", "won", "lost")


class Lead(Tenant, Base):
    __tablename__ = "leads"
    __table_args__ = (one_of("type", "b2b", "b2c"), one_of("stage", *STAGES),
                      one_of("intent", "none", "engaged", "stated"),
                      Index("ix_leads_org_stage", "org_id", "stage"), Index("ix_leads_org_score", "org_id", "score"))
    type: Mapped[str]
    name: Mapped[str]
    category: Mapped[str] = mapped_column(default="")
    stage: Mapped[str] = mapped_column(default="discovered")
    # Suitability (score) and intent are deliberately separate: a great-fit roof is not a buyer.
    score: Mapped[int] = mapped_column(default=0)
    confidence: Mapped[int] = mapped_column(default=0)
    score_detail: Mapped[dict[str, Any]] = jdict()
    intent: Mapped[str] = mapped_column(default="none")
    email: Mapped[str | None]
    email_status: Mapped[str] = mapped_column(default="unknown")
    phone: Mapped[str | None]
    website: Mapped[str | None]
    address: Mapped[str] = mapped_column(default="")
    locality: Mapped[str] = mapped_column(default="")
    city: Mapped[str] = mapped_column(default="")
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    source: Mapped[str] = mapped_column(default="manual")
    campaign_id: Mapped[uuid.UUID | None] = ref("campaigns.id")
    ad_id: Mapped[uuid.UUID | None] = ref("ads.id")
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")
    owner_id: Mapped[uuid.UUID | None] = ref("users.id")
    deal_value: Mapped[Decimal] = mapped_column(default=0)
    attributes: Mapped[dict[str, Any]] = jdict()
    tags: Mapped[list[Any]] = jlist()
    language: Mapped[str] = mapped_column(String(5), default="en")
    timeline: Mapped[str] = mapped_column(default="")
    lost_reason: Mapped[str] = mapped_column(default="")
    won_at: Mapped[datetime | None]
    provider_content_expires_at: Mapped[datetime | None]
    # Moves only when something happens with the customer. Rescoring and other upkeep must not keep old records alive.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())

    contacts: Mapped[list["Contact"]] = relationship(order_by="Contact.confidence.desc()", viewonly=True)
    evidence: Mapped[list["Evidence"]] = relationship(order_by="Evidence.created_at", viewonly=True)


class LeadIdentity(Tenant, Base):
    """One row per normalised identifier. The unique constraint is what makes deduplication hold
    under concurrency and across channels."""

    __tablename__ = "lead_identities"
    __table_args__ = (UniqueConstraint("org_id", "kind", "value"),)
    lead_id: Mapped[uuid.UUID] = ref("leads.id", null=False, cascade=True)
    kind: Mapped[str]
    value: Mapped[str]


class Contact(Tenant, Base):
    __tablename__ = "contacts"
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(default="")
    role: Mapped[str] = mapped_column(default="")
    email: Mapped[str | None]
    email_status: Mapped[str] = mapped_column(default="unknown")
    phone: Mapped[str | None]
    source: Mapped[str]
    source_url: Mapped[str | None]
    confidence: Mapped[int] = mapped_column(default=0)
    retrieved_at: Mapped[datetime] = created()


class Evidence(Tenant, Base):
    __tablename__ = "evidence"
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str]  # listing | website | signal | property | stated | engagement
    claim: Mapped[str]
    source: Mapped[str]
    source_url: Mapped[str | None]
    confidence: Mapped[int] = mapped_column(default=50)
    verification: Mapped[str] = mapped_column(default="unverified")
    retrieved_at: Mapped[datetime] = created()


class Activity(Tenant, Base):
    __tablename__ = "activities"
    __table_args__ = (Index("ix_activities_org_at", "org_id", "at"),)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    campaign_id: Mapped[uuid.UUID | None] = ref("campaigns.id")
    type: Mapped[str]
    title: Mapped[str]
    body: Mapped[str] = mapped_column(default="")
    actor: Mapped[str] = mapped_column(default="system")
    at: Mapped[datetime] = created()


class Consent(Tenant, Base):
    """Append-only consent ledger; the latest row per lead and channel wins."""

    __tablename__ = "consents"
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str]  # email | whatsapp | phone
    status: Mapped[str]  # granted | revoked
    source: Mapped[str]
    wording: Mapped[str] = mapped_column(default="")
    at: Mapped[datetime] = created()


class Suppression(Tenant, Base):
    __tablename__ = "suppressions"
    __table_args__ = (UniqueConstraint("org_id", "channel", "value"),)
    channel: Mapped[str]
    value: Mapped[str]
    reason: Mapped[str]


class MarketArea(Tenant, Base):
    """A geographical demand opportunity. Never linked to identified individuals."""

    __tablename__ = "market_areas"
    __table_args__ = (UniqueConstraint("org_id", "name", "segment"),)
    name: Mapped[str]
    segment: Mapped[str]  # residential | commercial
    lat: Mapped[float]
    lng: Mapped[float]
    score: Mapped[int] = mapped_column(default=0)
    confidence: Mapped[int] = mapped_column(default=0)
    signals: Mapped[list[Any]] = jlist()
    detail: Mapped[dict[str, Any]] = jdict()
    missing: Mapped[list[Any]] = jlist()
    source: Mapped[str]
    retrieved_at: Mapped[datetime] = created()


class PropertyAssessment(Tenant, Base):
    """Industry-module data about a physical property. Holds no personal identity by design."""

    __tablename__ = "property_assessments"
    __table_args__ = (UniqueConstraint("org_id", "module", "ref"),)
    module: Mapped[str]
    ref: Mapped[str]
    label: Mapped[str]
    segment: Mapped[str]
    area_name: Mapped[str] = mapped_column(default="")
    lat: Mapped[float]
    lng: Mapped[float]
    coverage: Mapped[str]  # available | partial | unavailable
    data: Mapped[dict[str, Any]] = jdict()
    source: Mapped[str]
    lead_id: Mapped[uuid.UUID | None] = ref("leads.id")  # type: ignore[operator]  # businesses only


# ---------------------------------------------------------------- campaigns


CHANNELS = ("email", "google_ads", "meta_ads", "seo", "social", "referral", "landing_page")
CAMPAIGN_STATUSES = ("draft", "pending_approval", "launching", "active", "paused", "completed", "failed", "cancelled")


class Campaign(Tenant, Base):
    __tablename__ = "campaigns"
    __table_args__ = (one_of("channel", *CHANNELS), one_of("status", *CAMPAIGN_STATUSES),
                      CheckConstraint("budget_total >= 0 AND daily_budget >= 0", name="budget_positive"))
    name: Mapped[str]
    channel: Mapped[str]
    segment: Mapped[str] = mapped_column(default="b2c")
    status: Mapped[str] = mapped_column(default="draft")
    rationale: Mapped[str] = mapped_column(default="")
    audience: Mapped[dict[str, Any]] = jdict()
    content: Mapped[dict[str, Any]] = jdict()
    budget_total: Mapped[Decimal] = mapped_column(default=0)
    daily_budget: Mapped[Decimal] = mapped_column(default=0)
    landing_page_id: Mapped[uuid.UUID | None] = ref("landing_pages.id")
    experiment_id: Mapped[uuid.UUID | None] = ref("experiments.id")
    variant: Mapped[str] = mapped_column(default="")
    provider_ref: Mapped[str | None]
    provider_confirmed_at: Mapped[datetime | None]
    simulated: Mapped[bool] = mapped_column(default=False)
    last_error: Mapped[str] = mapped_column(default="")
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    optimised_at: Mapped[datetime | None]


class MetricDaily(Tenant, Base):
    __tablename__ = "metrics_daily"
    __table_args__ = (UniqueConstraint("campaign_id", "day"),)
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    day: Mapped[date]
    impressions: Mapped[int] = mapped_column(default=0)
    clicks: Mapped[int] = mapped_column(default=0)
    spend: Mapped[Decimal] = mapped_column(default=0)
    reach: Mapped[int] = mapped_column(default=0, server_default="0")  # people reached that day. Days overlap, so sums count some people twice
    engagements: Mapped[int] = mapped_column(default=0, server_default="0")
    source: Mapped[str] = mapped_column(default="provider")


class LandingPage(Tenant, Base):
    __tablename__ = "landing_pages"
    __table_args__ = (UniqueConstraint("org_id", "slug"), one_of("status", "draft", "published", "archived"))
    slug: Mapped[str]
    title: Mapped[str]
    kind: Mapped[str] = mapped_column(default="landing")  # landing | article
    language: Mapped[str] = mapped_column(String(5), default="en")
    content: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(default="draft")
    views: Mapped[int] = mapped_column(default=0)
    published_at: Mapped[datetime | None]
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")


class ReferralLink(Tenant, Base):
    __tablename__ = "referral_links"
    code: Mapped[str] = mapped_column(unique=True)
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    referrer_lead_id: Mapped[uuid.UUID | None] = ref("leads.id")
    clicks: Mapped[int] = mapped_column(default=0)


class Experiment(Tenant, Base):
    __tablename__ = "experiments"
    name: Mapped[str]
    hypothesis: Mapped[str]
    dimension: Mapped[str]  # audience | message | creative | channel
    metric: Mapped[str] = mapped_column(default="qualified_leads")
    min_sample: Mapped[int] = mapped_column(default=200)
    status: Mapped[str] = mapped_column(default="proposed")
    variants: Mapped[list[Any]] = jlist()


class Recommendation(Tenant, Base):
    __tablename__ = "recommendations"
    __table_args__ = (one_of("status", "open", "accepted", "dismissed"),)
    kind: Mapped[str]
    title: Mapped[str]
    rationale: Mapped[str]
    evidence: Mapped[list[Any]] = jlist()
    data_quality: Mapped[str] = mapped_column(default="sufficient")  # sufficient | limited
    action: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(default="open")
    dedupe_key: Mapped[str] = mapped_column(default="")
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")


# ---------------------------------------------------------------- conversations


class Conversation(Tenant, Base):
    __tablename__ = "conversations"
    __table_args__ = (one_of("status", "ai", "human", "closed"), UniqueConstraint("org_id", "channel", "external_id"))
    lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str]  # web | whatsapp | email
    external_id: Mapped[str]
    subject: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="ai")
    language: Mapped[str] = mapped_column(String(5), default="en")
    state: Mapped[dict[str, Any]] = jdict()
    unread: Mapped[int] = mapped_column(default=0)
    last_message_at: Mapped[datetime] = created()
    last_inbound_at: Mapped[datetime | None]
    campaign_id: Mapped[uuid.UUID | None] = ref("campaigns.id")


class Message(Tenant, Base):
    __tablename__ = "messages"
    __table_args__ = (
        one_of("direction", "in", "out"),
        one_of("status", "draft", "queued", "sending", "sent", "delivered", "bounced", "failed", "received",
               "skipped", "cancelled"),
        UniqueConstraint("org_id", "idempotency_key"), Index("ix_messages_conversation", "conversation_id", "at"),
        Index("ix_messages_provider", "provider_message_id"))
    conversation_id: Mapped[uuid.UUID | None] = ref("conversations.id", cascade=True)
    lead_id: Mapped[uuid.UUID | None] = ref("leads.id", cascade=True)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"), index=True)
    direction: Mapped[str]
    channel: Mapped[str]
    sender: Mapped[str] = mapped_column(default="ai")  # ai | human | customer
    to_address: Mapped[str] = mapped_column(default="")
    subject: Mapped[str] = mapped_column(default="")
    body: Mapped[str]
    status: Mapped[str] = mapped_column(default="draft")
    provider_message_id: Mapped[str | None]
    idempotency_key: Mapped[str]
    simulated: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str] = mapped_column(default="")
    meta: Mapped[dict[str, Any]] = jdict()
    at: Mapped[datetime] = created()


class FollowUp(Tenant, Base):
    __tablename__ = "follow_ups"
    __table_args__ = (one_of("status", "scheduled", "sent", "cancelled", "failed"),
                      UniqueConstraint("org_id", "idempotency_key"), Index("ix_follow_ups_due", "status", "due_at"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[uuid.UUID | None] = ref("conversations.id", cascade=True)
    campaign_id: Mapped[uuid.UUID | None] = ref("campaigns.id")
    channel: Mapped[str]
    step: Mapped[int] = mapped_column(default=1)
    subject: Mapped[str] = mapped_column(default="")
    body: Mapped[str]
    due_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="scheduled")
    reason: Mapped[str] = mapped_column(default="")
    idempotency_key: Mapped[str]


class Appointment(Tenant, Base):
    """Overlap is prevented by an exclusion constraint created in migration 0002."""

    __tablename__ = "appointments"
    __table_args__ = (one_of("status", "booked", "completed", "cancelled", "no_show"),
                      CheckConstraint("ends_at > starts_at", name="positive_length"),
                      UniqueConstraint("org_id", "idempotency_key"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(default="site_visit")
    resource: Mapped[str] = mapped_column(default="default")
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="booked")
    notes: Mapped[str] = mapped_column(default="")
    calendar_event_id: Mapped[str | None]
    calendar_status: Mapped[str] = mapped_column(default="not_synced")
    booked_by: Mapped[str] = mapped_column(default="ai")
    idempotency_key: Mapped[str]


# ---------------------------------------------------------------- agent


RUN_STATUSES = ("queued", "running", "waiting_approval", "completed", "failed", "cancelled")


class AgentRun(Tenant, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (one_of("status", *RUN_STATUSES), one_of("kind", "growth", "email"))
    kind: Mapped[str] = mapped_column(default="growth", server_default="growth")  # email: prepares one email campaign
    objective: Mapped[str]
    status: Mapped[str] = mapped_column(default="queued")
    provider: Mapped[str] = mapped_column(default="")
    plan: Mapped[list[Any]] = jlist()
    strategy: Mapped[dict[str, Any]] = jdict()
    transcript: Mapped[list[Any]] = jlist()  # append-only provider messages, for resume
    summary: Mapped[str] = mapped_column(default="")
    outcome: Mapped[dict[str, Any]] = jdict()
    error: Mapped[str] = mapped_column(default="")
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    iterations: Mapped[int] = mapped_column(default=0)
    max_iterations: Mapped[int] = mapped_column(default=40)
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=0)
    cost_limit: Mapped[Decimal] = mapped_column(default=500)
    created_by: Mapped[uuid.UUID | None] = ref("users.id")
    schedule_id: Mapped[uuid.UUID | None] = ref("agent_schedules.id")
    attempts: Mapped[int] = mapped_column(default=0)
    heartbeat_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class AgentEvent(Tenant, Base):
    __tablename__ = "agent_events"
    __table_args__ = (Index("ix_agent_events_run_seq", "run_id", "seq"),)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), unique=True)
    run_id: Mapped[uuid.UUID] = ref("agent_runs.id", null=False, cascade=True)
    type: Mapped[str]
    title: Mapped[str]
    detail: Mapped[str] = mapped_column(default="")
    data: Mapped[dict[str, Any]] = jdict()


class ToolCall(Tenant, Base):
    __tablename__ = "tool_calls"
    __table_args__ = (UniqueConstraint("run_id", "tool_use_id"),)
    run_id: Mapped[uuid.UUID] = ref("agent_runs.id", null=False, cascade=True)
    tool_use_id: Mapped[str]
    name: Mapped[str]
    input: Mapped[dict[str, Any]] = jdict()
    output: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(default="running")  # running | ok | error
    attempts: Mapped[int] = mapped_column(default=1)
    duration_ms: Mapped[int] = mapped_column(default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=0)


class AgentSchedule(Tenant, Base):
    __tablename__ = "agent_schedules"
    __table_args__ = (one_of("kind", "growth", "email"),)
    kind: Mapped[str] = mapped_column(default="growth", server_default="growth")
    objective: Mapped[str]
    every_days: Mapped[int] = mapped_column(default=7)
    enabled: Mapped[bool] = mapped_column(default=True)
    next_run_at: Mapped[datetime]
    auto_send: Mapped[bool] = mapped_column(default=False, server_default="false")  # email only, and only while an approval matches
    max_emails: Mapped[int] = mapped_column(default=20, server_default="20")
    created_by: Mapped[uuid.UUID | None] = ref("users.id")


class Approval(Tenant, Base):
    """Permission for one exact action. `payload_hash` ties it to the content that was reviewed."""

    __tablename__ = "approvals"
    __table_args__ = (one_of("status", "pending", "approved", "executing", "executed", "rejected", "superseded", "failed"),)
    kind: Mapped[str]  # launch_campaign | publish_page | publish_post | change_budget | autopilot | email_repeat
    title: Mapped[str]
    summary: Mapped[str] = mapped_column(default="")
    subject_type: Mapped[str]
    subject_id: Mapped[uuid.UUID]
    payload: Mapped[dict[str, Any]] = jdict()
    payload_hash: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(default="pending")
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")
    requested_by: Mapped[str] = mapped_column(default="agent")
    decided_by: Mapped[uuid.UUID | None] = ref("users.id")
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str] = mapped_column(default="")
    result: Mapped[dict[str, Any]] = jdict()


# ---------------------------------------------------------------- money and operations


class BudgetMonth(Tenant, Base):
    __tablename__ = "budget_months"
    __table_args__ = (UniqueConstraint("org_id", "month"),)
    month: Mapped[date]
    marketing_limit: Mapped[Decimal]
    api_limit: Mapped[Decimal]


class BudgetEntry(Tenant, Base):
    """Ledger. `commit` reserves money at launch, `release` returns the unspent part.
    `spend` is what the provider reported, and never reduces a commitment."""

    __tablename__ = "budget_entries"
    __table_args__ = (UniqueConstraint("org_id", "idempotency_key"), one_of("kind", "commit", "release", "spend"),
                      Index("ix_budget_entries_month", "org_id", "month"))
    month: Mapped[date]
    kind: Mapped[str]
    amount: Mapped[Decimal]
    campaign_id: Mapped[uuid.UUID | None] = ref("campaigns.id")
    idempotency_key: Mapped[str]
    note: Mapped[str] = mapped_column(default="")


class UsageRecord(Tenant, Base):
    __tablename__ = "usage_records"
    __table_args__ = (Index("ix_usage_org_at", "org_id", "at"),)
    provider: Mapped[str]
    operation: Mapped[str]
    units: Mapped[int] = mapped_column(default=1)
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=0)
    simulated: Mapped[bool] = mapped_column(default=False)
    run_id: Mapped[uuid.UUID | None] = ref("agent_runs.id")
    at: Mapped[datetime] = created()


class Integration(Tenant, Base):
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("org_id", "provider"),)
    provider: Mapped[str]
    credentials: Mapped[bytes | None] = mapped_column(LargeBinary)
    config: Mapped[dict[str, Any]] = jdict()  # non-secret identifiers, used to route webhooks
    status: Mapped[str] = mapped_column(default="untested")  # untested | connected | error
    last_tested_at: Mapped[datetime | None]
    last_error: Mapped[str] = mapped_column(default="")


class WebhookEvent(Tenant, Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("org_id", "provider", "external_id"),)
    provider: Mapped[str]
    external_id: Mapped[str]
    payload: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(default="received")
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str] = mapped_column(default="")


class IdempotencyKey(Tenant, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("org_id", "scope", "key"),)
    scope: Mapped[str]
    key: Mapped[str]
    response: Mapped[dict[str, Any]] = jdict()


class AuditLog(Tenant, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_org_at", "org_id", "created_at"),)
    actor: Mapped[str]
    action: Mapped[str]
    subject_type: Mapped[str] = mapped_column(default="")
    subject_id: Mapped[str] = mapped_column(default="")
    detail: Mapped[dict[str, Any]] = jdict()


# ---------------------------------------------------------------- Facebook and Instagram


class MediaAsset(Tenant, Base):
    """A picture or video. Rows never change once written, so an approval that names one covers exact pixels."""

    __tablename__ = "media_assets"
    __table_args__ = (one_of("kind", "image", "reel", "photo", "logo", "source"), UniqueConstraint("org_id", "kind", "spec_hash"))
    # image and reel are finished work; photo and logo are uploaded by the owner; source is what the image and video
    # AI returned, kept so that new words on the same picture cost nothing
    kind: Mapped[str]
    name: Mapped[str] = mapped_column(default="")
    mime: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]
    seconds: Mapped[float] = mapped_column(default=0)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    poster: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)  # a still from a reel
    spec_hash: Mapped[str]
    ai: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # shows something an AI made
    simulated: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # a demo stand-in, not real AI output


class MediaJob(Tenant, Base):
    """One picture or video ordered from the image and video AI. Each order is paid for, so it is never repeated on a guess."""

    __tablename__ = "media_jobs"
    __table_args__ = (one_of("kind", "image", "video"), one_of("status", "queued", "making", "done", "failed"), UniqueConstraint("org_id", "spec_hash"))
    kind: Mapped[str]
    spec_hash: Mapped[str]
    prompt: Mapped[str]
    shape: Mapped[str]  # aspect ratio, such as 4:5
    seconds: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(default="queued")
    error: Mapped[str] = mapped_column(default="")
    ordered_at: Mapped[datetime]
    started_at: Mapped[datetime | None]


class SocialPost(Tenant, Base):
    """One organic post on one platform. It belongs to a content plan, which is a campaign on the social channel."""

    __tablename__ = "social_posts"
    __table_args__ = (one_of("platform", "facebook", "instagram"), one_of("format", "image", "reel"),
                      one_of("status", "draft", "scheduled", "publishing", "published", "failed", "cancelled"),
                      Index("ix_social_posts_due", "org_id", "status", "scheduled_at"))
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    platform: Mapped[str]
    format: Mapped[str] = mapped_column(default="image")
    status: Mapped[str] = mapped_column(default="draft")
    caption: Mapped[str]
    hashtags: Mapped[list[Any]] = jlist()
    design: Mapped[dict[str, Any]] = jdict()
    alt_text: Mapped[str] = mapped_column(default="")
    media_id: Mapped[uuid.UUID | None] = ref("media_assets.id")
    media_job_id: Mapped[uuid.UUID | None] = ref("media_jobs.id")  # set while the picture or video is still being made
    scheduled_at: Mapped[datetime]
    approved_hash: Mapped[str] = mapped_column(default="")  # what was approved. Anything else is refused at publishing time
    # Publishing takes several provider calls. `stage` says how far it got, so a lost worker never posts twice.
    stage: Mapped[str] = mapped_column(default="")  # "" | created | finishing
    container_ref: Mapped[str] = mapped_column(default="")
    next_check_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    provider_ref: Mapped[str | None]
    permalink: Mapped[str] = mapped_column(default="")
    published_at: Mapped[datetime | None]
    error: Mapped[str] = mapped_column(default="")
    metrics: Mapped[dict[str, Any]] = jdict()
    metrics_at: Mapped[datetime | None]
    simulated: Mapped[bool] = mapped_column(default=False)


class AdSet(Tenant, Base):
    """One approved audience inside a Meta campaign, with its share of the approved budget."""

    __tablename__ = "ad_sets"
    __table_args__ = (one_of("status", "active", "paused"), CheckConstraint("budget >= 0", name="budget_positive"))
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    position: Mapped[int]
    name: Mapped[str]
    audience: Mapped[dict[str, Any]] = jdict()
    budget: Mapped[Decimal]
    status: Mapped[str] = mapped_column(default="active")
    provider_ref: Mapped[str | None]


class Ad(Tenant, Base):
    __tablename__ = "ads"
    __table_args__ = (one_of("status", "active", "paused"),)
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    ad_set_id: Mapped[uuid.UUID] = ref("ad_sets.id", null=False, cascade=True)
    position: Mapped[int]
    name: Mapped[str]
    creative: Mapped[dict[str, Any]] = jdict()
    status: Mapped[str] = mapped_column(default="active")
    provider_ref: Mapped[str | None]


class AdMetricDaily(Tenant, Base):
    __tablename__ = "ad_metrics_daily"
    __table_args__ = (UniqueConstraint("ad_id", "day"),)
    ad_id: Mapped[uuid.UUID] = ref("ads.id", null=False, cascade=True)
    day: Mapped[date]
    impressions: Mapped[int] = mapped_column(default=0)
    reach: Mapped[int] = mapped_column(default=0)
    clicks: Mapped[int] = mapped_column(default=0)
    engagements: Mapped[int] = mapped_column(default=0)
    spend: Mapped[Decimal] = mapped_column(default=0)


class AdChange(Tenant, Base):
    """Every change the agent made to live advertising, with the numbers it acted on."""

    __tablename__ = "ad_changes"
    campaign_id: Mapped[uuid.UUID] = ref("campaigns.id", null=False, cascade=True)
    kind: Mapped[str]  # pause_ad | pause_audience | move_budget | raise_budget
    title: Mapped[str]
    reason: Mapped[str]
    evidence: Mapped[list[Any]] = jlist()
    amount: Mapped[Decimal] = mapped_column(default=0)
    at: Mapped[datetime]


class SimEvent(Tenant, Base):
    """Scheduled synthetic provider callbacks. Only ever written for demo organisations."""

    __tablename__ = "sim_events"
    __table_args__ = (Index("ix_sim_events_due", "processed_at", "due_at"),)
    kind: Mapped[str]
    payload: Mapped[dict[str, Any]] = jdict()
    due_at: Mapped[datetime]
    processed_at: Mapped[datetime | None]


TENANT_TABLES: list[str] = [getattr(m.class_, "__tablename__") for m in Base.registry.mappers if issubclass(m.class_, Tenant)]  # noqa: B009
