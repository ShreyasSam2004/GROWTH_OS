"""Facebook and Instagram: the Marketing API, publishing, insights and Facebook Login.

Written against Meta's public documentation for Graph API v27.0. Every method raises ProviderError on failure
and nothing here invents data.
"""
import base64
import hashlib
import hmac
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from growthos.adapters.types import AdMetrics, AdSpec, PostSpec, Published
from growthos.config import get_settings
from growthos.core.errors import Invalid, ProviderError
from growthos.core.http import request_json
from growthos.core.security import content_hash

SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_metadata", "pages_manage_ads", "leads_retrieval", "read_insights",
          "ads_management", "ads_read", "instagram_basic", "instagram_content_publish", "instagram_manage_insights", "business_management")


def graph() -> str:
    return f"https://graph.facebook.com/{get_settings().meta_graph_version}"


def call(token: str, method: str, path: str, *, key: str = "", idempotent: bool | None = None, proof: bool = False, params: dict[str, Any] | None = None, **kw: Any) -> Any:
    """One Graph API request. The token travels in a header, never in the address, so it cannot end up in logs."""
    headers = {"Authorization": f"Bearer {token}", **({"X-Client-Idempotent-Key": key} if key else {})}
    params = dict(params or {})
    if proof and (secret := get_settings().meta_app_secret):
        params["appsecret_proof"] = hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()
    url = path if path.startswith("https://") else f"{graph()}/{path}"
    try:
        return request_json("Meta", method, url, headers=headers, params=params or None, idempotent=method == "GET" or bool(key) if idempotent is None else idempotent, **kw)
    except ProviderError as e:
        if e.details.get("provider_code") == 190:
            raise ProviderError("Meta no longer accepts this connection. Connect your Facebook account again in Integrations.", provider="Meta", reconnect=True) from e
        raise


class _Meta:
    simulated = False

    def __init__(self, creds: dict[str, Any]) -> None:
        self.c = creds
        self.proof = creds.get("connected_with") == "facebook_login"  # tokens made by this app's own sign-in can carry proof of it

    def _req(self, method: str, path: str, **kw: Any) -> Any:
        return call(self.c["access_token"], method, path, proof=self.proof, **kw)


# ---------------------------------------------------------------- advertising


