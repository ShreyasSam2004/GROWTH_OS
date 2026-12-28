"""Typed campaign content. The same models validate AI output and human edits, so provider limits hold
whoever wrote the copy."""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from growthos.core.errors import Invalid

H30 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=30)]
D90 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=90)]
KW = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FollowUpStep(Content):
    after_days: int = Field(ge=1, le=30)
    subject: str = Field(max_length=120)
    body: str = Field(max_length=1500)


class EmailContent(Content):
    """`{name}` and `{company}` are filled per recipient. Per-recipient drafts are stored as messages."""
    subject: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=20, max_length=3000)
    follow_ups: list[FollowUpStep] = Field(default_factory=list, max_length=3)


class GoogleAdsContent(Content):
    keywords: list[KW] = Field(min_length=1, max_length=20)
    negative_keywords: list[KW] = Field(default_factory=list, max_length=20)
    headlines: list[H30] = Field(min_length=3, max_length=15)
    descriptions: list[D90] = Field(min_length=2, max_length=4)

    @field_validator("headlines", "descriptions")
    @classmethod
    def _distinct(cls, v: list[str]) -> list[str]:
        if len({x.lower() for x in v}) != len(v):
            raise ValueError("each line must be different")
        return v


class MetaAdsContent(Content):
    primary_text: str = Field(min_length=20, max_length=600)
    headline: str = Field(min_length=3, max_length=40)
    description: str = Field(default="", max_length=60)
    cta: Literal["LEARN_MORE", "GET_QUOTE", "SIGN_UP", "CONTACT_US"] = "GET_QUOTE"
    image_brief: str = Field(default="", max_length=600)
    image_hash: str = Field(default="", max_length=200)  # from the Meta image library; needed for real launches


class SocialPost(Content):
    platform: Literal["facebook", "instagram", "google_business"]
    text: str = Field(min_length=10, max_length=1500)


class SocialContent(Content):
    posts: list[SocialPost] = Field(min_length=1, max_length=10)


class ReferralContent(Content):
    headline: str = Field(max_length=100)
    message: str = Field(max_length=800)
    referrer_reward: str = Field(max_length=120)
    friend_reward: str = Field(default="", max_length=120)
    terms: str = Field(max_length=600)


class Section(Content):
    heading: str = Field(max_length=120)
    body: str = Field(max_length=2500)


class QA(Content):
    question: str = Field(max_length=200)
    answer: str = Field(max_length=1000)


class PageContent(Content):
    headline: str = Field(min_length=5, max_length=120)
    subheadline: str = Field(default="", max_length=240)
    meta_description: str = Field(default="", max_length=170)
    sections: list[Section] = Field(default_factory=list, max_length=8)
    faqs: list[QA] = Field(default_factory=list, max_length=8)
    cta: str = Field(default="Request a consultation", max_length=40)
    show_estimator: bool = False


class PagePlan(Content):
    title: str = Field(max_length=120)
    content: PageContent


class PersonalisedEmail(Content):
    lead_id: str
    subject: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=20, max_length=2500)
    evidence_used: str = Field(default="", max_length=300)


class EmailBatch(Content):
    emails: list[PersonalisedEmail]
    follow_ups: list[FollowUpStep] = Field(max_length=3)


class LeadExplanation(Content):
    lead_id: str
    explanation: str = Field(max_length=500)


class LeadExplanations(Content):
    items: list[LeadExplanation]


class ChannelPlan(Content):
    channel: Literal["email", "google_ads", "meta_ads", "seo", "referral"]
    segment: Literal["b2b", "b2c"]
    budget: float = Field(ge=0)
    why: str = Field(max_length=400)


class Strategy(Content):
    summary: str = Field(max_length=700)
    focus_segments: list[str] = Field(max_length=6)
    focus_areas: list[str] = Field(max_length=8)
    channels: list[ChannelPlan] = Field(min_length=1, max_length=6)
    messages: list[str] = Field(max_length=5)
    success_measures: list[str] = Field(max_length=5)
    risks: list[str] = Field(max_length=5)


class CustomerProfile(Content):
    name: str = Field(max_length=100)
    kind: Literal["b2b", "b2c"]
    description: str = Field(max_length=500)
    pains: list[str] = Field(max_length=6)
    best_channels: list[str] = Field(max_length=5)


class Fact(Content):
    statement: str = Field(max_length=300)
    basis: Literal["website", "owner", "inferred"]


class Intelligence(Content):
    customer_profiles: list[CustomerProfile] = Field(max_length=6)
    selling_points: list[str] = Field(max_length=8)
    facts: list[Fact] = Field(max_length=15)
    competitor_positioning: str = Field(max_length=800)
    opportunities: list[str] = Field(max_length=6)
    suggested_strategy: str = Field(max_length=900)


CONTENT_MODELS: dict[str, type[Content]] = {
    "email": EmailContent, "google_ads": GoogleAdsContent, "meta_ads": MetaAdsContent, "seo": PagePlan,
    "landing_page": PagePlan, "social": SocialContent, "referral": ReferralContent,
}


def validate_content(channel: str, content: dict[str, Any]) -> dict[str, Any]:
    from pydantic import ValidationError

    try:
        return CONTENT_MODELS[channel].model_validate(content).model_dump()
    except ValidationError as e:
        first = e.errors()[0]
        raise Invalid(f"{' '.join(str(x) for x in first['loc']).replace('_', ' ')}: {first['msg']}",
                      errors=[{"field": ".".join(map(str, x["loc"])), "message": x["msg"]} for x in e.errors()]) from e
