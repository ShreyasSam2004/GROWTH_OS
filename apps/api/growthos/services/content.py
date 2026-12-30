"""Typed campaign content. The same models validate AI output and human edits, so provider limits hold
whoever wrote the copy."""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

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


AUDIENCES = Literal["", "new_businesses", "not_contacted", "no_reply", "interested", "quoted", "customers", "lost", "everyone", "named"]


class EmailRequest(Content):
    """Who to email, about what and when, read from the owner's own words. Dates and times are the business's local ones."""
    cannot: str = Field(default="", max_length=240)  # why this request cannot be carried out here; empty when it can
    audience: AUDIENCES = ""
    people: Literal["any", "b2b", "b2c"] = "any"
    segment: str = Field(default="", max_length=60)  # a segment key, or plain words when no key fits
    city: str = Field(default="", max_length=80)
    area: str = Field(default="", max_length=80)
    names: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]] = Field(default_factory=list, max_length=20)
    count: int = Field(default=0, ge=0, le=1000)  # 0 when they give no number
    about: str = Field(default="", max_length=600)
    own_words: bool = False
    subject: str = Field(default="", max_length=120)
    words: str = Field(default="", max_length=2800)  # only the owner's own wording
    date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    time: str = Field(default="", pattern=r"^(\d{2}:\d{2})?$")
    follow_ups: int = Field(default=-1, ge=-1, le=3)  # -1 when they do not say
    every_days: int = Field(default=0, ge=0, le=90)  # 0 unless they ask for it to be repeated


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


Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=70)]
Tagword = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^#?\w{2,40}$")]


class ImageDesign(Content):
    """What a branded picture says. Colours, logo and layout come from the brand kit."""
    template: Literal["ai", "statement", "checklist", "question", "photo"] = "statement"
    scene: str = Field(default="", max_length=600)  # ai only: what the image model should show
    headline: str = Field(default="", max_length=90)
    points: list[Line] = Field(default_factory=list, max_length=5)
    footer: str = Field(default="", max_length=60)
    photo_id: str = Field(default="", max_length=40)  # one of the owner's own uploaded photos
    take: int = Field(default=1, ge=1, le=99)  # ai only: raised to ask for another version of the same scene


class Clip(Content):
    """A short video with sound, made by the video model in one continuous shot."""
    scene: str = Field(default="", max_length=900)
    sound: str = Field(default="", max_length=160)
    headline: str = Field(default="", max_length=60)
    seconds: int = Field(default=8, ge=4, le=12)
    take: int = Field(default=1, ge=1, le=99)


class Scene(Content):
    headline: str = Field(min_length=2, max_length=60)
    text: str = Field(default="", max_length=130)


class PostDesign(Content):
    image: ImageDesign = Field(default_factory=ImageDesign)
    clip: Clip = Field(default_factory=Clip)
    scenes: list[Scene] = Field(default_factory=list, max_length=6)


class PlannedPost(Content):
    platforms: list[Literal["facebook", "instagram"]] = Field(min_length=1, max_length=2)
    format: Literal["image", "reel"] = "image"
    caption: str = Field(min_length=2, max_length=1800)
    hashtags: list[Tagword] = Field(default_factory=list, max_length=8)
    design: PostDesign
    alt_text: str = Field(default="", max_length=400)

    @field_validator("hashtags")
    @classmethod
    def _bare(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(x.lstrip("#") for x in v))

    @model_validator(mode="after")
    def _complete(self) -> "PlannedPost":
        image = self.design.image
        if self.format == "reel" and not self.design.clip.scene.strip() and len(self.design.scenes) < 2:
            raise ValueError("describe the video, or write at least two scenes")
        if self.format == "image" and image.template == "ai" and not image.scene.strip():
            raise ValueError("describe what the picture should show")
        if self.format == "image" and image.template not in ("photo", "ai") and not image.headline.strip():
            raise ValueError("write a headline for the picture")
        return self


class RequestedPost(Content):
    """One post read from the owner's own words. Dates and times are the business's local ones."""
    cannot: str = Field(default="", max_length=240)  # why this request cannot be carried out here; empty when it can
    platforms: list[Literal["facebook", "instagram"]] = Field(default_factory=list, max_length=2)  # only those the owner named
    right_away: bool = False
    date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    time: str = Field(default="", pattern=r"^(\d{2}:\d{2})?$")
    own_words: bool = False
    format: Literal["image", "reel"] = "image"
    caption: str = Field(default="", max_length=1800)
    hashtags: list[Tagword] = Field(default_factory=list, max_length=8)
    design: PostDesign = Field(default_factory=PostDesign)
    alt_text: str = Field(default="", max_length=400)


class SocialPlan(Content):
    theme: str = Field(max_length=120)
    posts: list[PlannedPost] = Field(min_length=1, max_length=16)


CTA = Literal["LEARN_MORE", "GET_QUOTE", "SIGN_UP", "CONTACT_US"]


class MetaVariant(Content):
    primary_text: str = Field(min_length=20, max_length=600)
    headline: str = Field(min_length=3, max_length=40)
    description: str = Field(default="", max_length=60)
    cta: CTA = "GET_QUOTE"
    design: ImageDesign = Field(default_factory=ImageDesign)
    media_id: str = Field(default="", max_length=40)  # set by the server when the picture is made
    media_job: str = Field(default="", max_length=40)  # set by the server while the picture is being made


class MetaAudience(Content):
    name: str = Field(min_length=2, max_length=60)
    areas: list[str] = Field(default_factory=list, max_length=8)
    age_min: int = Field(default=25, ge=18, le=65)
    age_max: int = Field(default=65, ge=18, le=65)

    @model_validator(mode="after")
    def _ages(self) -> "MetaAudience":
        if self.age_max < self.age_min:
            raise ValueError("the oldest age must not be below the youngest")
        return self


class MetaAdsContent(Content):
    primary_text: str = Field(min_length=20, max_length=600)
    headline: str = Field(min_length=3, max_length=40)
    description: str = Field(default="", max_length=60)
    cta: CTA = "GET_QUOTE"
    image_brief: str = Field(default="", max_length=600)
    image_hash: str = Field(default="", max_length=200)  # optional: a picture already in the Meta image library
    design: ImageDesign = Field(default_factory=ImageDesign)
    media_id: str = Field(default="", max_length=40)
    media_job: str = Field(default="", max_length=40)
    variants: list[MetaVariant] = Field(default_factory=list, max_length=3)  # further versions that run beside the first
    audiences: list[MetaAudience] = Field(default_factory=list, max_length=3)
    special_category: Literal["NONE", "HOUSING", "EMPLOYMENT", "CREDIT", "FINANCIAL_PRODUCTS_SERVICES"] = "NONE"


class SocialPost(Content):
    platform: Literal["facebook", "instagram", "google_business"]
    text: str = Field(min_length=10, max_length=1500)


class SocialContent(Content):
    """A content plan. Its Facebook and Instagram posts are rows of their own; `posts` holds text to post by hand."""
    theme: str = Field(default="", max_length=120)
    link: str = Field(default="", max_length=300)  # added to Facebook posts, fixed when the plan is drafted
    posts: list[SocialPost] = Field(default_factory=list, max_length=10)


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