class MetaAds(_Meta):
    """Lead campaigns. Every audience gets a lifetime budget at Meta, and together these never exceed the
    approved total, so Meta itself enforces the maximum even if this server is switched off."""

    def __init__(self, creds: dict[str, Any]) -> None:
        super().__init__(creds)
        self.acct = "act_" + str(creds["ad_account_id"]).removeprefix("act_")

    def test(self) -> str:
        return f"Connected to {self._req('GET', self.acct, params={'fields': 'name,account_status'}).get('name', self.acct)}"

    def launch(self, spec: AdSpec) -> str:
        c, refs = spec.content, spec.refs
        if not self.c.get("page_id") or not self.c.get("lead_form_id"):
            raise Invalid("Meta campaigns need your Page and a lead form. Add the lead form ID in Integrations.")
        sets = spec.ad_sets or [{"key": "s0", "name": spec.name, "budget": spec.total_budget, "ads": [{"key": "s0a0", "name": spec.name, "creative": c, "image": None}],
                                 "audience": {"points": (spec.audience.get("geo") or {}).get("points", []), "age_min": spec.audience.get("age_min", 25), "age_max": 65}}]
        if any(not s["audience"].get("points") for s in sets):
            raise Invalid("Choose at least one target area for this campaign")
        if any(not a["image"] and not a["creative"].get("image_hash") for s in sets for a in s["ads"]):
            raise Invalid("Every advert needs a picture")
        if sum(round(s["budget"] * 100) for s in sets) > round(spec.total_budget * 100):
            raise Invalid("The audiences' budgets add up to more than the approved total")
        # The same request repeated after a crash returns the first result. Different content gets a different key.
        k = f"{spec.key}-{content_hash([spec.name, c, spec.audience, spec.total_budget])[:10]}"
        special = c.get("special_category") or "NONE"
        camp = refs["campaign"] = self._req("POST", f"{self.acct}/campaigns", key=f"{k}-campaign", json={
            "name": f"GrowthOS {spec.name}", "objective": "OUTCOME_LEADS", "status": "PAUSED", "is_adset_budget_sharing_enabled": False,
            "special_ad_categories": [] if special == "NONE" else [special], **({} if special == "NONE" else {"special_ad_category_country": ["IN"]})})["id"]
        hashes: dict[str, str] = {}
        for s in sets:
            a = s["audience"]
            refs[s["key"]] = self._req("POST", f"{self.acct}/adsets", key=f"{k}-{s['key']}", json={
                "name": s["name"], "campaign_id": camp, "status": "ACTIVE", "billing_event": "IMPRESSIONS", "optimization_goal": "LEAD_GENERATION",
                "bid_strategy": "LOWEST_COST_WITHOUT_CAP", "destination_type": "ON_AD", "lifetime_budget": round(s["budget"] * 100), "promoted_object": {"page_id": self.c["page_id"]},
                "start_time": f"{spec.start}T00:00:00+0530", "end_time": f"{spec.end}T23:59:59+0530",
                "targeting": {"geo_locations": {"custom_locations": [{"latitude": p["lat"], "longitude": p["lng"], "radius": p.get("radius_km", 5), "distance_unit": "kilometer"} for p in a["points"]]},
                              "age_min": max(18, int(a.get("age_min", 25))), "age_max": min(65, int(a.get("age_max", 65))),
                              # Off, so Meta keeps to the audience the owner approved.
                              "targeting_automation": {"advantage_audience": 0}}})["id"]
            for ad in s["ads"]:
                v = ad["creative"]
                image = v.get("image_hash") or hashes.get(v.get("media_id") or "")
                if not image:
                    image = hashes[v.get("media_id") or ""] = self._upload(ad["image"], f"{k}-img-{hashlib.sha256(ad['image']).hexdigest()[:12]}")
                creative = self._req("POST", f"{self.acct}/adcreatives", key=f"{k}-{ad['key']}-creative", json={
                    "name": ad["name"], "object_story_spec": {"page_id": self.c["page_id"], **({"instagram_user_id": self.c["instagram_id"]} if self.c.get("instagram_id") else {}), "link_data": {
                        "message": v["primary_text"], "name": v["headline"], "description": v.get("description", ""), "image_hash": image, "link": spec.final_url,
                        "call_to_action": {"type": v.get("cta", "LEARN_MORE"), "value": {"lead_gen_form_id": self.c["lead_form_id"]}}}}})["id"]
                refs[ad["key"]] = self._req("POST", f"{self.acct}/ads", key=f"{k}-{ad['key']}-ad", json={
                    "name": ad["name"], "adset_id": refs[s["key"]], "creative": {"creative_id": creative}, "status": "ACTIVE"})["id"]
        self.set_active(camp, True)
        return camp

    def _upload(self, data: bytes, key: str) -> str:
        images = self._req("POST", f"{self.acct}/adimages", key=key, json={"bytes": base64.b64encode(data).decode()}, timeout=60).get("images") or {}
        if not images:
            raise ProviderError("Meta did not accept the picture", provider="Meta")
        return next(iter(images.values()))["hash"]

    def is_live(self, ref: str) -> bool:
        return self._req("GET", ref, params={"fields": "effective_status"}).get("effective_status") == "ACTIVE"

    def review(self, ref: str) -> dict[str, str]:
        """What Meta's review says about each advert: its id and effective status."""
        rows = self._req("GET", f"{ref}/ads", params={"fields": "id,effective_status", "limit": 100}).get("data", [])
        return {r["id"]: r.get("effective_status", "") for r in rows}

    def set_active(self, ref: str, active: bool) -> None:
        """Works for a campaign, an audience or a single advert. Repeating it changes nothing further."""
        self._req("POST", ref, json={"status": "ACTIVE" if active else "PAUSED"}, idempotent=True)

    def set_daily_budget(self, ref: str, amount: float) -> None:
        raise Invalid("Meta campaigns here use a fixed total. Change the total for each audience instead.")

    def set_ad_set_budget(self, ref: str, total: float) -> None:
        """Set an audience's lifetime budget. It is an absolute amount, so repeating it is harmless."""
        self._req("POST", ref, json={"lifetime_budget": round(total * 100)}, idempotent=True)

    def metrics(self, ref: str, since: date, until: date) -> list[AdMetrics]:
        return self._insights(ref, since, until, "campaign")

    def ad_metrics(self, ref: str, since: date, until: date) -> list[AdMetrics]:
        return self._insights(ref, since, until, "ad")

    def _insights(self, ref: str, since: date, until: date, level: str) -> list[AdMetrics]:
        out: list[AdMetrics] = []
        params: dict[str, Any] = {"fields": ("ad_id," if level == "ad" else "") + "impressions,reach,clicks,spend,actions", "level": level, "time_increment": 1, "limit": 200,
                                  "time_range": f'{{"since":"{since}","until":"{until}"}}'}
        for _ in range(20):
            page = self._req("GET", f"{ref}/insights", params=params)
            for r in page.get("data", []):
                acts = {a.get("action_type"): a.get("value", 0) for a in r.get("actions") or []}
                out.append(AdMetrics(date.fromisoformat(r["date_start"]), int(r.get("impressions", 0)), int(r.get("clicks", 0)), float(r.get("spend", 0)),
                                     reach=int(r.get("reach", 0)), engagements=int(float(acts.get("post_engagement", 0))), ad=str(r.get("ad_id", ""))))
            after = ((page.get("paging") or {}).get("cursors") or {}).get("after")
            if not after or not (page.get("paging") or {}).get("next"):
                break
            params = {**params, "after": after}
        return out

    def lead(self, leadgen_id: str) -> dict[str, Any]:
        data = self._req("GET", leadgen_id, params={"fields": "created_time,id,ad_id,campaign_id,form_id,field_data"})
        fields = {f["name"]: (f.get("values") or [""])[0] for f in data.get("field_data", [])}
        return {"fields": fields, "campaign_id": data.get("campaign_id"), "ad_id": data.get("ad_id"), "id": data["id"]}


