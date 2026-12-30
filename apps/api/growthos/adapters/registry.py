"""Provider catalogue and the single place where real versus simulated is decided.

* Demo organisation: always simulated, even if real credentials exist.
* Live organisation: real, or IntegrationNotConfigured. Never a silent simulation.
"""
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from growthos.adapters import google_ai, meta, real, simulated, standin
from growthos.adapters.meta import SCOPES
from growthos.core.db import org_of
from growthos.core.errors import IntegrationNotConfigured, ProviderError
from growthos.core.security import decrypt_json
from growthos.models import Integration, Organization


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    secret: bool = False
    required: bool = True
    help: str = ""


@dataclass(frozen=True)
class Provider:
    key: str
    name: str
    category: str
    purpose: str
    fields: tuple[Field, ...]
    permissions: tuple[str, ...]
    docs: str
    real: Callable[[dict[str, Any]], Any]
    simulated: Callable[[dict[str, Any]], Any]
    unit_cost: Decimal = Decimal(0)  # INR estimate per operation, for spend limits
    test: Callable[[Any], str] | None = None
    module: str = ""  # industry this provider belongs to, if any
    needs_credentials: bool = True
    shares: str = ""  # uses another provider's connection, and is shown as part of it


PROVIDERS: dict[str, Provider] = {}


def add_provider(p: Provider) -> None:
    PROVIDERS[p.key] = p


KEY = Field("api_key", "API key", secret=True)
GOOGLE_OAUTH = (Field("refresh_token", "OAuth refresh token", True), Field("client_id", "OAuth client ID", required=False,
                help="Leave empty to use the platform's client"), Field("client_secret", "OAuth client secret", True, False))

