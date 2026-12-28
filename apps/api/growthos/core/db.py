"""Database sessions.

Two kinds of session exist and the difference matters:

* `tenant_session(org_id)` switches to a role that does not own the tables, so Postgres row-level
  security applies, and pins `app.org_id` for each transaction. All tenant work happens here.
* `system_session()` bypasses RLS. It is reserved for sign-in, resolving public keys and webhooks to a
  tenant, and cross-tenant schedulers. Never pass user-controlled filters to it.
"""
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from growthos.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(s.database_url, pool_size=s.db_pool_size, max_overflow=20, pool_pre_ping=True)


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


@event.listens_for(Session, "after_begin")
def _pin_tenant(session: Session, _transaction: Any, connection: Any) -> None:
    org_id = session.info.get("org_id")
    if org_id is not None and not connection.in_nested_transaction():
        role = get_settings().db_app_role
        connection.execute(text(f'SET LOCAL ROLE "{role}"'))
        connection.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})


@contextmanager
def tenant_session(org_id: uuid.UUID) -> Iterator[Session]:
    with _factory()() as db:
        db.info["org_id"] = org_id
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        for fn in db.info.pop("after_commit", []):
            fn()


def after_commit(db: Session, fn: Callable[[], Any]) -> None:
    """Run `fn` once the session's work is durable, so a worker never sees a job before its data."""
    db.info.setdefault("after_commit", []).append(fn)


@contextmanager
def system_session() -> Iterator[Session]:
    with _factory()() as db:
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def utcnow() -> datetime:
    return datetime.now(UTC)


def now(db: Session) -> datetime:
    """Business time. Demo organisations can move their clock forward to preview follow-ups and
    campaign days; live organisations always use real time."""
    if "clock_days" not in db.info:
        org_id = db.info.get("org_id")
        days = 0
        if org_id is not None:
            days = db.execute(
                text("SELECT CASE WHEN mode = 'demo' THEN demo_clock_days ELSE 0 END FROM organizations WHERE id = :o"),
                {"o": org_id},
            ).scalar() or 0
        db.info["clock_days"] = days
    return utcnow() + timedelta(days=db.info["clock_days"])


def org_of(db: Session) -> uuid.UUID:
    org_id = db.info.get("org_id")
    if org_id is None:
        raise RuntimeError("This operation needs a tenant session")
    return org_id
