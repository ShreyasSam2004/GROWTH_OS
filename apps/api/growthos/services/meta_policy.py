"""Checks made before anything is offered for approval on Facebook or Instagram.

They cover the common, clear-cut breaches of Meta's advertising and community rules. Meta reviews every advert
itself and its decision is final, so passing here is not a promise that Meta will accept it.
"""
import re
from typing import Any

from growthos.core.errors import Invalid

MAX_CAPTION, MAX_HASHTAGS, MAX_MENTIONS = 2200, 30, 20

PERSONAL = re.compile(
    r"\b(are you|you are|you're|you were|do you have|suffering from|other|fellow|meet)\b[^.?!\n]{0,40}\b(diabet\w*|depress\w*|anxiety|cancer|hiv|disab\w*|overweight|obese|fat|pregnan\w*|infertil\w*|divorced|"
    r"bankrupt\w*|in debt|broke|low credit|bad credit|unemployed|jobless|criminal|convicted|hindus?|muslims?|christians?|sikhs?|jains?|buddhists?|brahmins?|dalits?|gay|lesbian|bisexual|transgender)\b", re.I)
PROMISE = re.compile(
    r"\bguarantee(d|s)?\b[^.\n]{0,40}\b(sav\w+|return\w*|income|profit\w*|result\w*|approv\w+|cure\w*|weight)\b|\b(sav\w+|return\w*|income|profit\w*|result\w*|approv\w+)\b[^.\n]{0,20}\bguaranteed\b|"
    r"\b100\s?% (guaranteed|risk[- ]free|safe|cure)\b|\brisk[- ]free (return|investment|income|profit)\w*|\bget rich\b|\bearn (up to )?(₹|rs\.?|inr) ?[\d,]+ (a|per|every) (day|week)\b|\bmiracle\b|\bzero electricity bills? (for life|forever)\b", re.I)
BODY = re.compile(r"\bbefore (and|&|/) after\b[^.\n]{0,40}\b(weight|skin|hair|body|fat|results?)\b|\blose \d+ ?(kg|kilos?|pounds?)\b", re.I)
BAIT = re.compile(r"\b(like|share|tag|comment)\b[^.\n]{0,30}\b(to win|to enter|if you agree|and win|\d+ friends|a friend who)\b|\blike (and|&) share\b|\btag (a|your|\d+) friends?\b", re.I)
REFUSED = (
    (re.compile(r"\b(vote for|election|electoral|political party|\bMLA\b|\bMP candidate|manifesto)\b", re.I), "Adverts and posts about elections or politics need Meta's written authorisation, so GrowthOS does not publish them."),
    (re.compile(r"\b(betting|casino|gambl\w+|rummy|poker|lottery|satta)\b", re.I), "Gambling needs Meta's written permission, so GrowthOS does not publish it."),
    (re.compile(r"\b(cigarettes?|tobacco|vap(e|es|ing)|gutk\w+|e-cigarettes?)\b", re.I), "Meta does not allow the promotion of tobacco or vaping products."),
    (re.compile(r"\b(firearms?|ammunition|rifles?|pistols?|explosives?)\b", re.I), "Meta does not allow the promotion of weapons."),
    (re.compile(r"\b(bitcoin|crypto(currency)?|forex|binary options?)\b", re.I), "Adverts for crypto and similar products need Meta's written permission, so GrowthOS does not publish them."),
)
SPECIAL = (
    ("CREDIT", ("CREDIT", "FINANCIAL_PRODUCTS_SERVICES"), re.compile(r"\b(loans?|emis?|credit cards?|mortgages?|(zero|no|low)[- ]cost emi|easy instal\w+|financing available)\b", re.I), "loans or credit"),
    ("HOUSING", ("HOUSING",), re.compile(r"\b((flats?|apartments?|plots?|villas?|houses?|homes?)\s+(for|on)\s+(sale|rent|lease)|(buy|rent) (a|your) (flat|apartment|plot|villa|house|home)|\d ?bhk)\b", re.I), "homes or property"),
    ("EMPLOYMENT", ("EMPLOYMENT",), re.compile(r"\b(we('re| are) hiring|job (openings?|vacanc\w+|offers?)|join our team|walk[- ]in interview|vacancy)\b", re.I), "jobs"),
)


def problems(text: str) -> list[str]:
    out = [message for rule, message in REFUSED if rule.search(text)]
    if m := PERSONAL.search(text):
        out.append(f"\u201c{m[0]}\u201d tells the reader something personal about themselves. Meta does not allow that. Describe your service instead.")
    if m := PROMISE.search(text):
        out.append(f"\u201c{m[0]}\u201d promises a result. Say what you do, not what will certainly happen.")
    if m := BODY.search(text):
        out.append(f"\u201c{m[0]}\u201d makes a body or before-and-after claim, which Meta does not allow.")
    if m := BAIT.search(text):
        out.append(f"\u201c{m[0]}\u201d asks for likes, shares or tags. Meta shows posts like that to fewer people.")
    return out


def _words(design: dict[str, Any]) -> list[str]:
    return [design.get("headline", ""), *design.get("points", []), design.get("footer", ""), design.get("scene", ""), design.get("sound", "")]


def post_problems(caption: str, hashtags: list[str], design: dict[str, Any], *, extra: str = "") -> list[str]:
    scenes = design.get("scenes") or []
    text = "\n".join([caption, *_words(design.get("image") or {}), *_words(design.get("clip") or {}), *(f"{s['headline']}. {s.get('text', '')}" for s in scenes)])
    out = problems(text)
    if len(caption) + len(extra) + sum(len(h) + 2 for h in hashtags) > MAX_CAPTION:
        out.append("The caption is longer than Instagram allows. Shorten it.")
    if len(hashtags) + caption.count("#") > MAX_HASHTAGS:
        out.append("Instagram allows at most 30 hashtags.")
    if caption.count("@") > MAX_MENTIONS:
        out.append("Instagram allows at most 20 mentions.")
    return out


def ad_problems(content: dict[str, Any], audiences: list[dict[str, Any]] | None = None) -> list[str]:
    versions = [content, *(content.get("variants") or [])]
    text = "\n".join(line for v in versions for line in (v["primary_text"], v["headline"], v.get("description", ""), *_words(v.get("design") or {})))
    out = problems(text)
    declared = content.get("special_category") or "NONE"
    for _, accepted, rule, subject in SPECIAL:
        if rule.search(text) and declared not in accepted:
            out.append(f"This advert mentions {subject}. Meta requires that to be declared. Choose the matching special category.")
    if declared != "NONE" and any(int(a.get("age_min", 18)) > 18 or int(a.get("age_max", 65)) < 65 for a in audiences or []):
        out.append("Adverts in a special category cannot be limited by age. Set every audience to 18 to 65.")
    return out


def require(found: list[str]) -> None:
    if found:
        raise Invalid(found[0], errors=[{"field": "", "message": x} for x in found])
