import pytest
from conftest import add_lead
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError

from growthos.core.db import system_session, tenant_session
from growthos.models import TENANT_TABLES, AuditLog, Lead


def test_every_tenant_table_has_forced_policies():
    with system_session() as db:
        rows = dict(db.execute(text("SELECT c.relname, c.relrowsecurity AND EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname) FROM pg_class c WHERE c.relkind = 'r'")).all())
    assert TENANT_TABLES and all(rows[t] for t in TENANT_TABLES)


def test_tenants_cannot_see_or_write_each_other(make_org):
    a, b = make_org(), make_org()
    lead_id = add_lead(a, name="Secret customer")
    with b.session() as db:
        assert db.get(Lead, lead_id) is None
        assert db.scalar(select(func.count()).select_from(Lead)) == 0
        assert db.execute(text("UPDATE leads SET name = 'x' WHERE id = :i"), {"i": lead_id}).rowcount == 0
        assert db.execute(text("DELETE FROM leads WHERE id = :i"), {"i": lead_id}).rowcount == 0
    with pytest.raises(ProgrammingError, match="row-level security"), b.session() as db:
        db.execute(text("INSERT INTO leads (id, org_id, type, name) VALUES (gen_random_uuid(), :o, 'b2b', 'planted')"), {"o": a.id})


def test_scope_survives_commit_and_rollback(make_org):
    a, b = make_org(), make_org()
    add_lead(a)
    with b.session() as db:
        db.commit()
        assert db.scalar(select(func.count()).select_from(Lead)) == 0
        db.rollback()
        assert db.scalar(select(func.count()).select_from(Lead)) == 0


def test_api_rejects_other_tenants_ids_and_org_header(make_org, client_for):
    a, b = make_org(), make_org()
    lead_id = add_lead(a)
    c = client_for(b)
    assert c.get(f"/api/leads/{lead_id}").status_code == 404
    assert c.patch(f"/api/leads/{lead_id}", json={"name": "Hacked"}).status_code == 404
    assert c.get("/api/leads", headers={"X-Org-Id": str(a.id)}).status_code == 403


def test_users_only_see_colleagues_and_never_password_hashes(make_org, client_for):
    a, b = make_org(), make_org()
    team = client_for(a).get("/api/team").json()
    assert [m["email"] for m in team] == [a.email]
    assert b.email not in str(team)
    with pytest.raises(ProgrammingError, match="permission denied"), a.session() as db:
        db.execute(text("SELECT password_hash FROM users"))


def test_audit_log_is_append_only(org):
    with org.session() as db:
        db.add(AuditLog(org_id=org.id, actor="t", action="x", detail={}))
    with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(org.id) as db:
        db.execute(text("DELETE FROM audit_logs"))


def test_permissions_by_role(org, client_for):
    viewer, sales, marketer = (client_for(org, r) for r in ("viewer", "sales", "marketer"))
    lead = {"type": "b2b", "name": "New business"}
    assert viewer.get("/api/leads").status_code == 200
    assert viewer.post("/api/leads", json=lead).status_code == 403
    assert sales.post("/api/leads", json=lead).status_code == 200
    assert sales.post("/api/runs", json={"objective": "Find new customers please"}).status_code == 403
    assert sales.get("/api/leads/export").status_code == 403
    assert marketer.post("/api/approvals/00000000-0000-0000-0000-000000000000/decision", json={"approve": True}).status_code == 403
    assert marketer.patch("/api/settings", json={"monthly_budget": 1}).status_code == 403