# ---------------------------------------------------------------- publishing


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


class MetaSocial(_Meta):
    """Organic posts on a Facebook Page and its linked Instagram account."""

    def __init__(self, creds: dict[str, Any]) -> None:
        super().__init__(creds)
        self.page = str(creds["page_id"])
        self.ig = str(creds.get("instagram_id") or "")
        self._token = creds.get("page_access_token") or ""

    def _page_req(self, method: str, path: str, **kw: Any) -> Any:
        if not self._token:  # a pasted system user token: ask for the Page's own token
            self._token = self._req("GET", self.page, params={"fields": "access_token"}).get("access_token") or ""
            if not self._token:
                raise ProviderError("Meta did not give access to your Page. Connect again and allow the Page.", provider="Meta", reconnect=True)
        return call(self._token, method, path, proof=self.proof, **kw)

    def test(self) -> str:
        return f"Connected to {self._page_req('GET', self.page, params={'fields': 'name'}).get('name', self.page)}"

    def create(self, spec: PostSpec) -> str:
        """Prepare a post without showing it to anyone. An abandoned one disappears by itself."""
        if spec.platform == "instagram":
            if not self.ig:
                raise Invalid("No Instagram business account is linked to your Facebook Page")
            media = {"image_url": spec.media_url, "alt_text": spec.alt_text[:1000]} if spec.format == "image" else {"media_type": "REELS", "video_url": spec.media_url, "share_to_feed": True}
            label = {"is_ai_generated": True} if spec.ai else {}
            return self._page_req("POST", f"{self.ig}/media", json={**media, **label, "caption": spec.text}, idempotent=True, timeout=60)["id"]
        if spec.format == "image":
            return ""  # a Page photo is one call, made by publish()
        video = self._page_req("POST", f"{self.page}/video_reels", json={"upload_phase": "start"}, idempotent=True)["video_id"]
        request_json("Meta", "POST", f"https://rupload.facebook.com/video-upload/{get_settings().meta_graph_version}/{video}", headers={"Authorization": f"OAuth {self._token}", "file_url": spec.media_url}, timeout=120)
        return str(video)

    def state(self, spec: PostSpec, container: str) -> str:
        if not container:
            return "ready"
        if spec.platform == "instagram":
            r = self._page_req("GET", container, params={"fields": "status_code,status"})
            code = r.get("status_code", "")
            if code in ("ERROR", "EXPIRED"):
                raise ProviderError(f"Instagram could not use this {spec.format}: {r.get('status') or code.lower()}"[:300], provider="Meta")
            return {"FINISHED": "ready", "PUBLISHED": "published"}.get(code, "working")
        s = self._page_req("GET", container, params={"fields": "status"}).get("status") or {}
        phase = s.get("publishing_phase") or {}
        if s.get("video_status") == "error":
            raise ProviderError("Facebook could not process this video", provider="Meta")
        if phase.get("publish_status") == "published" or phase.get("status") == "complete":
            return "published"
        if phase.get("status") not in (None, "", "not_started"):
            return "working"
        return "ready" if (s.get("uploading_phase") or {}).get("status") == "complete" else "working"

    def publish(self, spec: PostSpec, container: str) -> Published:
        """The one call that makes a post public. It is never repeated unless Meta refused it outright."""
        if spec.platform == "instagram":
            ref = self._page_req("POST", f"{self.ig}/media_publish", json={"creation_id": container}, idempotent=False, timeout=60)["id"]
            return Published(ref, self._link(ref, "permalink"))
        if spec.format == "image":
            r = self._page_req("POST", f"{self.page}/photos", json={"url": spec.media_url, "caption": spec.text, "published": True, "alt_text_custom": spec.alt_text[:1000]}, idempotent=False, timeout=60)
            ref = r.get("post_id") or r["id"]
            return Published(ref, self._link(ref, "permalink_url"), self._label(ref, spec))
        label = {"is_ai_generated": True} if spec.ai else {}
        self._page_req("POST", f"{self.page}/video_reels", json={"upload_phase": "finish", "video_id": container, "video_state": "PUBLISHED", "description": spec.text, **label}, idempotent=False, timeout=60)
        return Published(container, self._link(container, "permalink_url"))

    def _label(self, ref: str, spec: PostSpec) -> str:
        """Facebook takes its AI label for a photo only as a change to the finished post. Returns what is left to do."""
        if not spec.ai:
            return ""
        try:
            self._page_req("POST", ref, json={"is_ai_generated": True}, idempotent=True)
        except ProviderError:
            return "Facebook did not accept its AI label for this post. The words \u201cMade with AI\u201d are on the picture. Open the post on Facebook and turn on the AI label there too."
        return ""

    def _link(self, ref: str, field: str) -> str:
        try:
            link = str(self._page_req("GET", ref, params={"fields": field}, attempts=1).get(field) or "")
        except ProviderError:
            return ""  # the post is up; only its address is missing
        return f"https://www.facebook.com{link}" if link.startswith("/") else link

    def find(self, spec: PostSpec, container: str) -> Published | None:
        """Look for a post whose confirmation was lost."""
        if spec.platform == "instagram":
            if self.state(spec, container) != "published":
                return None
            for m in self._page_req("GET", f"{self.ig}/media", params={"fields": "id,caption,permalink,timestamp", "limit": 15}).get("data", []):
                if _same(m.get("caption") or "", spec.text):
                    return Published(m["id"], m.get("permalink", ""))
            return None
        if spec.format == "reel":
            return Published(container, self._link(container, "permalink_url")) if self.state(spec, container) == "published" else None
        recent = datetime.now(UTC) - timedelta(hours=3)
        for m in self._page_req("GET", f"{self.page}/photos", params={"type": "uploaded", "fields": "id,name,link,created_time,page_story_id", "limit": 15}).get("data", []):
            if _same(m.get("name") or "", spec.text) and datetime.fromisoformat(m["created_time"]) > recent:
                ref = m.get("page_story_id") or m["id"]
                return Published(ref, m.get("link", ""), self._label(ref, spec))
        return None

    def insights(self, platform: str, format_: str, ref: str) -> dict[str, int]:
        if platform == "instagram":
            got = self._numbers(ref, "reach,views,likes,comments,saved,shares,total_interactions")
            return {"reach": got.get("reach", 0), "views": got.get("views", 0), "engagements": got.get("total_interactions", 0), "likes": got.get("likes", 0), "comments": got.get("comments", 0),
                    "shares": got.get("shares", 0), "saves": got.get("saved", 0)}
        if format_ == "reel":
            return {}  # Meta reports Facebook reels through a different interface that is not read here
        got = self._numbers(ref, "post_total_media_view_unique,post_media_view,post_clicks,post_reactions_like_total")
        likes, clicks = got.get("post_reactions_like_total", 0), got.get("post_clicks", 0)
        return {"reach": got.get("post_total_media_view_unique", 0), "views": got.get("post_media_view", 0), "engagements": likes + clicks, "likes": likes, "clicks": clicks}

    def _numbers(self, ref: str, metrics: str) -> dict[str, int]:
        rows = self._page_req("GET", f"{ref}/insights", params={"metric": metrics}).get("data", [])
        return {r["name"]: int((r.get("values") or [{}])[-1].get("value") or 0) for r in rows}


