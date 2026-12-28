"""Real provider adapters, written against each provider's public documentation.

Every method raises ProviderError on failure. Nothing here ever returns invented data.
"""
import imaplib
import smtplib
import ssl
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from email import message_from_bytes
from email.message import EmailMessage, Message
from email.policy import default as default_policy
from typing import Any
from urllib.parse import urlsplit

from growthos.adapters.types import AdMetrics, AdSpec, KeywordIdea, OutboundEmail, Page, Person, Place
from growthos.config import get_settings
from growthos.core.errors import Invalid, ProviderError
from growthos.core.http import fetch_public, html_to_text, request_json


class Real:
    simulated = False

    def __init__(self, creds: dict[str, Any]) -> None:
        self.c = creds


class GooglePlaces(Real):
    """Places API (New) Text Search. Google allows place IDs to be stored indefinitely but other content
    only temporarily; callers set `provider_content_expires_at` accordingly."""

    URL = "https://places.googleapis.com/v1/places:searchText"
    FIELDS = ",".join(f"places.{f}" for f in (
        "id", "displayName", "formattedAddress", "location", "websiteUri", "internationalPhoneNumber", "primaryType",
        "rating", "userRatingCount", "businessStatus", "googleMapsUri", "addressComponents")) + ",nextPageToken"

    def search(self, query: str, city: str, limit: int) -> list[Place]:
        out: list[Place] = []
        token = None
        while len(out) < limit:
            body: dict[str, Any] = {"textQuery": f"{query} in {city}", "pageSize": min(20, limit)}
            if token:
                body["pageToken"] = token
            data = request_json("Google Places", "POST", self.URL, json=body, headers={
                "X-Goog-Api-Key": self.c["api_key"], "X-Goog-FieldMask": self.FIELDS})
            for p in data.get("places", []):
                if p.get("businessStatus", "OPERATIONAL") != "OPERATIONAL":
                    continue
                parts = {t: c.get("longText", "") for c in p.get("addressComponents", []) for t in c.get("types", [])}
                loc = p.get("location", {})
                out.append(Place(
                    ref=f"google:{p['id']}", name=p.get("displayName", {}).get("text", ""), category=query,
                    address=p.get("formattedAddress", ""), locality=parts.get("sublocality_level_1") or parts.get("sublocality", ""),
                    city=parts.get("locality", city), lat=loc.get("latitude"), lng=loc.get("longitude"),
                    website=p.get("websiteUri"), phone=p.get("internationalPhoneNumber"), rating=p.get("rating"),
                    reviews=p.get("userRatingCount"), source_url=p.get("googleMapsUri")))
            token = data.get("nextPageToken")
            if not token:
                break
        return out[:limit]


class Apollo(Real):
    """People search returns no emails; each person is then enriched, which consumes Apollo credits."""

    BASE = "https://api.apollo.io/api/v1"

    def _post(self, path: str, params: Any) -> Any:
        return request_json("Apollo", "POST", self.BASE + path, params=params, headers={"x-api-key": self.c["api_key"]},
                            idempotent=False)

    def find(self, domain: str, roles: list[str], limit: int) -> list[Person]:
        found = self._post("/mixed_people/api_search", [("q_organization_domains_list[]", domain), ("per_page", str(limit)),
                                                        *[("person_titles[]", r) for r in roles]])
        out = []
        for p in found.get("people", [])[:limit]:
            person = (self._post("/people/match", {"id": p["id"], "reveal_personal_emails": "false"}) or {}).get("person") or {}
            if not person.get("name"):
                continue
            verified = person.get("email_status") == "verified"
            out.append(Person(name=person["name"], role=person.get("title") or p.get("title") or "", email=person.get("email"),
                              email_status="valid" if verified else "unknown", confidence=90 if verified else 55,
                              source_url=person.get("linkedin_url")))
        return out


