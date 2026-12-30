"""Real adapters against recorded request and response shapes. No network."""
import json
from datetime import date

import httpx
import pytest
import respx

from growthos.adapters import meta, real
from growthos.adapters.types import AdSpec
from growthos.core import http
from growthos.core.errors import ProviderError
from growthos.industries.solar.estimate import compute
from growthos.industries.solar.sources import GoogleSolar


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(http.time, "sleep", lambda s: None)


@respx.mock
def test_places_sends_field_mask_and_keeps_key_out_of_the_url():
    route = respx.post("https://places.googleapis.com/v1/places:searchText").respond(json={"places": [{"id": "p1", "displayName": {"text": "Oak School"}, "formattedAddress": "Guindy, Chennai", "location": {"latitude": 13, "longitude": 80.2}}]})
    out = list(real.GooglePlaces({"api_key": "SECRET"}).search("school", "Chennai", 5))
    req = route.calls[0].request
    assert out[0].name == "Oak School" and req.headers["X-Goog-FieldMask"] and "SECRET" not in str(req.url)


@respx.mock
def test_idempotent_requests_retry_and_writes_do_not():
    r = respx.get("https://api.example.com/x").mock(side_effect=[httpx.Response(503), httpx.Response(429), httpx.Response(200, json={"ok": 1})])
    assert http.request_json("X", "GET", "https://api.example.com/x") == {"ok": 1} and r.call_count == 3
    w = respx.post("https://api.example.com/x").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as e:
        http.request_json("X", "POST", "https://api.example.com/x", idempotent=False)
    assert w.call_count == 1 and e.value.details["outcome_unknown"]
    respx.get("https://api.example.com/y").respond(400, json={"error": {"message": "Bad"}})
    with pytest.raises(ProviderError) as e:
        http.request_json("X", "GET", "https://api.example.com/y")
    assert not e.value.retryable


SPEC = AdSpec(key="a" * 32, name="Search", daily_budget=100, total_budget=3000, start=date(2026, 12, 1), end=date(2026, 12, 30), final_url="https://x.example.com",
              content={"keywords": ["rooftop solar"], "headlines": ["A1", "B1", "C1"], "descriptions": ["First one", "Second one"]}, audience={"geo": {"points": [{"lat": 13, "lng": 80}]}})
ADS = {"customer_id": "123-456", "developer_token": "d", "refresh_token": "r", "client_id": "c", "client_secret": "s", "geo_target_id": "1007809"}


@respx.mock
def test_google_ads_creates_paused_then_enables_and_reuses_on_retry():
    respx.post("https://oauth2.googleapis.com/token").respond(json={"access_token": "t", "expires_in": 3600})
    base = "https://googleads.googleapis.com/v26/customers/123456"
    search = respx.post(f"{base}/googleAds:searchStream").mock(side_effect=[httpx.Response(200, json=[]), httpx.Response(200, json=[{"results": [{"campaign": {"resourceName": "customers/123456/campaigns/9"}}]}])])
    mutate = respx.post(f"{base}/googleAds:mutate").respond(json={"mutateOperationResponses": [{"campaignBudgetResult": {}}, {"campaignResult": {"resourceName": "customers/123456/campaigns/9"}}]})
    enable = respx.post(f"{base}/campaigns:mutate").respond(json={"results": [{}]})
    ads = real.GoogleAds(ADS)
    assert ads.launch(SPEC) == ads.launch(SPEC) == "customers/123456/campaigns/9"
    assert search.call_count == 2 and mutate.call_count == 1 and enable.call_count == 2
    ops = json.loads(mutate.calls[0].request.content)["mutateOperations"]
    created = next(o["campaignOperation"]["create"] for o in ops if "campaignOperation" in o)
    assert created["status"] == "PAUSED" and ops[0]["campaignBudgetOperation"]["create"]["amountMicros"] == "100000000"


@respx.mock
def test_meta_sets_a_lifetime_cap_and_idempotency_keys():
    base = "https://graph.facebook.com/v27.0"
    routes = {n: respx.post(f"{base}/act_1/{n}").respond(json={"id": n}) for n in ("campaigns", "adsets", "adcreatives", "ads")}
    respx.post(url__regex=rf"{base}/campaigns$").respond(json={"success": True})
    c = {"primary_text": "Text", "headline": "Head", "description": "", "cta": "GET_QUOTE", "image_hash": "h"}
    ref = meta.MetaAds({"access_token": "SECRET", "ad_account_id": "1", "page_id": "2", "lead_form_id": "3"}).launch(AdSpec(**{**vars(SPEC), "content": c}))
    sent = json.loads(routes["adsets"].calls[0].request.content)
    assert ref == "campaigns" and sent["lifetime_budget"] == 300000
    keys = [r.calls[0].request.headers["X-Client-Idempotent-Key"] for r in routes.values()]
    assert len(set(keys)) == 4 and all("SECRET" not in str(r.calls[0].request.url) for r in routes.values())


@respx.mock
def test_solar_reports_missing_coverage_instead_of_guessing():
    respx.get(url__startswith="https://solar.googleapis.com/v1/buildingInsights:findClosest").respond(404, json={"error": {"message": "not found"}})
    r = GoogleSolar({"api_key": "k"}).roof(13, 80)
    assert r.coverage == "unavailable" and r.max_kw is None


def test_email_replies_and_bounces_are_told_apart():
    from email import message_from_string
    from email.policy import default

    reply = real.parse_reply(message_from_string("From: a@b.example.com\nIn-Reply-To: <m1@x>\nMessage-ID: <r1>\nSubject: Re\n\nYes please\n\nOn Mon, someone wrote:\n> Hello", policy=default))
    assert reply["refs"] == ["<m1@x>"] and reply["text"].strip() == "Yes please" and not reply["bounce"]
    ooo = real.parse_reply(message_from_string("From: a@b.example.com\nAuto-Submitted: auto-replied\nIn-Reply-To: <m1@x>\nMessage-ID: <r2>\n\nAway", policy=default))
    assert ooo["auto"]


def test_estimator_figures():
    r = compute({"monthly_bill": 5000, "property_type": "home"}, {})["raw"]
    # 5000/7.5*12 = 8000 kWh a year; 90% of it / 1450 kWh per kW = 4.97, rounded down to the half kW.
    assert r["kw"] == 4.5 and r["generation_kwh"] == 6525 and r["yearly_saving"] == 48938 and r["cost"] == 279000 and r["subsidy"] == 78000
    assert 3.5 < r["payback_years"] < 4.5
    small = compute({"monthly_bill": 5000, "roof_area_sqft": 300}, {})["raw"]
    assert small["limited_by"] == "roof" and small["kw"] == 1.5
    assert compute({"monthly_bill": 5000}, {"tariff_residential": 10})["raw"]["kw"] < r["kw"]


def test_no_provider_silently_falls_back_to_simulation(make_org):
    from growthos.adapters.registry import PROVIDERS, get_adapter
    from growthos.core.errors import IntegrationNotConfigured

    with make_org(mode="live").session() as db:
        for key, p in PROVIDERS.items():
            if p.needs_credentials:
                with pytest.raises(IntegrationNotConfigured):
                    get_adapter(db, key)
