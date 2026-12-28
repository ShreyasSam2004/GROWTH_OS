import io
import threading

from conftest import add_lead
from sqlalchemy import func, select

from growthos.models import Consent, Lead, LeadIdentity, Suppression
from growthos.services.leads import capture_lead, has_consent, is_suppressed, upsert_lead
from growthos.services.scoring import score_lead


def test_same_customer_from_different_sources_is_one_record(org):
    with org.session() as db:
        a, new = upsert_lead(db, {"type": "b2b", "name": "Oak Mills", "website": "https://www.oak.example.com/x", "locality": "Guindy", "place_ref": "p1"})
        b, again = upsert_lead(db, {"type": "b2b", "name": "Oak Mills Ltd", "website": "http://oak.example.com", "locality": "Guindy", "email": "a@oak.example.com"})
        c, other = upsert_lead(db, {"type": "b2b", "name": "Oak Mills", "website": "oak.example.com", "locality": "Porur"})
        assert (new, again, other) == (True, False, True) and a.id == b.id != c.id
        assert a.email == "a@oak.example.com" and a.name == "Oak Mills"


def test_record_that_links_two_others_merges_them(org):
    with org.session() as db:
        a, _ = capture_lead(db, {"name": "Priya", "phone": "+919840012345"}, consent={"whatsapp": True}, wording="w")
        b, _ = capture_lead(db, {"name": "Priya S", "email": "priya@example.com"}, consent={"email": True}, wording="w")
        c, new = capture_lead(db, {"name": "Priya", "phone": "98400 12345", "email": "PRIYA@example.com"}, consent={}, wording="w")
        assert not new and c.id == a.id and db.get(Lead, b.id) is None
        assert has_consent(db, a.id, "whatsapp") and has_consent(db, a.id, "email")


def test_concurrent_capture_creates_one_lead(org):
    errors = []

    def go():
        try:
            with org.session() as db:
                capture_lead(db, {"name": "Racer", "phone": "+919840099999"}, consent={"phone": True}, wording="w")
        except Exception as e:
            errors.append(e)

    ts = [threading.Thread(target=go) for _ in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    with org.session() as db:
        assert db.scalar(select(func.count()).select_from(Lead)) == 1
        assert db.scalar(select(func.count()).select_from(LeadIdentity)) == 1
        assert db.scalar(select(func.count()).select_from(Consent)) == 10


def test_scores_are_deterministic_and_unknowns_are_reported(org):
    with org.session() as db:
        lead, _ = upsert_lead(db, {"type": "b2b", "name": "Mill", "category": "factories", "locality": "Guindy", "city": "Chennai"})
        first = score_lead(db, lead).score
        assert first == score_lead(db, lead).score
        assert "No evidence of need yet" in lead.score_detail["missing"] and lead.intent == "none"
        assert lead.score_detail["intent_note"].startswith("Predicted fit only")


def test_out_of_area_enquiry_is_not_qualified(org):
    with org.session() as db:
        far, _ = capture_lead(db, {"name": "Far", "phone": "+919840011111", "city": "Vellore", "timeline": "this month", "attributes": {"monthly_bill": 9000}}, consent={"phone": True}, wording="w")
        near, _ = capture_lead(db, {"name": "Near", "phone": "+919840022222", "city": "Chennai", "timeline": "this month", "attributes": {"monthly_bill": 9000}}, consent={"phone": True}, wording="w")
        assert far.score <= 40 and far.stage == "discovered" and near.stage == "qualified"


def test_a_neighbourhood_alone_is_recognised_or_left_unknown(org):
    """Chat visitors type "Velachery", not "Velachery, Chennai"."""
    with org.session() as db:
        def area(name: str, phone: str) -> tuple[float | None, int]:
            lead, _ = capture_lead(db, {"name": name, "phone": phone, "locality": name, "timeline": "this month", "attributes": {"monthly_bill": 9000}}, consent={"phone": True}, wording="w")
            return next(f["value"] for f in lead.score_detail["factors"] if f["key"] == "serviceability"), lead.score

        inside, unsure, outside = area("Velachery", "+919840033331"), area("Kovur", "+919840033332"), area("Coimbatore", "+919840033333")
        assert inside[0] == 1 and unsure[0] is None and outside[0] == 0
        assert inside[1] > unsure[1] > 40 >= outside[1]


def test_csv_round_trip_reports_bad_rows_and_neutralises_formulas(org, client_for):
    c = client_for(org)
    data = "Business Name,Email,Mobile,Area\n=HYPERLINK(1),good@a.example.com,,Guindy\nBad,not-an-email,,\nGood Again,good@a.example.com,,Guindy\n,,,\n"
    r = c.post("/api/leads/import?type=b2b", files={"file": ("x.csv", io.BytesIO(data.encode()), "text/csv")}).json()
    assert (r["created"], r["merged"], r["error_count"]) == (1, 1, 1 if len(r["errors"]) == 1 else 2)
    assert r["errors"][0]["row"] == 3
    assert "'=HYPERLINK(1)" in c.get("/api/leads/export").text


def test_filters_and_paging(org, client_for):
    for i in range(3):
        add_lead(org, name=f"Alpha {i}", category="hotels")
    add_lead(org, name="Beta", locality="Porur")
    c = client_for(org)
    r = c.get("/api/leads", params={"search": "alpha", "size": 2}).json()
    assert r["total"] == 3 and len(r["leads"]) == 2
    assert c.get("/api/leads", params={"locality": "Porur"}).json()["total"] == 1
    assert c.get("/api/leads", params={"stage": "nonsense"}).status_code == 422


def test_changing_an_email_to_another_customers_is_refused(org, client_for):
    a, b = add_lead(org, email="a@x.example.com"), add_lead(org, email="b@x.example.com")
    c = client_for(org)
    r = c.patch(f"/api/leads/{b}", json={"email": "a@x.example.com"})
    assert r.status_code == 409 and r.json()["error"]["other_id"] == str(a)
    assert c.post(f"/api/leads/{a}/merge", json={"other_id": str(b)}).status_code == 200
    assert c.get(f"/api/leads/{b}").status_code == 404


def test_erasing_a_customer_keeps_them_suppressed(org, client_for):
    lead = add_lead(org, email="gone@x.example.com")
    assert client_for(org).delete(f"/api/leads/{lead}").status_code == 200
    with org.session() as db:
        assert db.get(Lead, lead) is None and is_suppressed(db, "email", "gone@x.example.com")
        assert db.scalar(select(func.count()).select_from(Suppression)) == 1


def test_manual_estimate_updates_the_lead(org, client_for):
    c = client_for(org)
    lid = add_lead(org, name="No Coverage Mills", type="b2b", city="Chennai")
    r = c.post(f"/api/leads/{lid}/estimate", json={"inputs": {"monthly_bill": 90000, "roof_area_sqft": 12000, "property_type": "business"}})
    assert r.status_code == 200, r.text
    assert r.json()["raw"]["kw"] > 0 and r.json()["assumptions"]
    lead = c.get(f"/api/leads/{lid}").json()
    assert lead["estimate"]["kw"] == r.json()["raw"]["kw"]
    assert any(e["kind"] == "stated" for e in lead["evidence"])
    assert c.post(f"/api/leads/{lid}/estimate", json={"inputs": {"monthly_bill": -5}}).status_code == 422
