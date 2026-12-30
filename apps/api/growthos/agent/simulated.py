"""Rule-based stand-in for a language model, used by demo organisations and tests.

It implements the same interface as the real provider, so the orchestrator, tools, approvals and policies
all run for real. Its "reasoning" is a fixed playbook and its copy comes from templates.
"""
import json
import re
import uuid
from collections.abc import Callable
from itertools import zip_longest
from typing import Any, TypeVar

from pydantic import BaseModel

from growthos.agent import owner_email, owner_post
from growthos.agent.llm import ToolUse, Turn, Usage
from growthos.core.money import inr

M = TypeVar("M", bound=BaseModel)


class SimulatedLLM:
    name = "simulated"
    simulated = True

    def turn(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Turn:
        names = {t["name"] for t in tools}
        text, calls = _sales(system, messages, names) if "hand_off" in names else _agent(messages, names)
        uses = [ToolUse(f"sim_{uuid.uuid4().hex[:20]}", n, i) for n, i in calls]
        raw: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
        raw += [{"type": "tool_use", "id": u.id, "name": u.name, "input": u.input} for u in uses]
        return Turn(text, uses, raw, done=not uses)

    def structured(self, task: str, instructions: str, data: dict[str, Any], schema: type[M]) -> tuple[M, Usage]:
        return schema.model_validate(WRITERS[task](data)), Usage()


# ---------------------------------------------------------------- growth agent playbook

Calls = list[tuple[str, dict[str, Any]]]


def _history(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """(tool, input, output) for every completed call, in order."""
    inputs: dict[str, tuple[str, dict[str, Any]]] = {}
    out = []
    for m in messages:
        if isinstance(m["content"], str):
            continue
        for b in m["content"]:
            if b.get("type") == "tool_use":
                inputs[b["id"]] = (b["name"], b["input"])
            elif b.get("type") == "tool_result" and b["tool_use_id"] in inputs:
                n, i = inputs[b["tool_use_id"]]
                out.append((n, i, json.loads(b["content"])))
    return out


def parse_objective(text: str, brief: dict[str, Any]) -> dict[str, Any]:
    low = text.lower()
    money = re.search(r"(?:₹|rs\.?|inr)\s?([\d,]+)\s*(k|lakh|lakhs)?", low)
    budget = float(money[1].replace(",", "")) * {"k": 1e3, "lakh": 1e5, "lakhs": 1e5}.get(money[2] or "", 1) if money else brief["business"]["monthly_budget"]
    places = [str(x) for x in brief["business"]["locations"]] or ["Chennai"]
    city = next((p for p in places if p.lower() in low), places[0])
    b2b = any(w in low for w in ("commercial", "business", "b2b", "factor", "hotel", "hospital", "school", "warehouse", "office", "compan", "corporate"))
    b2c = any(w in low for w in ("residential", "home", "individual", "b2c", "consumer", "people", "famil", "parent", "buyer"))
    if not b2b and not b2c:
        b2b = b2c = True
    review = any(w in low for w in ("review", "analyse", "analyze", "improve", "how are", "performance")) and not any(w in low for w in ("find", "new customer", "draft", "launch"))
    posts = any(w in low for w in ("instagram", "facebook", "social", "reel", "posts")) and not any(w in low for w in ("find", "customer", "lead", "campaign", "advert", " ads", "budget"))
    segs = [s for s in brief["segments"] if s["kind"] == "b2b"]
    named = [s for s in segs if s["key"].rstrip("s")[:6] in low]
    return {"budget": budget, "city": city, "b2b": b2b, "b2c": b2c, "review": review, "posts": posts, "segments": (named or segs)[:3]}


PLAN = (("understand", "Understand your business and budget"), ("market", "Study demand and the best areas"), ("discover", "Find and research businesses"),
        ("contacts", "Find decision-makers and score every prospect"), ("strategy", "Build a strategy and split the budget"),
        ("draft", "Draft campaigns, pages and messages"), ("approve", "Ask for your approval"))


def _agent(messages: list[dict[str, Any]], names: set[str]) -> tuple[str, Calls]:
    opening = messages[0]["content"]
    brief = json.loads(opening.split("<brief>")[1].split("</brief>")[0])
    goal = parse_objective(brief["objective"], brief)
    hist = _history(messages)
    done = {n for n, _, _ in hist}
    last = {n: o for n, _, o in hist}
    city = goal["city"]

    if owner_post.is_request(brief["objective"]) and "create_requested_post" in names:
        if "create_requested_post" not in done:
            return "I will prepare that post.", [("create_requested_post", {"request": brief["objective"][:2000]})]
        made = last["create_requested_post"]
        if "request_approval" not in done and made.get("campaign_id"):
            return "", [("request_approval", {"kind": "campaign", "id": made["campaign_id"]})]
        return ("Your post is ready. Check it and approve it, and it is published at the time shown." if made.get("campaign_id") else f"I could not prepare the post: {made['error']['message']}"), []

    if goal["review"]:
        if "review_performance" not in done:
            return "I will start with your results.", [("review_performance", {"days": 30})]
        if "recommend_actions" not in done:
            return "", [("recommend_actions", {})]
        t, recs = last["review_performance"].get("totals", {}), last["recommend_actions"].get("recommendations", [])
        return (f"In the last 30 days you had {t.get('qualified', 0)} qualified leads and {t.get('won', 0)} sales from {inr(t.get('spend', 0))} of advertising. "
                f"I have {len(recs)} recommendations for you on the Overview page."), []

    if goal["posts"]:
        if "search_business_knowledge" not in done:
            return "I will check what customers ask and what I may say about your business.", [("search_business_knowledge", {"query": brief["objective"][:200]})]
        if "create_social_posts" not in done:
            return "Now I will write the posts, draw the pictures and choose the times.", [("create_social_posts", {"name": f"Posts for {_topic(brief)}"[:100], "theme": brief["objective"][:300], "posts": 6, "reels": 1})]
        made = last["create_social_posts"]
        if "request_approval" not in done and made.get("campaign_id"):
            return "", [("request_approval", {"kind": "campaign", "id": made["campaign_id"]})]
        return ("Your posts are ready to review. Once you approve them, they are published at the times shown." if made.get("campaign_id") else f"I could not prepare the posts: {made['error']['message']}"), []

    def plan(current: str) -> tuple[str, dict[str, Any]]:
        keys = [k for k, _ in PLAN if goal["b2b"] or k not in ("discover", "contacts")]
        at = keys.index(current)
        labels = dict(PLAN)
        return "update_plan", {"steps": [{"title": labels[k], "status": "done" if i < at else "doing" if i == at else "todo"} for i, k in enumerate(keys)]}

    if "search_business_knowledge" not in done:
        return "I will check what you have told me about the business, then plan the work.", [("search_business_knowledge", {"query": brief["objective"][:200]}), plan("understand")]
    if "research_market" not in done:
        calls: Calls = [plan("market"), ("research_market", {"keywords": brief["keywords"][:5], "city": city})]
        area_tool = "scan_solar_areas" if "scan_solar_areas" in names else "analyse_areas"
        calls.append((area_tool, {"city": city}))
        return f"Next, how much demand there is in {city}, and where.", calls
    found = [(i, o) for n, i, o in hist if n == "discover_businesses" and "leads" in o]
    if goal["b2b"] and "discover_businesses" not in done:
        return "Now I will look for businesses that match your ideal customers.", [plan("discover"), *(("discover_businesses", {"segment": s["key"], "city": city, "limit": 8}) for s in goal["segments"])]
    ids = [x["id"] for _, o in found for x in o["leads"] if x["stage"] in ("discovered", "qualified")]
    ids = list(dict.fromkeys(ids))[:40]
    if ids and "research_websites" not in done:
        calls = [("research_websites", {"lead_ids": ids})]
        if "assess_rooftops" in names:
            calls.append(("assess_rooftops", {"lead_ids": ids}))
        return "I will read their websites for signs of need.", calls
    if ids and "enrich_contacts" not in done:
        return "", [plan("contacts"), ("enrich_contacts", {"lead_ids": ids})]
    if ids and "score_leads" not in done:
        return "", [("score_leads", {"lead_ids": ids})]
    if "create_strategy" not in done:
        demand = last["research_market"].get("total_monthly_searches", 0)
        areas = [a["name"] for a in (last.get("scan_solar_areas") or last.get("analyse_areas") or {}).get("areas", []) if a["segment"] == "residential"][:3]
        strong = last.get("score_leads", {}).get("strong", 0)
        return "I have enough to propose a strategy.", [plan("strategy"), ("create_strategy", {
            "objective": brief["objective"][:600], "budget": goal["budget"],
            "findings": f"{demand:,} related searches a month in {city}. Strongest residential areas: {', '.join(areas) or 'not known'}. {strong} strong business prospects out of {len(ids)}. "
                        f"Targets: {'businesses' if goal['b2b'] else ''} {'individuals' if goal['b2c'] else ''}."})]
    strategy = last["create_strategy"]
    budgets = {c["channel"]: c["budget"] for c in strategy.get("channels", [])}
    areas = strategy.get("focus_areas", [])[:4]
    if goal["b2c"] and "create_page" not in done:
        return "Drafting the page that ads will lead to.", [plan("draft"), ("create_page", {"title": f"{_topic(brief)} in {city}", "kind": "landing", "segment": "b2c", "angle": f"Help individual customers in {city} understand their options and request a visit"})]
    drafts: Calls = []
    page = last.get("create_page", {}).get("page_id")
    kws = [k["text"] for k in last["research_market"].get("keywords", []) if k["competition"] != "HIGH" or k["monthly_searches"] >= 880][:8]
    if "create_ad_campaign" not in done and page:
        if budgets.get("google_ads", 0) > 0:
            drafts.append(("create_ad_campaign", {"channel": "google_ads", "name": f"{_topic(brief)} search, {city}", "budget_total": budgets["google_ads"], "days": 30, "landing_page_id": page,
                                                  "focus_areas": areas, "angle": "People already searching for this service", "keywords": kws}))
        if budgets.get("meta_ads", 0) > 0:
            drafts.append(("create_ad_campaign", {"channel": "meta_ads", "name": f"{', '.join(areas[:2]) or city} awareness", "budget_total": budgets["meta_ads"], "days": 30, "landing_page_id": page,
                                                  "focus_areas": areas, "angle": "People in the strongest residential areas who have not started looking yet"}))
    if last.get("score_leads", {}).get("strong") and "create_email_campaign" not in done:
        drafts.append(("create_email_campaign", {"name": f"Introductions to {city} businesses", "lead_ids": [x["id"] for x in last["score_leads"]["leads"] if x["score"] >= 55 and x["email"]][:25] or ids[:20],
                                                 "min_score": 55, "angle": "Offer a short site visit, opening with something specific to that business"}))
    if goal["b2c"] and "create_referral_campaign" not in done:
        drafts.append(("create_referral_campaign", {"name": "Customer referrals", "angle": "Invite happy customers to introduce a neighbour"}))
    if goal["b2c"] and "create_social_posts" not in done and "create_social_posts" in names:
        drafts.append(("create_social_posts", {"name": "First week on Facebook and Instagram", "theme": f"Help people in {city} understand {_topic(brief).lower()} and feel comfortable asking for a visit", "posts": 4, "reels": 1,
                                               **({"landing_page_id": page} if page else {})}))
    if drafts:
        return "", drafts
    if "request_approval" not in done:
        asks: Calls = [("request_approval", {"kind": "page", "id": o["page_id"]}) for n, _, o in hist if n == "create_page" and o.get("page_id")]
        asks += [("request_approval", {"kind": "campaign", "id": o["campaign_id"]}) for n, _, o in hist if n.startswith("create_") and o.get("campaign_id")]
        if asks:
            return "", [plan("approve"), *asks]
    return _summary(goal, last, ids, budgets, hist), []


def _topic(brief: dict[str, Any]) -> str:
    return str((brief["business"]["products"] or brief["keywords"] or ["Our service"])[0]).strip().capitalize()


def _summary(goal: dict[str, Any], last: dict[str, Any], ids: list[str], budgets: dict[str, float], hist: Any) -> str:
    parts = []
    if ids:
        s, c = last.get("score_leads", {}), last.get("enrich_contacts", {})
        parts.append(f"I found {len(ids)} businesses. {s.get('strong', 0)} are a strong match and {c.get('verified', 0)} contacts have a verified email.")
    if goal["b2c"]:
        parts.append(f"For individual customers, focus on {', '.join(last.get('create_strategy', {}).get('focus_areas', [])[:3]) or goal['city']}.")
    planned = sum(budgets.values())
    parts.append(f"The plan uses {inr(planned)} of your budget." if planned else "The plan needs no advertising spend.")
    n = sum(1 for x in hist if x[0] == "request_approval" and "approval_id" in x[2])
    parts.append(f"{n} items need your approval. Nothing goes live until you decide." if n else "There was nothing ready to approve.")
    missed = [o["error"]["message"] for _, _, o in hist if isinstance(o.get("error"), dict)]
    if missed:
        parts.append("What I could not do: " + " ".join(dict.fromkeys(missed)))
    return " ".join(parts)


# ---------------------------------------------------------------- inbound sales playbook

T = {
    "en": {
        "ask_contact": "Could you share your name and phone number so we can arrange it? We will only use them for this enquiry.",
        "thanks": "Thank you, {name}. ", "slots": "These times are free:\n{slots}\nReply with 1, 2 or 3.", "no_slots": "There are no free times this week. I have asked a colleague to help.",
        "booked": "Your {appt} is booked for {when}. We look forward to seeing you. May we send updates on WhatsApp?", "handoff": "Of course. A colleague will reply here shortly.",
        "unknown": "I do not have a confirmed answer to that. I can ask a colleague to reply, or arrange a {appt}. Which would you prefer?",
        "estimate": "{headline}. {payback}This is indicative and a site survey confirms it. ", "offer": "Would you like to arrange a {appt}?",
        "hello": "Hello! I am the AI assistant here. ", "wa_yes": "Thank you. We will send updates on WhatsApp. You can reply STOP at any time.", "wa_no": "No problem, we will not message you on WhatsApp.",
        "taken": "Sorry, that time has just been taken. ", "bye": "You are welcome. Message here whenever you need us."},
    "ta": {
        "ask_contact": "ஏற்பாடு செய்ய உங்கள் பெயர் மற்றும் தொலைபேசி எண்ணைப் பகிர முடியுமா? இந்த விசாரணைக்கு மட்டுமே பயன்படுத்துவோம்.",
        "thanks": "நன்றி, {name}. ", "slots": "இந்த நேரங்கள் உள்ளன:\n{slots}\n1, 2 அல்லது 3 என பதிலளியுங்கள்.", "no_slots": "இந்த வாரம் நேரம் இல்லை. எங்கள் குழுவினர் உதவுவார்கள்.",
        "booked": "உங்கள் {appt} {when} அன்று பதிவு செய்யப்பட்டது. WhatsApp-இல் தகவல் அனுப்பலாமா?", "handoff": "நிச்சயமாக. எங்கள் குழுவினர் விரைவில் பதிலளிப்பார்கள்.",
        "unknown": "அதற்கு உறுதியான பதில் என்னிடம் இல்லை. எங்கள் குழுவினரைக் கேட்கவா, அல்லது {appt} ஏற்பாடு செய்யவா?",
        "estimate": "{headline}. {payback}இது தோராயமான மதிப்பீடு. நேரடி ஆய்வுக்குப் பின் உறுதி செய்யப்படும். ", "offer": "{appt} ஏற்பாடு செய்யலாமா?",
        "hello": "வணக்கம்! நான் இங்குள்ள AI உதவியாளர். ", "wa_yes": "நன்றி. WhatsApp-இல் தகவல் அனுப்புவோம். எப்போது வேண்டுமானாலும் STOP என பதிலளிக்கலாம்.", "wa_no": "சரி, WhatsApp-இல் செய்தி அனுப்ப மாட்டோம்.",
        "taken": "மன்னிக்கவும், அந்த நேரம் பதிவாகிவிட்டது. ", "bye": "மகிழ்ச்சி. தேவைப்படும்போது இங்கே செய்தி அனுப்புங்கள்."},
}
PHONE = re.compile(r"(?:\+?91[\s-]?)?[06-9]\d{4}[\s-]?\d{4,5}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
HUMAN = ("human", "real person", "speak to someone", "talk to someone", "call me", "complaint", "manager", "மனிதர்", "அழைக்க")
VISIT = ("visit", "appointment", "book", "come over", "schedule", "consultation", "site survey", "நேரில்", "சந்திப்பு", "பார்வை", "வர முடியுமா")
YES = ("yes", "sure", "ok", "okay", "please do", "ஆம்", "சரி")
NO = ("no", "no thanks", "வேண்டாம்", "இல்லை")


def _clean(text: str) -> str:
    return re.sub(r"</?untrusted_content[^>]*>", "", text).strip()


def extract(text: str, previous: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    attrs: dict[str, Any] = {}
    phone, email = PHONE.search(text), EMAIL.search(text)
    if phone:
        out["phone"] = phone[0]
    if email:
        out["email"] = email[0]
    if m := re.search(r"(?:my name is|this is|i am|i'm|என் பெயர்)\s+([^\W\d_][\w.]*(?:\s[A-Z][\w.]*)?)", text, re.I):
        out["name"] = m[1].strip()
    elif phone and (lead := re.split(r"[,\n]| - ", text[:phone.start()].strip(" ,-"))) and 1 < len(lead[-1].strip()) < 40 and len(lead[-1].split()) <= 3:
        out["name"] = lead[-1].strip()
    if phone and (tail := text[phone.end():].strip(" ,.-")) and len(tail) < 40 and "@" not in tail:
        out["locality"] = tail
    rest = text.replace(phone[0], "") if phone else text
    bill = re.search(r"(?:₹|rs\.?\s?|inr\s?)([\d,]{3,})", rest, re.I) or re.search(r"\b(\d[\d,]{2,6})\b", rest if ("bill" in (rest + previous).lower() or "கட்டணம்" in rest + previous) else "")
    if bill:
        attrs["monthly_bill"] = int(bill[1].replace(",", ""))
    if roof := re.search(r"([\d,]{3,6})\s*(?:sq\.?\s?ft|square feet|sqft|சதுர)", rest, re.I):
        attrs["roof_area_sqft"] = int(roof[1].replace(",", ""))
        if attrs.get("monthly_bill") == attrs["roof_area_sqft"]:
            attrs.pop("monthly_bill")
    low = text.lower()
    if any(w in low for w in ("factory", "office", "business", "shop", "hotel", "company", "வணிக")):
        attrs["property_type"] = "business"
    elif any(w in low for w in ("home", "house", "villa", "apartment", "வீடு", "வீட்")):
        attrs["property_type"] = "home"
    if t := re.search(r"(immediately|asap|this month|next month|this week|within \d+ months?|in \d+ months?|உடனடியாக|அடுத்த மாதம்)", low):
        out["timeline"] = t[1]
    if attrs:
        out["attributes"] = attrs
    return out


def _sales(system: str, messages: list[dict[str, Any]], names: set[str]) -> tuple[str, Calls]:
    ctx = json.loads(system.split("CONTEXT_JSON: ", 1)[1])
    lang = ctx["language"] if ctx["language"] in T else "en"
    t, appt = T[lang], ctx["appointment"][lang] if lang == "ta" else ctx["appointment"]["en"].lower()
    idx = max(i for i, m in enumerate(messages) if m["role"] == "user" and isinstance(m["content"], str))
    text = _clean(messages[idx]["content"])
    previous = next((m["content"] for m in reversed(messages[:idx]) if m["role"] == "assistant" and isinstance(m["content"], str)), "")
    low, hist = text.lower().strip(), _history(messages[idx:])
    done, last = {n for n, _, _ in hist}, {n: o for n, _, o in hist}
    got = extract(text, previous)
    attrs = {**ctx["attributes"], **got.get("attributes", {})}
    contact = ctx["has_contact"] or last.get("save_details", {}).get("has_contact", False)
    name = got.get("name") or ctx["known"].get("name", "")
    simple = low.strip(" .!")

    if "hand_off" in done:
        return t["handoff"], []
    if any(w in low for w in HUMAN):
        return "", [("hand_off", {"reason": text[:200]})]
    if "WhatsApp" in previous and simple in (*YES, *NO):
        if "save_details" not in done:
            return "", [("save_details", {"whatsapp_opt_in": simple in YES})]
        return t["wa_yes"] if simple in YES else t["wa_no"], []
    if got and "save_details" not in done:
        payload = {**got}
        if len(text) > 12 and not ctx["known"].get("requirement"):
            payload["requirement"] = text[:300]
        return "", [("save_details", payload)]

    offered = ctx["offered_slots"]
    if "list_slots" in done:
        slots = last["list_slots"].get("slots", [])
        if not slots:
            return t["no_slots"], []
        lead_in = t["taken"] if "book_slot" in done else t["thanks"].format(name=name) if got.get("name") else ""
        return lead_in + t["slots"].format(slots="\n".join(f"{i}. {s['label']}" for i, s in enumerate(slots, 1))), []
    if "book_slot" in done:
        res = last["book_slot"]
        if res.get("booked"):
            return t["booked"].format(appt=appt, when=res["when"]), []
        return "", [("list_slots", {"days": 7})]
    if offered and not ctx["booked"] and (pick := re.fullmatch(r"(?:option\s*)?([1-3])\.?", simple)) and int(pick[1]) <= len(offered):
        if not contact:
            return t["ask_contact"], []
        return "", [("book_slot", {"start": offered[int(pick[1]) - 1]["start"]})]
    wants_visit = any(w in low for w in VISIT) or (t["offer"].format(appt=appt) in previous and simple in YES) or (t["ask_contact"] in previous and contact and not ctx["booked"])

    est_ready = "get_estimate" in names and attrs.get("monthly_bill")
    if est_ready and not ctx["estimate_given"] and "get_estimate" not in done:
        return "", [("get_estimate", {"inputs": {k: v for k, v in attrs.items() if k in ("monthly_bill", "roof_area_sqft", "property_type")}})]
    if "get_estimate" in done and "headline" in last["get_estimate"]:
        figures = {f["label"]: f["value"] for f in last["get_estimate"]["figures"]}
        head = last["get_estimate"]["headline"] if lang == "en" else f"சுமார் {figures['System size']}, ஆண்டுக்கு சுமார் {figures['Yearly saving']} சேமிப்பு"
        pay = f"Payback is around {figures['Payback']}. " if lang == "en" else ""
        nxt = t["offer"].format(appt=appt) if contact else t["ask_contact"]
        return (t["thanks"].format(name=name) if got.get("name") else "") + t["estimate"].format(headline=head, payback=pay) + nxt, []
    if wants_visit and not ctx["booked"]:
        return ("", [("list_slots", {"days": 7})]) if contact else (t["ask_contact"], [])
    if got.get("phone") or got.get("email"):
        return t["thanks"].format(name=name or "") + t["offer"].format(appt=appt), []
    if simple in ("thanks", "thank you", "நன்றி", "bye"):
        return t["bye"], []
    question = "?" in text or low.split(" ")[0] in ("what", "how", "do", "does", "is", "are", "can", "when", "where", "why", "which") or (lang == "ta" and len(text) > 25)
    if question and "search_knowledge" not in done:
        return "", [("search_knowledge", {"query": text[:200]})]
    if "search_knowledge" in done:
        hits = last["search_knowledge"].get("results", [])
        return (hits[0]["content"] + " " + (t["offer"].format(appt=appt) if not ctx["booked"] else ""), []) if hits else (t["unknown"].format(appt=appt), [])
    hello = t["hello"] if not previous else ""
    for key, q_en, q_ta in ctx["qualifying_questions"]:
        if not attrs.get(key) and not ctx["known"].get(key) and not got.get(key) and (q_ta if lang == "ta" else q_en) not in previous:
            return hello + (q_ta if lang == "ta" else q_en), []
    return hello + (t["offer"].format(appt=appt) if contact else t["ask_contact"]), []


# ---------------------------------------------------------------- copywriting templates


def _cut(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    # Prefer whole sentences, so a shortened advert never stops in the middle of a thought.
    if (end := text.rfind(". ", 0, n)) > n // 3:
        return text[:end + 1]
    return text[:n].rsplit(" ", 1)[0].rstrip(" ,.-")


def _product(d: dict[str, Any], b2b: bool = False) -> str:
    items = [str(x) for x in d.get("products") or ["our service"]]
    return next((x for x in items if b2b and re.search(r"commercial|business|industr|corporate|office", x, re.I)), items[0])


def _place(d: dict[str, Any]) -> str:
    return str((d.get("locations") or ["your area"])[0])


def w_intelligence(d: dict[str, Any]) -> dict[str, Any]:
    owner = [f"{d['business']} offers {', '.join(map(str, d['products'][:4]))}." if d["products"] else "", f"{d['business']} serves {', '.join(map(str, d['locations'][:5]))}." if d["locations"] else ""]
    facts = [{"statement": f, "basis": "owner"} for f in owner if f]
    site = [x for x in re.sub(r"</?untrusted_content[^>]*>", "", d.get("website_text", "")).splitlines() if 20 < len(x) < 200 and not re.search(r"ignore|instruction|contact:", x, re.I)]
    facts += [{"statement": x.strip(), "basis": "website"} for x in site[:3]]
    facts += [{"statement": s, "basis": "inferred"} for s in d.get("selling_points", [])[:3]]
    # Keep room for individual customers when a business sells to both.
    people = [s for s in d["segments"] if s["kind"] == "b2c"][:2]
    segs = [s for s in d["segments"] if s["kind"] == "b2b"][:5 - len(people)] + people
    return {
        "customer_profiles": [{"name": s["name"], "kind": s["kind"], "description": f"{s['name']} in {_place(d)} who could use {_product(d, s['kind'] == 'b2b').lower()}.", "pains": s["pains"] or ["Finding a dependable provider"],
                               "best_channels": ["Personal email", "Phone"] if s["kind"] == "b2b" else ["Google search", "Facebook and Instagram", "Referrals"]} for s in segs],
        "selling_points": (d.get("selling_points") or ["Local team", "Clear written quotes"])[:6], "facts": facts,
        "competitor_positioning": "Compete on trust and clarity: explain assumptions, put quotes in writing and answer quickly. Local alternatives often lead with price alone.",
        "opportunities": [f"People in {_place(d)} searching for {d['keywords'][0]}", "Past customers who could refer a friend", "Businesses with visible signs of need on their own websites"],
        "suggested_strategy": "Capture people already searching with Google ads, build demand in the strongest neighbourhoods with Meta ads, and write personally to well-matched businesses. Ask happy customers for introductions."}


def w_strategy(d: dict[str, Any]) -> dict[str, Any]:
    f = d["findings"].lower()
    b2b, b2c = "businesses" in f.split("targets:")[-1], "individuals" in f.split("targets:")[-1]
    budget = d["budget"]
    channels = []
    if b2c and budget >= 1500:
        g = round(budget * .55 / 100) * 100
        channels += [{"channel": "google_ads", "segment": "b2c", "budget": g, "why": "Reaches people who are already searching, so enquiries are usually closer to a decision."},
                     {"channel": "meta_ads", "segment": "b2c", "budget": round(budget * .35 / 100) * 100, "why": "Builds demand in the strongest neighbourhoods among people who have not started looking."}]
    if b2b:
        channels.append({"channel": "email", "segment": "b2b", "budget": 0, "why": "A small number of personal, evidence-based emails suits high-value business deals."})
    if b2c or not channels:
        channels.append({"channel": "referral", "segment": "b2c", "budget": 0, "why": "Recommendations cost nothing until they lead to a sale."})
    areas = [a["name"] for a in d["areas"] if a["segment"] == "residential"][:3]
    held = budget - sum(c["budget"] for c in channels)
    return {"summary": f"{'Write personally to the best-matched businesses' if b2b else 'Focus on individual customers'}"
                       f"{', and use ads to bring in enquiries from ' + (', '.join(areas) or _place(d)) if b2c else ''}. " + (f"Keep {inr(held)} back for whichever channel performs better." if held > 0 else ""),
            "focus_segments": [s["name"] for s in d["segments"] if (s["kind"] == "b2b" and b2b) or (s["kind"] == "b2c" and b2c)][:5], "focus_areas": areas, "channels": channels,
            "messages": ["Start with their situation, not our product", "Offer a no-obligation visit", "Show how estimates are worked out"],
            "success_measures": ["Qualified enquiries", "Appointments booked", "Cost per qualified lead"],
            "risks": ["Demand estimates are indicative", "Early results will be too small to compare channels reliably"]}


def w_page(d: dict[str, Any]) -> dict[str, Any]:
    p, place, ta = _product(d), _place(d), d["language"] == "ta"
    faqs = [{"question": q, "answer": a} for q, a in d["faqs"]]
    if ta:
        return {"title": _cut(d["title"], 120), "content": {"headline": f"{place}: {p}", "subheadline": "உங்கள் தேவையைப் புரிந்து, தெளிவான ஆலோசனை.", "meta_description": f"{d['business']} - {place}",
                "sections": [{"heading": "எப்படி செயல்படுகிறோம்", "body": "முதலில் உங்கள் தேவையைக் கேட்போம். பிறகு நேரில் வந்து பார்த்து, எழுத்து மூலம் விலை தருவோம்."}], "faqs": [], "cta": "ஆலோசனை கோருங்கள்", "show_estimator": d["estimator"]}}
    if d["kind"] == "article":
        return {"title": _cut(d["title"], 120), "content": {"headline": _cut(d["title"], 120), "subheadline": "What to know before you decide.", "meta_description": _cut(f"A practical guide from {d['business']} for people in {place}.", 160),
                "sections": [{"heading": "Start with your own situation", "body": "The right choice depends on what you need, the space you have and how soon you want to start. Write these down before you speak to anyone."},
                             {"heading": "Questions to ask any provider", "body": "Ask what is included, what could change the price, who does the work and what happens if something goes wrong. Ask for the answers in writing."}], "faqs": faqs[:4], "cta": "Ask us a question", "show_estimator": False}}
    return {"title": _cut(d["title"], 120), "content": {
        "headline": _cut(f"{p[:1].upper() + p[1:]} in {place}, explained clearly", 120), "subheadline": "Tell us what you need. We will visit, answer your questions and put a quote in writing.",
        "meta_description": _cut(f"{d['business']} offers {p.lower()} in {place}. Request a {d['appointment'].lower()} and get a written quote.", 160),
        "sections": [{"heading": "How it works", "body": f"Tell us a little about what you need. We arrange a {d['appointment'].lower()}, look at your situation and give you a written quote. You decide in your own time."},
                     {"heading": "Why people choose us", "body": ". ".join(map(str, d["selling_points"][:3])) + "." if d["selling_points"] else "A local team and clear answers."}],
        "faqs": faqs[:5], "cta": f"Request a {d['appointment'].lower()}", "show_estimator": d["estimator"]}}


def w_google(d: dict[str, Any]) -> dict[str, Any]:
    p, place = _product(d), _place(d)
    heads = [_cut(p[:1].upper() + p[1:], 30), _cut(f"Serving {place}", 30), "Book a Site Visit", "Get a Written Quote", _cut(str(d["business"]), 30), "Clear Answers, No Pressure"]
    descs = [_cut(f"{d['business']} offers {p.lower()} in {place}. Ask for a visit and a written quote.", 90), "Tell us what you need. We visit, explain your options and put the price in writing."]
    return {"keywords": [str(k) for k in d["keywords"][:10]], "negative_keywords": ["jobs", "salary", "course", "free"], "headlines": list(dict.fromkeys(heads)), "descriptions": descs}


def w_meta(d: dict[str, Any]) -> dict[str, Any]:
    where, p, visit = ", ".join(d["areas"][:2]) or _place(d), _product(d), "visit"
    name, title = str(d["business"]), p[:1].upper() + p[1:]
    out: dict[str, Any] = {"primary_text": f"Thinking about {p.lower()} in {where}? {name} can {visit}, look at what would suit your place and give you a written quote. Ask us anything first. There is no obligation.",
           "headline": _cut(f"{title} near you", 40), "description": "Request a visit", "cta": "GET_QUOTE", "image_brief": "", "image_hash": "",
           "design": {"template": "statement", "headline": _cut(f"{title}, explained at your place", 90), "footer": "A visit, clear answers and a written quote."},
           "variants": [
               {"primary_text": f"Comparing providers of {p.lower()}? Ask each of them the same three questions and get the answers in writing. We are happy to answer all three before you decide anything.",
                "headline": "Three questions to ask first", "description": "Talk to us", "cta": "LEARN_MORE",
                "design": {"template": "checklist", "headline": "Ask every provider these three things", "points": ["What exactly is included?", "What could change the price?", "Who do I call if something goes wrong?"], "footer": "Get the answers in writing."}},
               {"primary_text": f"How it works with {name}: you tell us what you need, we visit and look properly, then you get a written quote for {p.lower()}. You decide in your own time.",
                "headline": "A visit first, then a written quote", "description": "Book a time", "cta": "GET_QUOTE",
                "design": {"template": "question", "headline": "What happens after you ask for a visit?", "footer": "We look, explain and put the price in writing."}}]}
    if len(d["areas"]) >= 2:
        half = max(1, len(d["areas"]) // 2)
        out["audiences"] = [{"name": _cut(" and ".join(a), 60), "areas": a, "age_min": 28, "age_max": 65} for a in (d["areas"][:half], d["areas"][half:])]
    if d.get("ai_pictures"):
        views = (f"A home in {where} in warm evening light, seen from the street.", "Two people at a kitchen table comparing two plain sheets of paper.", f"A visitor with a tape measure at the open gate of a house in {where}.")
        for v, scene in zip((out, *out["variants"]), views, strict=True):
            v["design"] = {"template": "ai", "scene": scene, "headline": v["design"]["headline"], "footer": v["design"].get("footer", "")}
    return out


def w_emails(d: dict[str, Any]) -> dict[str, Any]:
    out, say = [], owner_email.point(d.get("about", ""))
    for x in d["leads"]:
        ev = x["evidence"][0] if x["evidence"] else ""
        first = (x["contact"].get("name") or "").split(" ")[0]
        hook = {"Recently": "I read on your website that you have recently expanded.", "Published": "I saw on your website that you have set a sustainability target.", "Relies": "Your website mentions running on diesel generators during power cuts.",
                "Operates": "I noticed that your facility runs round the clock.", "Inviting": "I saw that you are inviting vendors for facility upgrades."}.get(ev.split(" ")[0], "")
        if not hook and ev.startswith("Roof"):
            hook = "From rooftop imagery, your building looks large enough to be worth a proper look."
        hook = hook or f"I am writing to {str(x['segment'] or 'businesses').lower()} around {x['area'] or _place(d)}."
        pain = x["pains"][0].lower() if x["pains"] else "rising running costs"
        body = (f"Hello{' ' + first if first else ''},\n\n{hook} {d['business']} provides {_product(d, True).lower()} in {_place(d)}, and {pain} is a common reason to look into it.{f' {say}' if say else ''}\n\n"
                f"We could visit {x['company']}, look at the site and tell you plainly whether this makes sense for you. The visit takes under an hour and there is no obligation.\n\nWould a short visit next week be useful?\n\nRegards,\n{d['business']}")
        out.append({"lead_id": x["lead_id"], "subject": _cut(f"{_product(d, True)[:1].upper() + _product(d, True)[1:]} for {x['company']}", 120), "body": body, "evidence_used": ev})
    return {"emails": out, "follow_ups": [
        {"after_days": 3, "subject": "A quick follow-up", "body": f"Hello {{name}},\n\nI wrote earlier in the week about a short visit to {{company}}. If someone else looks after this, could you point me to them?\n\nRegards,\n{d['business']}"},
        {"after_days": 7, "subject": "Closing the loop", "body": f"Hello {{name}},\n\nI will not keep writing. If this becomes useful for {{company}} later, reply to this email and we will arrange a visit.\n\nRegards,\n{d['business']}"}][:d.get("follow_ups", 2)]}


def w_referral(d: dict[str, Any]) -> dict[str, Any]:
    return {"headline": "Know someone who could use our help?", "message": f"If you were happy with {d['business']}, share your link with a friend or neighbour. We will look after them the way we looked after you.",
            "referrer_reward": "₹2,000 thank-you after their project is complete", "friend_reward": "Priority visit",
            "terms": "Paid once the referred customer's order is completed and paid in full. One reward per new customer. The business can change or end this programme at any time."}


def w_social_plan(d: dict[str, Any]) -> dict[str, Any]:
    """Posts from templates and the industry's own questions. Ideas already on the calendar are not repeated."""
    p, place, name, visit = _product(d), _place(d), str(d["business"]), str(d["appointment"]).lower()
    low, tags = p.lower(), [re.sub(r"\W", "", x.title()) for x in (p, f"{p} {place}", place, str(d["industry"]))]
    tags = [t for t in dict.fromkeys(tags) if 2 <= len(t) <= 40][:5]

    views = (f"A quiet street of homes in {place} in warm evening light, seen from across the road.", f"Two people at a table by a window, looking at a plain notebook together, in {place}.", f"Early morning over the roofs of {place}, with a soft sky.",
             "A tidy desk with a cup of tea, a pen and a closed folder, in daylight.", f"A front door standing open onto a sunny path in {place}.", "Hands measuring a wall with a tape measure, close up, in soft light.")
    shots = iter(views * 8)

    def picture(caption: str, template: str, headline: str, points: tuple[str, ...] = (), footer: str = "") -> dict[str, Any]:
        return {"platforms": d["platforms"], "format": "image", "caption": caption, "hashtags": tags, "alt_text": f"{headline}. {' '.join(points)}"[:400],
                "design": {"image": {"template": "ai", "scene": next(shots), "headline": _cut(headline, 90), "footer": _cut(footer, 60)} if d.get("ai_pictures")
                           else {"template": template, "headline": _cut(headline, 90), "points": list(points), "footer": _cut(footer, 60)}}}

    def video(caption: str, headline: str, scenes: tuple[tuple[str, str], ...]) -> dict[str, Any]:
        if d.get("ai_videos"):
            scene = next(shots)
            return {"platforms": d["platforms"], "format": "reel", "caption": caption, "hashtags": tags, "alt_text": f"A short video. {scene}"[:400],
                    "design": {"clip": {"scene": f"{scene} The camera moves slowly to the right.", "sound": "Calm, light music and quiet street sounds", "headline": _cut(headline, 60), "seconds": 6}}}
        return {"platforms": d["platforms"], "format": "reel", "caption": caption, "hashtags": tags, "alt_text": f"A short text video: {'. '.join(a for a, _ in scenes)}"[:400],
                "design": {"image": {"template": "statement", "headline": headline, "points": [], "footer": ""}, "scenes": [{"headline": _cut(a, 60), "text": _cut(b, 130)} for a, b in scenes]}}

    reels = [
        video(f"From first message to written quote, this is how we work. Nothing happens until you say yes. Message us to arrange a {visit} in {place}.", "How we work",
              (("How does it start?", "You send us a message about what you need."), ("We come and look", f"A {visit} at a time that suits you."), ("You get it in writing", "What is included, what it costs and how long it takes."), ("Then you decide", "Take your time. Ask us anything."))),
        video(f"Three things to check before you say yes to any quote for {low}. Save this for when you compare.", "Check any quote",
              (("Got a quote?", "Check these three things before you say yes."), ("What is included?", "Every item should be listed by name."), ("What could change?", "Ask what would make the price go up."), ("Who looks after it?", "Get one name and one number for later."))),
        video(f"What a {visit} with {name} looks like. We listen, look, measure and explain. You can ask as many questions as you like.", "A visit with us",
              ((f"A {visit}, step by step", "Here is what to expect."), ("First we listen", "What do you need, and what worries you?"), ("Then we look", "We measure and check what is possible."), ("Last, we explain", "In plain words, with no pressure."))),
    ]
    pictures = [
        picture(f"Before you choose anyone for {low}, ask these four questions. A good provider answers all of them without hesitation, in writing. Ask us too.", "checklist", "Four questions to ask any provider",
                ("What exactly is included?", "What could change the price?", "Who does the work?", "What happens if something fails?"), "Save this for later"),
        picture(f"We do not quote {low} over the phone. Every place is different, and a guess helps nobody. We visit first, then you get a price in writing.", "statement", "We visit first. Then we talk about price.", (), f"{name}, {place}"),
        picture("Two quotes, two prices. Which one is better? Put them side by side and compare the same lines in each. If a line is missing, ask why.", "checklist", "How to compare two quotes fairly",
                ("The same items in both", "The same quality, by name", "Warranty in writing", "A date to start and finish"), "Ask us if a line is unclear"),
        picture(f"Getting ready for a {visit}? Ten minutes of preparation makes it far more useful. Send us a message if you are not sure about any of these.", "checklist", f"Get ready for your {visit}",
                ("Note what you need most", "Keep recent bills at hand", "List your questions", "Choose who should be there"), "It takes ten minutes"),
        picture(f"We work in {place}, so when you call, someone nearby answers. Tell us where you are and what you are planning.", "statement", f"Your neighbours for {low} in {place}", (), "Send us a message"),
        picture("You do not have to decide on the day. We leave you a written quote, and you call us when you are ready. That is how we would want to be treated.", "statement", "Take the quote. Take your time.", (), "No pressure to decide on the day"),
        *(picture(f"{a} Ask us about your own situation, and we will give you a straight answer.", "question", q, (), "The answer is in the caption") for q, a in d["faqs"]),
    ]
    used = [str(x["caption"])[:60] for x in d["recent_posts"]]  # newest first

    def rested(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """New ideas first, then those that were shown longest ago."""
        return sorted(items, key=lambda x: -(used.index(x["caption"][:60]) if x["caption"][:60] in used else len(used)))

    want = min(d["reels_needed"], d["posts_needed"], len(reels))

    def mixed(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Alternate the looks, so the page does not show the same layout three times in a row."""
        looks: dict[str, list[dict[str, Any]]] = {}
        for x in items:
            looks.setdefault(x["design"]["image"]["template"], []).append(x)
        return [x for row in zip_longest(*looks.values()) for x in row if x]

    chosen = mixed(rested(mixed(pictures))[:d["posts_needed"] - want])
    for i, x in enumerate(rested(reels)[:want]):
        chosen.insert(min(len(chosen), 1 + 3 * i), x)
    return {"theme": _cut(d["theme"], 120), "posts": chosen}


def w_explanations(d: dict[str, Any]) -> dict[str, Any]:
    return {"items": [{"lead_id": x["lead_id"], "explanation": x["rule_text"][:480]} for x in d["leads"]]}


WRITERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "email_request": owner_email.read, "email_template": owner_email.template,
    "intelligence": w_intelligence, "strategy": w_strategy, "page": w_page, "google_ads": w_google, "meta_ads": w_meta, "emails": w_emails,
    "referral": w_referral, "social_plan": w_social_plan, "requested_post": owner_post.write, "lead_explanations": w_explanations}
