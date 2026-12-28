"""Industry profiles are data plus optional hooks. The core never imports a specific industry; it asks
this registry, and modules listed in INDUSTRY_MODULES register themselves."""
import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

INDUSTRY_MODULES = ("growthos.industries.catalog", "growthos.industries.solar")


@dataclass(frozen=True)
class Segment:
    key: str
    label: str
    kind: str  # b2b | b2c
    query: str = ""  # what to search a places directory for
    roles: tuple[str, ...] = ()  # decision-makers
    pains: tuple[str, ...] = ()
    fit: float = 0.7  # prior product-market fit for scoring, 0..1


@dataclass(frozen=True)
class EstimatorField:
    key: str
    label: str
    type: str = "number"
    unit: str = ""
    required: bool = True
    default: float | None = None
    options: tuple[str, ...] = ()
    label_ta: str = ""


@dataclass(frozen=True)
class Estimator:
    title: str
    fields: tuple[EstimatorField, ...]
    compute: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]  # (inputs, assumptions) -> result
    assumptions: dict[str, Any]


@dataclass(frozen=True)
class Industry:
    key: str
    label: str
    segments: tuple[Segment, ...]
    keywords: tuple[str, ...]
    usps: tuple[str, ...] = ()
    faqs: tuple[tuple[str, str], ...] = ()
    qualifying: tuple[tuple[str, str, str], ...] = ()  # (attribute, question, question_ta)
    appointment_label: str = "Consultation"
    appointment_label_ta: str = "ஆலோசனை"
    appointment_minutes: int = 45
    estimator: Estimator | None = None
    # Hooks. suitability(lead_attributes, segment_kind) -> (0..1 or None, reason)
    suitability: Callable[[dict[str, Any], str], tuple[float | None, str]] | None = None
    tools: tuple[Any, ...] = ()
    capabilities: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    def of_kind(self, kind: str) -> list[Segment]:
        return [s for s in self.segments if s.kind == kind]

    def segment(self, key: str) -> Segment | None:
        return next((s for s in self.segments if s.key == key), None)


_registry: dict[str, Industry] = {}


def register(industry: Industry) -> None:
    _registry[industry.key] = industry


def all_industries() -> dict[str, Industry]:
    # Always walk the full list: something may already have imported one module directly, and imports are cached.
    for module in INDUSTRY_MODULES:
        importlib.import_module(module)
    return _registry


def get_industry(key: str) -> Industry:
    reg = all_industries()
    return reg.get(key) or reg["local_services"]
