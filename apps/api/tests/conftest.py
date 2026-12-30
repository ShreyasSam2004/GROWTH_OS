"""Tests run against real Postgres, in a database of their own per worker. Tenants are created per test, so
nothing needs to be truncated and row-level security is always in force."""
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

BASE = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://growthos:growthos@localhost:55432/growthos").rsplit("/", 1)[0]
DB = f"growthos_test_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"
os.environ.update({
    "ENVIRONMENT": "test", "DATABASE_URL": f"{BASE}/{DB}", "RUN_JOBS_INLINE": "true", "RATE_LIMIT_ENABLED": "false", "AUTH_MODE": "local", "ANTHROPIC_API_KEY": "", "LLM_PROVIDER": "anthropic",
    "META_APP_SECRET": "meta-secret", "META_VERIFY_TOKEN": "verify-me", "EMAIL_WEBHOOK_SECRET": "email-secret", "PUBLIC_WEB_URL": "http://localhost:3100", "TRUSTED_PROXIES": "0"})

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from growthos.core.db import system_session, tenant_session  # noqa: E402
from growthos.core.security import encrypt_json, public_key  # noqa: E402
from growthos.main import app  # noqa: E402
from growthos.models import BusinessProfile, Integration, Lead, Membership, Organization, User  # noqa: E402
from growthos.services.common import now  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    admin = BASE.replace("+psycopg", "") + "/postgres"
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{DB}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{DB}"')
        c.execute(f'ALTER DATABASE "{DB}" SET synchronous_commit = off')  # throwaway data; speeds up every commit
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def quick_reels(request: Any, monkeypatch: Any) -> None:
    """Encoding a real video takes seconds. One test does it; the others only need a file."""
    if "real_video" not in request.fixturenames:
        from growthos.adapters.standin import SimMedia
        from growthos.core import ffmpeg
        from growthos.services import creative

        monkeypatch.setattr(creative, "make_video", lambda frames: (b"video" * 200, 9.0))
        monkeypatch.setattr(creative, "finish_clip", lambda raw, cover: (b"clip" * 200, 6.0, b"still"))
        monkeypatch.setattr(SimMedia, "video", lambda self, prompt, seconds: b"raw" * 200)
        monkeypatch.setattr(ffmpeg, "probe", lambda path: ffmpeg.Probe(6.0, True, True))


@pytest.fixture
def real_video() -> None:
    return None


@dataclass
class Tenant:
    id: uuid.UUID
    user_id: uuid.UUID
    slug: str
    widget_key: str
    email: str

    def session(self) -> Any:
        return tenant_session(self.id)


@pytest.fixture
def make_org() -> Any:
    def make(mode: str = "demo", industry: str = "solar", budget: int = 20000, **settings: Any) -> Tenant:
        tag = uuid.uuid4().hex[:8]
        with system_session() as db:
            u = User(email=f"owner-{tag}@example.com", name="Owner")
            o = Organization(name=f"Test {tag}", slug=f"test-{tag}", industry=industry, mode=mode, widget_key=public_key(), settings={"monthly_budget": budget, **settings})
            db.add_all([u, o])
            db.flush()
            o.onboarded_at = o.created_at
            db.add_all([Membership(org_id=o.id, user_id=u.id, role="owner"),
                        BusinessProfile(org_id=o.id, locations=["Chennai"], products=["Residential rooftop solar"], website="https://test.example.com")])
            return Tenant(o.id, u.id, o.slug, o.widget_key, u.email)
    return make


@pytest.fixture
def org(make_org: Any) -> Tenant:
    return make_org()


@pytest.fixture
def client_for() -> Any:
    from growthos.core.security import issue_session

    def make(t: Tenant, role: str | None = None) -> TestClient:
        uid = t.user_id
        if role:
            with system_session() as db:
                u = User(email=f"{role}-{uuid.uuid4().hex[:8]}@example.com", name=role.title())
                db.add(u)
                db.flush()
                db.add(Membership(org_id=t.id, user_id=u.id, role=role))
                uid = u.id
        return TestClient(app, headers={"Authorization": f"Bearer {issue_session(str(uid))}", "X-Org-Id": str(t.id)})
    return make


@pytest.fixture
def anon() -> TestClient:
    return TestClient(app)


def add_lead(t: Tenant, **kw: Any) -> uuid.UUID:
    from growthos.services.leads import upsert_lead

    with t.session() as db:
        lead, _ = upsert_lead(db, {"type": "b2b", "name": f"Business {uuid.uuid4().hex[:6]}", "locality": "Guindy", "city": "Chennai", **kw})
        lead.email_status = kw.get("email_status", "valid")
        return lead.id


def connect(t: Tenant, provider: str, **creds: str) -> None:
    with t.session() as db:
        db.add(Integration(org_id=t.id, provider=provider, credentials=encrypt_json(creds), config=creds, status="connected"))


GOOGLE_COPY = {"keywords": ["rooftop solar"], "headlines": ["Rooftop solar", "Get a visit", "Written quote"], "descriptions": ["We visit and give a written quote.", "Ask us anything first."]}


def add_ads(t: Tenant, budget: int = 5000, channel: str = "google_ads") -> uuid.UUID:
    from growthos.services.campaigns import create_campaign

    with t.session() as db:
        return create_campaign(db, name="Search ads", channel=channel, segment="b2c", content=GOOGLE_COPY, budget_total=Decimal(budget)).id


__all__ = ["Lead", "now", "select"]