class Hunter(Real):
    BASE = "https://api.hunter.io/v2"

    def _get(self, path: str, **params: Any) -> Any:
        return request_json("Hunter", "GET", self.BASE + path, params=params, timeout=30,
                            headers={"X-API-KEY": self.c["api_key"]}).get("data", {})

    def find(self, domain: str, roles: list[str], limit: int) -> list[Person]:
        out = []
        for e in self._get("/domain-search", domain=domain, limit=min(limit, 100)).get("emails", []):
            name = " ".join(x for x in (e.get("first_name"), e.get("last_name")) if x)
            src = (e.get("sources") or [{}])[0].get("uri")
            status = (e.get("verification") or {}).get("status") or "unknown"
            out.append(Person(name=name, role=e.get("position") or ("General inbox" if e.get("type") == "generic" else ""),
                              email=e["value"], email_status=status, confidence=int(e.get("confidence") or 0), source_url=src))
        return out

    def verify(self, email: str) -> str:
        status = self._get("/email-verifier", email=email).get("status", "unknown")  # empty on 202 = still running
        return {"valid": "valid", "webmail": "valid", "invalid": "invalid", "disposable": "invalid",
                "accept_all": "accept_all"}.get(status, "unknown")


class Website(Real):
    def fetch(self, url: str) -> Page:
        final, html = fetch_public(url if "://" in url else f"https://{url}")
        title, text, links = html_to_text(html)
        return Page(final, title, text, links)


class SmtpEmail(Real):
    """Sends from the business's own mailbox. Cold outreach stays subject to that mailbox provider's policy,
    which is why bulk transactional services are not offered here."""

    def _connect(self) -> smtplib.SMTP:
        host, port = self.c["host"], int(self.c.get("port") or 587)
        try:
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=20) if port == 465 else smtplib.SMTP(host, port, timeout=20)
            smtp.ehlo()
            if port != 465 and smtp.has_extn("starttls"):
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
            if self.c.get("username"):
                smtp.login(self.c["username"], self.c["password"])
            return smtp
        except (OSError, smtplib.SMTPException) as e:
            raise ProviderError(f"Could not sign in to the mail server: {type(e).__name__}", retryable=isinstance(e, OSError),
                                provider="email") from e

    def test(self) -> str:
        with self._connect() as smtp:
            smtp.noop()
        return f"Signed in to {self.c['host']}"

    def send(self, mail: OutboundEmail) -> str:
        m = EmailMessage()
        m["From"] = f"{self.c.get('from_name', '')} <{self.c['from_email']}>".strip()
        m["To"], m["Subject"], m["Message-ID"] = mail.to, mail.subject, mail.message_id
        if mail.in_reply_to:
            m["In-Reply-To"] = m["References"] = mail.in_reply_to
        m["List-Unsubscribe"] = f"<{mail.unsubscribe_url}>"
        m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        m.set_content(mail.body)
        with self._connect() as smtp:
            try:
                smtp.send_message(m)
            except smtplib.SMTPRecipientsRefused as e:
                raise ProviderError("The recipient address was refused", provider="email", bounced=True) from e
            except (OSError, smtplib.SMTPException) as e:
                raise ProviderError(f"The mail server rejected the message: {type(e).__name__}", provider="email",
                                    outcome_unknown=True) from e
        return mail.message_id

    def fetch_replies(self, since: date) -> Iterator[dict[str, Any]]:
        """Read replies and bounces from the mailbox over IMAP. Messages stay unread and untouched."""
        if not self.c.get("imap_host"):
            return
        try:
            with imaplib.IMAP4_SSL(self.c["imap_host"], timeout=20) as box:
                box.login(self.c["username"], self.c["password"])
                box.select("INBOX", readonly=True)
                _, data = box.search(None, f'(SINCE "{since:%d-%b-%Y}")')
                for num in (data[0] or b"").split()[-200:]:
                    _, raw = box.fetch(num.decode(), "(BODY.PEEK[])")
                    if raw and isinstance(raw[0], tuple):
                        yield parse_reply(message_from_bytes(raw[0][1], policy=default_policy))
        except (OSError, imaplib.IMAP4.error) as e:
            raise ProviderError(f"Could not read the mailbox: {type(e).__name__}", provider="email") from e


