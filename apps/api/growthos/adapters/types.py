"""Provider-neutral shapes and interfaces. Real and simulated adapters implement the same protocols."""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol


@dataclass
class Place:
    ref: str
    name: str
    category: str
    address: str = ""
    locality: str = ""
    city: str = ""
    lat: float | None = None
    lng: float | None = None
    website: str | None = None
    phone: str | None = None
    rating: float | None = None
    reviews: int | None = None
    source_url: str | None = None


@dataclass
class Person:
    name: str
    role: str
    email: str | None = None
    email_status: str = "unknown"
    phone: str | None = None
    confidence: int = 0
    source_url: str | None = None


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[str] = field(default_factory=list)


@dataclass
class KeywordIdea:
    text: str
    monthly_searches: int
    competition: str
    low_bid: float
    high_bid: float


@dataclass
class OutboundEmail:
    to: str
    subject: str
    body: str
    message_id: str
    unsubscribe_url: str
    in_reply_to: str | None = None


@dataclass
class AdMetrics:
    day: date
    impressions: int
    clicks: int
    spend: float


@dataclass
class AdSpec:
    """Everything needed to create one advertising campaign at a provider."""
    key: str  # our campaign id; used for naming and idempotency
    name: str
    daily_budget: float
    total_budget: float
    start: date
    end: date
    content: dict[str, Any]
    audience: dict[str, Any]
    final_url: str


class PlacesAdapter(Protocol):
    simulated: bool
    def search(self, query: str, city: str, limit: int) -> list[Place]: ...


class PeopleAdapter(Protocol):
    simulated: bool
    def find(self, domain: str, roles: list[str], limit: int) -> list[Person]: ...


class VerifierAdapter(Protocol):
    simulated: bool
    def verify(self, email: str) -> str: ...  # valid | invalid | accept_all | unknown


class WebsiteAdapter(Protocol):
    simulated: bool
    def fetch(self, url: str) -> Page: ...


class EmailAdapter(Protocol):
    simulated: bool
    def send(self, mail: OutboundEmail) -> str: ...


class AdsAdapter(Protocol):
    simulated: bool
    def launch(self, spec: AdSpec) -> str: ...
    def is_live(self, ref: str) -> bool: ...
    def set_active(self, ref: str, active: bool) -> None: ...
    def set_daily_budget(self, ref: str, amount: float) -> None: ...
    def metrics(self, ref: str, since: date, until: date) -> list[AdMetrics]: ...


class KeywordAdapter(Protocol):
    simulated: bool
    def ideas(self, seeds: list[str], city: str) -> list[KeywordIdea]: ...


class WhatsAppAdapter(Protocol):
    simulated: bool
    def send_text(self, to: str, body: str) -> str: ...
    def send_template(self, to: str, template: str, language: str, params: list[str]) -> str: ...


class CalendarAdapter(Protocol):
    simulated: bool
    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]: ...
    def create(self, event_id: str, title: str, start: datetime, end: datetime, notes: str) -> str: ...
    def cancel(self, event_id: str) -> None: ...