for _p in (
    Provider("google_ai", "Google AI (Gemini)", "AI", "Makes the pictures and videos for your posts and adverts. Google bills your own account",
             (Field("api_key", "Gemini API key", secret=True, help="Create one in Google AI Studio"),), ("A Google AI Studio project with billing switched on. These models have no free tier",),
             "https://aistudio.google.com/docs/omni", google_ai.GoogleMedia, standin.SimMedia, Decimal("4.44"), lambda a: a.test()),
    Provider("google_places", "Google Places", "Discovery", "Find businesses by type and location", (KEY,),
             ("Places API (New) enabled", "Billing enabled on the Google Cloud project"),
             "https://developers.google.com/maps/documentation/places/web-service/text-search", real.GooglePlaces, simulated.SimPlaces,
             Decimal("3.10"), lambda a: f"Search works: found {len(a.search('school', 'Chennai', 1))} result"),
    Provider("website", "Website research", "Discovery", "Read a business's public website", (), ("None. Reads public pages only",),
             "", real.Website, simulated.SimWebsite, needs_credentials=False),
    Provider("apollo", "Apollo", "Enrichment", "Find decision-makers at a company", (KEY,),
             ("Master API key", "Credits for people enrichment"), "https://docs.apollo.io/reference/people-api-search", real.Apollo,
             simulated.SimPeople, Decimal("9.00"), lambda a: f"Search works: found {len(a.find('apollo.io', [], 1))} person"),
    Provider("hunter", "Hunter", "Enrichment", "Find and verify professional email addresses", (KEY,), ("Any paid or free plan",),
             "https://hunter.io/api-documentation/v2", real.Hunter, simulated.SimPeople, Decimal("2.50"),
             lambda a: f"Verifier works: {a.verify('support@hunter.io')}"),
    Provider("email", "Email (your mailbox)", "Outreach", "Send approved outreach and read replies",
             (Field("host", "SMTP host"), Field("port", "SMTP port", help="587 or 465"), Field("username", "Username", required=False),
              Field("password", "Password or app password", True, False), Field("from_email", "From address"), Field("from_name", "From name"),
              Field("postal_address", "Business postal address", help="Shown in every outreach footer"),
              Field("imap_host", "IMAP host", required=False, help="Needed to detect replies and bounces")),
             ("SPF, DKIM and DMARC set up for your domain", "Your mailbox provider allows business outreach"),
             "https://support.google.com/a/answer/81126", real.SmtpEmail, simulated.SimEmail, test=lambda a: a.test()),
    Provider("google_ads", "Google Ads", "Advertising", "Keyword research and search campaigns",
             (Field("customer_id", "Customer ID"), Field("developer_token", "Developer token", True, False), *GOOGLE_OAUTH,
              Field("login_customer_id", "Manager account ID", required=False),
              Field("geo_target_id", "Geo target ID", help="Google's location ID for your city")),
             ("Google Ads API access approved by Google", "OAuth scope: adwords"),
             "https://developers.google.com/google-ads/api/docs/start", real.GoogleAds, simulated.SimGoogleAds, test=lambda a: a.test()),
    Provider("meta_ads", "Facebook and Instagram", "Advertising", "Publish posts and reels, run lead adverts and read results",
             (Field("access_token", "System user access token", True), Field("ad_account_id", "Ad account ID"), Field("page_id", "Page ID"),
              Field("lead_form_id", "Lead form ID", required=False, help="Needed for adverts. In Meta Business Suite, open Instant forms and copy the form's ID"),
              Field("instagram_id", "Instagram business account ID", required=False, help="Needed for Instagram posts")),
             (*SCOPES, "Meta app review for these permissions"),
             "https://developers.facebook.com/docs/marketing-api", meta.MetaAds, simulated.SimMetaAds, test=lambda a: a.test()),
    Provider("meta_social", "Facebook and Instagram posts", "Advertising", "Publish posts and reels", (), (),
             "https://developers.facebook.com/docs/instagram-platform", meta.MetaSocial, simulated.SimMetaSocial, shares="meta_ads"),
    Provider("whatsapp", "WhatsApp Cloud API", "Conversations", "Answer and follow up on WhatsApp",
             (Field("access_token", "System user access token", True), Field("phone_number_id", "Phone number ID"),
              Field("follow_up_template", "Approved follow-up template name", required=False,
                    help="Used outside the 24-hour window. Takes one parameter: the customer's name")),
             ("whatsapp_business_messaging", "Webhook subscribed to messages", "Approved message templates"),
             "https://developers.facebook.com/docs/whatsapp/cloud-api", real.WhatsApp, simulated.SimWhatsApp, Decimal("0.90"),
             lambda a: a.test()),
    Provider("google_calendar", "Google Calendar", "Appointments", "Check availability and book visits",
             (*GOOGLE_OAUTH, Field("calendar_id", "Calendar ID", required=False, help="Defaults to your primary calendar")),
             ("OAuth scope: calendar.events", "OAuth scope: calendar.freebusy"),
             "https://developers.google.com/workspace/calendar/api", real.GoogleCalendar, simulated.SimCalendar, test=lambda a: a.test()),
):
    add_provider(_p)


def org_mode(db: Session) -> str:
    if "mode" not in db.info:
        db.info["mode"] = db.scalar(select(Organization.mode).where(Organization.id == org_of(db)))
    return db.info["mode"]


def credentials(db: Session, provider: str) -> dict[str, Any] | None:
    row = db.scalar(select(Integration).where(Integration.provider == (PROVIDERS[provider].shares or provider)))
    return decrypt_json(row.credentials) if row and row.credentials else None


def is_connected(db: Session, provider: str) -> bool:
    if org_mode(db) == "demo" or not PROVIDERS[provider].needs_credentials:
        return True
    return db.scalar(select(Integration.id).where(Integration.provider == (PROVIDERS[provider].shares or provider), Integration.credentials.is_not(None))) is not None


def get_adapter(db: Session, provider: str, **context: Any) -> Any:
    p = PROVIDERS[provider]
    if org_mode(db) == "demo":
        return p.simulated({"org_id": str(org_of(db)), **context})
    if not p.needs_credentials:
        return p.real({})
    creds = credentials(db, provider)
    if creds is None:
        raise IntegrationNotConfigured(f"{p.name} is not connected. Add it in Integrations.", provider=provider)
    try:
        return p.real(creds)
    except KeyError as e:
        raise ProviderError(f"{p.name} is missing a required setting: {e}", provider=provider) from e