def parse_reply(m: Message) -> dict[str, Any]:
    refs = f"{m.get('In-Reply-To', '')} {m.get('References', '')}"
    bounce = m.get_content_type() == "multipart/report" or "mailer-daemon" in str(m.get("From", "")).lower()
    if bounce:  # delivery reports embed the original headers
        refs += " " + " ".join(str(p.get("Message-ID", "")) for p in m.walk() if p is not m)
    part = m.get_body(preferencelist=("plain",)) if isinstance(m, EmailMessage) else None
    text = part.get_content() if part else ""
    auto = str(m.get("Auto-Submitted", "no")).lower() != "no"
    return {"id": str(m.get("Message-ID", "")), "refs": [r for r in refs.split() if r.startswith("<")], "bounce": bounce,
            "auto": auto, "from": str(m.get("From", "")), "subject": str(m.get("Subject", "")), "text": strip_quoted(text)}


def strip_quoted(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if line.startswith(">") or (line.startswith("On ") and line.rstrip().endswith("wrote:")):
            break
        lines.append(line)
    return "\n".join(lines).strip()[:5000]


def google_token(creds: dict[str, Any]) -> str:
    s = get_settings()
    data = request_json("Google sign-in", "POST", "https://oauth2.googleapis.com/token", data={
        "grant_type": "refresh_token", "refresh_token": creds["refresh_token"],
        "client_id": creds.get("client_id") or s.google_oauth_client_id,
        "client_secret": creds.get("client_secret") or s.google_oauth_client_secret})
    return data["access_token"]


class GoogleAds(Real):
    """Search campaigns over the Google Ads REST interface. Creation is one atomic mutate with temporary
    resource names; the campaign is created PAUSED, then enabled, then read back."""

    def __init__(self, creds: dict[str, Any]) -> None:
        super().__init__(creds)
        self.cid = str(creds["customer_id"]).replace("-", "")
        self.base = f"https://googleads.googleapis.com/{get_settings().google_ads_version}/customers/{self.cid}"

    def _call(self, path: str, body: dict[str, Any], idempotent: bool = True) -> Any:
        headers = {"Authorization": f"Bearer {google_token(self.c)}"}
        if self.c.get("developer_token"):
            headers["developer-token"] = self.c["developer_token"]
        if self.c.get("login_customer_id"):
            headers["login-customer-id"] = str(self.c["login_customer_id"]).replace("-", "")
        return request_json("Google Ads", "POST", self.base + path, json=body, headers=headers, idempotent=idempotent, timeout=40)

    def _query(self, q: str) -> list[dict[str, Any]]:
        res = self._call("/googleAds:searchStream", {"query": q})
        return [r for chunk in (res if isinstance(res, list) else [res]) for r in chunk.get("results", [])]

    def test(self) -> str:
        rows = self._query("SELECT customer.descriptive_name, customer.currency_code FROM customer")
        return f"Connected to {rows[0]['customer'].get('descriptiveName', self.cid)}" if rows else "Connected"

    def ideas(self, seeds: list[str], city: str) -> list[KeywordIdea]:
        geo = self.c.get("geo_target_id")
        body: dict[str, Any] = {"language": "languageConstants/1000", "includeAdultKeywords": False,
                                "keywordPlanNetwork": "GOOGLE_SEARCH", "keywordSeed": {"keywords": seeds[:20]}}
        if geo:
            body["geoTargetConstants"] = [f"geoTargetConstants/{geo}"]
        out = []
        for r in self._call(":generateKeywordIdeas", body).get("results", [])[:60]:
            m = r.get("keywordIdeaMetrics", {})
            out.append(KeywordIdea(r["text"], int(m.get("avgMonthlySearches", 0)), m.get("competition", "UNKNOWN"),
                                   int(m.get("lowTopOfPageBidMicros", 0)) / 1e6, int(m.get("highTopOfPageBidMicros", 0)) / 1e6))
        return sorted(out, key=lambda k: -k.monthly_searches)

    def launch(self, spec: AdSpec) -> str:
        name = f"GrowthOS {spec.name} [{spec.key[:8]}]"
        existing = self._query("SELECT campaign.resource_name FROM campaign WHERE campaign.status != 'REMOVED' "
                               f"AND campaign.name = '{_gaql(name)}'")
        if existing:
            ref = existing[0]["campaign"]["resourceName"]
        else:
            ref = self._create(spec, name)
        self.set_active(ref, True)
        return ref

    def _create(self, spec: AdSpec, name: str) -> str:
        if not self.c.get("geo_target_id"):
            raise Invalid("Add a geo target ID to the Google Ads connection before launching")
        c, base = spec.content, f"customers/{self.cid}"
        budget, camp, group = f"{base}/campaignBudgets/-1", f"{base}/campaigns/-2", f"{base}/adGroups/-3"
        ops: list[dict[str, Any]] = [
            {"campaignBudgetOperation": {"create": {"resourceName": budget, "name": name, "explicitlyShared": False,
                                                    "amountMicros": str(int(spec.daily_budget * 1_000_000))}}},
            {"campaignOperation": {"create": {
                "resourceName": camp, "name": name, "status": "PAUSED", "advertisingChannelType": "SEARCH",
                "campaignBudget": budget, "targetSpend": {}, "startDateTime": f"{spec.start} 00:00:00", "endDateTime": f"{spec.end} 23:59:59",
                "networkSettings": {"targetGoogleSearch": True, "targetSearchNetwork": False, "targetContentNetwork": False},
                "geoTargetTypeSetting": {"positiveGeoTargetType": "PRESENCE"},
                "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING"}}},
            {"campaignCriterionOperation": {"create": {"campaign": camp, "location": {
                "geoTargetConstant": f"geoTargetConstants/{self.c['geo_target_id']}"}}}},
            {"adGroupOperation": {"create": {"resourceName": group, "campaign": camp, "name": "Main", "status": "ENABLED",
                                             "type": "SEARCH_STANDARD"}}},
            {"adGroupAdOperation": {"create": {"adGroup": group, "status": "ENABLED", "ad": {
                "finalUrls": [spec.final_url], "responsiveSearchAd": {
                    "headlines": [{"text": h} for h in c["headlines"]], "descriptions": [{"text": d} for d in c["descriptions"]]}}}}},
        ]
        ops += [{"campaignCriterionOperation": {"create": {"campaign": camp, "negative": True,
                 "keyword": {"text": k, "matchType": "PHRASE"}}}} for k in c.get("negative_keywords", [])]
        ops += [{"adGroupCriterionOperation": {"create": {"adGroup": group, "status": "ENABLED",
                 "keyword": {"text": k, "matchType": "PHRASE"}}}} for k in c["keywords"]]
        res = self._call("/googleAds:mutate", {"mutateOperations": ops}, idempotent=False)
        for r in res.get("mutateOperationResponses", []):
            if "campaignResult" in r:
                return r["campaignResult"]["resourceName"]
        raise ProviderError("Google Ads did not return the new campaign", provider="google_ads", outcome_unknown=True)

    def is_live(self, ref: str) -> bool:
        rows = self._query(f"SELECT campaign.status FROM campaign WHERE campaign.resource_name = '{_gaql(ref)}'")
        return bool(rows) and rows[0]["campaign"]["status"] == "ENABLED"

    def set_active(self, ref: str, active: bool) -> None:
        self._call("/campaigns:mutate", {"operations": [{"update": {
            "resourceName": ref, "status": "ENABLED" if active else "PAUSED"}, "updateMask": "status"}]})

    def set_daily_budget(self, ref: str, amount: float) -> None:
        rows = self._query(f"SELECT campaign.campaign_budget FROM campaign WHERE campaign.resource_name = '{_gaql(ref)}'")
        if not rows:
            raise ProviderError("That campaign no longer exists in Google Ads", provider="google_ads")
        self._call("/campaignBudgets:mutate", {"operations": [{"update": {
            "resourceName": rows[0]["campaign"]["campaignBudget"], "amountMicros": str(int(amount * 1_000_000))},
            "updateMask": "amountMicros"}]})

    def metrics(self, ref: str, since: date, until: date) -> list[AdMetrics]:
        rows = self._query("SELECT segments.date, metrics.impressions, metrics.clicks, metrics.cost_micros FROM campaign "
                           f"WHERE campaign.resource_name = '{_gaql(ref)}' AND segments.date BETWEEN '{since}' AND '{until}'")
        return [AdMetrics(date.fromisoformat(r["segments"]["date"]), int(r["metrics"].get("impressions", 0)),
                          int(r["metrics"].get("clicks", 0)), int(r["metrics"].get("costMicros", 0)) / 1e6) for r in rows]


def _gaql(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


class MetaAds(Real):
    """Lead campaigns through the Marketing API. The lifetime budget is set at Meta, so Meta itself
    enforces the approved maximum."""

    def __init__(self, creds: dict[str, Any]) -> None:
        super().__init__(creds)
        self.base = f"https://graph.facebook.com/{get_settings().meta_graph_version}"
        self.acct = "act_" + str(creds["ad_account_id"]).removeprefix("act_")

    def _req(self, method: str, path: str, *, key: str = "", **kw: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.c['access_token']}"}
        if key:
            headers["X-Client-Idempotent-Key"] = key
        return request_json("Meta", method, f"{self.base}/{path}", headers=headers, idempotent=method == "GET" or bool(key), **kw)

    def test(self) -> str:
        return f"Connected to {self._req('GET', self.acct, params={'fields': 'name,account_status'}).get('name', self.acct)}"

    def launch(self, spec: AdSpec) -> str:
        c, k = spec.content, spec.key
        if not self.c.get("page_id") or not self.c.get("lead_form_id") or not c.get("image_hash"):
            raise Invalid("Meta campaigns need a Page ID, a lead form ID and an uploaded image hash before launch")
        camp = self._req("POST", f"{self.acct}/campaigns", key=f"{k}-campaign", json={
            "name": f"GrowthOS {spec.name}", "objective": "OUTCOME_LEADS", "status": "PAUSED", "special_ad_categories": [],
            "is_adset_budget_sharing_enabled": False})["id"]
        geo = spec.audience.get("geo") or {}
        locations = [{"latitude": p["lat"], "longitude": p["lng"], "radius": p.get("radius_km", 5), "distance_unit": "kilometer"}
                     for p in geo.get("points", [])]
        if not locations:
            raise Invalid("Choose at least one target area for this campaign")
        adset = self._req("POST", f"{self.acct}/adsets", key=f"{k}-adset", json={
            "name": spec.name, "campaign_id": camp, "status": "ACTIVE", "billing_event": "IMPRESSIONS",
            "optimization_goal": "LEAD_GENERATION", "bid_strategy": "LOWEST_COST_WITHOUT_CAP", "destination_type": "ON_AD",
            "lifetime_budget": int(spec.total_budget * 100), "promoted_object": {"page_id": self.c["page_id"]},
            "start_time": f"{spec.start}T00:00:00+0530", "end_time": f"{spec.end}T23:59:59+0530",
            "targeting": {"geo_locations": {"custom_locations": locations}, "age_min": max(18, int(spec.audience.get("age_min", 25)))}})["id"]
        creative = self._req("POST", f"{self.acct}/adcreatives", key=f"{k}-creative", json={
            "name": spec.name, "object_story_spec": {"page_id": self.c["page_id"], "link_data": {
                "message": c["primary_text"], "name": c["headline"], "description": c.get("description", ""),
                "image_hash": c["image_hash"], "link": spec.final_url,
                "call_to_action": {"type": c.get("cta", "LEARN_MORE"), "value": {"lead_gen_form_id": self.c["lead_form_id"]}}}}})["id"]
        self._req("POST", f"{self.acct}/ads", key=f"{k}-ad", json={
            "name": spec.name, "adset_id": adset, "creative": {"creative_id": creative}, "status": "ACTIVE"})
        self.set_active(camp, True)
        return camp

    def is_live(self, ref: str) -> bool:
        return self._req("GET", ref, params={"fields": "effective_status"}).get("effective_status") == "ACTIVE"

    def set_active(self, ref: str, active: bool) -> None:
        self._req("POST", ref, json={"status": "ACTIVE" if active else "PAUSED"})

    def set_daily_budget(self, ref: str, amount: float) -> None:
        raise Invalid("Meta campaigns here use a fixed lifetime budget. Launch a new campaign to change it.")

    def metrics(self, ref: str, since: date, until: date) -> list[AdMetrics]:
        rows = self._req("GET", f"{ref}/insights", params={
            "fields": "impressions,clicks,spend", "time_increment": 1,
            "time_range": f'{{"since":"{since}","until":"{until}"}}'}).get("data", [])
        return [AdMetrics(date.fromisoformat(r["date_start"]), int(r.get("impressions", 0)), int(r.get("clicks", 0)),
                          float(r.get("spend", 0))) for r in rows]

    def lead(self, leadgen_id: str) -> dict[str, Any]:
        data = self._req("GET", leadgen_id, params={"fields": "created_time,id,ad_id,campaign_id,form_id,field_data"})
        fields = {f["name"]: (f.get("values") or [""])[0] for f in data.get("field_data", [])}
        return {"fields": fields, "campaign_id": data.get("campaign_id"), "id": data["id"]}


class WhatsApp(Real):
    def _send(self, to: str, payload: dict[str, Any]) -> str:
        url = f"https://graph.facebook.com/{get_settings().meta_graph_version}/{self.c['phone_number_id']}/messages"
        res = request_json("WhatsApp", "POST", url, idempotent=False, headers={"Authorization": f"Bearer {self.c['access_token']}"},
                           json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload})
        return res["messages"][0]["id"]

    def test(self) -> str:
        url = f"https://graph.facebook.com/{get_settings().meta_graph_version}/{self.c['phone_number_id']}"
        res = request_json("WhatsApp", "GET", url, headers={"Authorization": f"Bearer {self.c['access_token']}"},
                           params={"fields": "display_phone_number,verified_name"})
        return f"Connected to {res.get('verified_name', '')} {res.get('display_phone_number', '')}".strip()

    def send_text(self, to: str, body: str) -> str:
        return self._send(to, {"type": "text", "text": {"preview_url": False, "body": body[:4096]}})

    def send_template(self, to: str, template: str, language: str, params: list[str]) -> str:
        return self._send(to, {"type": "template", "template": {"name": template, "language": {"code": language}, "components": [
            {"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}] if params else []}})


class GoogleCalendar(Real):
    BASE = "https://www.googleapis.com/calendar/v3"

    @property
    def cal(self) -> str:
        return self.c.get("calendar_id") or "primary"

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        return request_json("Google Calendar", method, self.BASE + path, headers={"Authorization": f"Bearer {google_token(self.c)}"}, **kw)

    def test(self) -> str:
        t = datetime.now(UTC)
        self.busy(t, t + timedelta(hours=1))
        return f"Can read availability for {self.cal}"

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        res = self._req("POST", "/freeBusy", json={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": self.cal}]})
        entry: dict[str, Any] = next(iter(res.get("calendars", {}).values()), {})
        if entry.get("errors"):
            raise ProviderError("Google Calendar could not read that calendar", provider="google_calendar")
        return [(datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])) for b in entry.get("busy", [])]

    def create(self, event_id: str, title: str, start: datetime, end: datetime, notes: str) -> str:
        """`event_id` is our appointment id, so a retry cannot create a second event."""
        try:
            self._req("POST", f"/calendars/{self.cal}/events", json={
                "id": event_id, "summary": title, "description": notes,
                "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}})
        except ProviderError as e:
            if e.details.get("http_status") != 409:
                raise
        return event_id

    def cancel(self, event_id: str) -> None:
        try:
            self._req("DELETE", f"/calendars/{self.cal}/events/{event_id}")
        except ProviderError as e:
            if e.details.get("http_status") not in (404, 410):
                raise


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlsplit(url if "://" in url else f"https://{url}").hostname
    return host.removeprefix("www.").lower() if host else None