# ---------------------------------------------------------------- Facebook Login


def login_url(redirect_uri: str, state: str) -> str:
    s = get_settings()
    return f"https://www.facebook.com/{s.meta_graph_version}/dialog/oauth?" + urlencode(
        {"client_id": s.meta_app_id, "redirect_uri": redirect_uri, "state": state, "scope": ",".join(SCOPES), "response_type": "code", "auth_type": "rerequest"})


def exchange_code(code: str, redirect_uri: str) -> tuple[str, datetime | None]:
    """Swap the sign-in code for a token that lasts about 60 days. Returns it with its expiry."""
    s = get_settings()
    # Sent as a form body, so the app secret stays out of addresses and logs.
    short = request_json("Meta", "POST", f"{graph()}/oauth/access_token", idempotent=False, data={"client_id": s.meta_app_id, "client_secret": s.meta_app_secret, "redirect_uri": redirect_uri, "code": code})
    long = request_json("Meta", "POST", f"{graph()}/oauth/access_token", idempotent=False, data={"grant_type": "fb_exchange_token", "client_id": s.meta_app_id, "client_secret": s.meta_app_secret, "fb_exchange_token": short["access_token"]})
    seconds = int(long.get("expires_in") or 0)
    return long["access_token"], datetime.now(UTC) + timedelta(seconds=seconds) if seconds else None


def granted(token: str) -> dict[str, bool]:
    return {p["permission"]: p.get("status") == "granted" for p in call(token, "GET", "me/permissions", proof=True).get("data", [])}


def pages(token: str) -> list[dict[str, Any]]:
    rows = call(token, "GET", "me/accounts", proof=True, params={"fields": "id,name,access_token,tasks,instagram_business_account{id,username}", "limit": 100}).get("data", [])
    return [{"id": r["id"], "name": r.get("name", ""), "access_token": r.get("access_token", ""), "tasks": r.get("tasks", []),
             "instagram_id": (r.get("instagram_business_account") or {}).get("id", ""), "instagram_name": (r.get("instagram_business_account") or {}).get("username", "")} for r in rows]


def ad_accounts(token: str) -> list[dict[str, Any]]:
    """Best effort: if Meta refuses the listing, the owner types the account number instead."""
    try:
        rows = call(token, "GET", "me/adaccounts", proof=True, params={"fields": "account_id,name,currency,account_status", "limit": 100}).get("data", [])
    except ProviderError:
        return []
    return [{"id": r["account_id"], "name": r.get("name", ""), "currency": r.get("currency", "")} for r in rows]


def subscribe_to_leads(page_id: str, page_token: str) -> None:
    call(page_token, "POST", f"{page_id}/subscribed_apps", proof=True, idempotent=True, params={"subscribed_fields": "leadgen"})


def identity(token: str) -> str:
    return str(call(token, "GET", "me", proof=True, params={"fields": "id"})["id"])


def revoke(token: str) -> None:
    call(token, "DELETE", f"{identity(token)}/permissions", proof=True, idempotent=True)
