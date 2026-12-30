"""How the demo's scripted model reads "find 10 new hotels and offer them a visit" and writes the email.

It follows fixed patterns, so it understands far less than the real model. It never adds to the owner's words.
"""
import re
from datetime import datetime
from typing import Any

from growthos.agent.owner_post import CLOCK, MONTH, WHEN, _clock, _day, _short

DO = r"(?:offer|ask|invite|thank|introduce|remind|wish|check|request|share|give|show|explain|congratulate|follow up|let them)"
TELL = r"(?:saying(?:\s+that)?|to say(?:\s+that)?|that says|(?:and |to )?tell(?:ing)? them(?:\s+that)?|(?:and |to )?let(?:ting)? them know(?:\s+that)?)"
ANYONE = {"customer", "client", "business", "businesse", "lead", "prospect", "compan", "companie", "people", "one", "contact", "email", "mail", "buyer", "enquirie", "them", "firm", "organisation", "place", "day", "week", "follow-up", "followup"}
EXAMPLE = "for example: Find 10 new hotels in Chennai and offer them a site visit."


def split(text: str) -> tuple[str, str, bool]:
    """(who and when, what to say, whether that is the owner's own wording)"""
    text = text.strip()
    if m := re.search(r"[\u201c\"]([^\u201c\u201d\"]{4,})[\u201d\"]", text):
        return f"{text[:m.start()]} {text[m.end():]}", m[1].strip(), True
    if m := re.search(r":\s|\n", text):
        return text[:m.start()], text[m.end():].strip(), True
    if m := re.search(rf"[,\s]{TELL}\s+(.+)$", text, re.I | re.S):
        return text[:m.start()], m[1].strip(), True
    if m := re.search(rf"(?:,|\band\b|\bto\b)\s*(?:and\s+|then\s+)?({DO}\b.+)$", text, re.I | re.S):
        return _late(text[:m.start()], m[1])
    if m := re.search(r"\babout\s+(.+)$", text, re.I | re.S):
        return _late(text[:m.start()], m[1])
    return text, "", False


def _late(head: str, about: str) -> tuple[str, str, bool]:
    """Move a closing "tomorrow at 9 am" or "every week" from the message to the instruction."""
    m = re.search(rf"(?:[\s,]+(?:{WHEN}|every\s+(?:day|week|month|\d+\s+days)|daily|weekly|monthly))+[.!]?$", about, re.I)
    if m and not re.search(rf"\b(today|tonight|tomorrow|now|every|daily|weekly|monthly)\b|{CLOCK}", m[0], re.I):
        m = None  # "about our holiday on 14 January" is a date in the message
    return (f"{head} {m[0]}", about[:m.start()].strip(" .,"), False) if m else (head, about.strip(" ."), False)


def _audience(low: str) -> str:
    rules = (
        ("no_reply", r"\b(not|never|n't|no)\b.{0,20}\b(repl\w*|respond\w*|answer\w*|heard)"), ("not_contacted", r"\b(never|not yet|not)\b.{0,14}\b(wrote|written|contacted|emailed|mailed)"),
        ("quoted", r"\b(proposal|quote|quotation)s?\b"), ("lost", r"\b(went|gone|go|are) cold\b|\blost\b"), ("interested", r"\b(interest\w*|enquired|asked)\b"),
        ("new_businesses", r"\b(find|search for|look for|discover|new|fresh|prospects?)\b"), ("customers", r"\b(customers?|clients?|buyers?|bought)\b"),
        ("everyone", r"\b(everyone|everybody|all (my |our |the )?(contacts|leads|people))\b"))
    return next((name for name, rule in rules if re.search(rule, low)), "")


def read(d: dict[str, Any]) -> dict[str, Any]:
    text = d["request"]
    head, words, own = split(text)
    low = head.lower()
    if re.search(r"\b(whatsapp|sms|text message)\b", low):
        return {"cannot": "I can only send emails here, not WhatsApp or text messages."}
    if re.match(r"\s*(delete|remove|cancel|stop|unsubscribe)\b", low):
        return {"cannot": "I can only prepare a new email here. To stop one, use the buttons beside it below."}
    who = _audience(low)
    seg = next((s for s in d["segments"] if s["key"].rstrip("s")[:6] in low), None)
    private = (seg and seg["kind"] == "b2c") or re.search(r"\b(homeowners?|home owners?|households?|famil(y|ies)|residents?|individuals|private people)\b", low)
    if private and who in ("new_businesses", ""):
        return {"cannot": "I can find businesses, but I do not look up private people. To reach them, use adverts, or email people who asked to hear from you."}
    segment = seg["key"] if seg else ""
    if not segment and who in ("new_businesses", ""):
        m = re.search(r"\b(?:new|find|discover|email|mail)\s+(?:\d+\s+)?(?:new\s+|more\s+)?(?:local\s+)?([a-z][a-z-]+?)s\b", low)
        segment = m[0].split()[-1] if m and m[1] not in ANYONE else ""
    names = []
    if segment and not who:
        who = "new_businesses"
    if not who and (m := re.search(r"\b(?:[Ee]mail|[Mm]ail|[Ww]rite to|to)\s+((?:[A-Z][\w&.'-]*\s?)+)", head)):
        who, names = "named", [x.strip() for x in re.split(r"\s+and\s+|,", m[1]) if len(x.strip()) > 1]
    if not who:
        return {"cannot": f"Say who should get the email, {EXAMPLE}"}
    if not words and who not in ("new_businesses", "not_contacted"):
        return {"cannot": "Say what the email should say, for example: Email our customers about our new office in Adyar."}
    now = datetime.fromisoformat(d["now"].split(" ")[1])
    try:
        day = _day(low, now.date())
    except ValueError:
        return {"cannot": "I could not find that date in the calendar. Write it like \u201c14 January at 10 am\u201d."}
    count = re.search(rf"\b(\d{{1,4}})\s+(?!{MONTH}|am\b|pm\b|days?\b|weeks?\b|follow|minutes?\b|hours?\b)[a-z]", low)
    place = re.search(rf"\bin\s+(?!{MONTH})([A-Z]\w+(?:\s[A-Z]\w+)*)", head)
    city = next((x for x in d["locations"] if place and str(x).lower() == place[1].lower()), "")
    every = 1 if re.search(r"\b(every day|daily)\b", low) else 7 if re.search(r"\b(every week|weekly)\b", low) else 30 if re.search(r"\b(every month|monthly)\b", low) else int(m[1]) if (m := re.search(r"\bevery (\d{1,2}) days\b", low)) else 0
    follow = 0 if re.search(r"\b(no|without( any)?) follow", low) else {"one": 1, "two": 2, "three": 3}.get(m[1], 0) or int(m[1]) if (m := re.search(r"\b([1-3]|one|two|three) follow", low)) else -1
    out = {"audience": who, "people": "b2c" if private else "b2b" if re.search(r"\bbusiness", low) and who != "new_businesses" else "any", "segment": segment, "city": city, "area": place[1] if place and not city else "",
           "names": names, "count": int(count[1]) if count else 0, "date": day.isoformat() if day else "", "time": _clock(low), "every_days": min(every, 90), "follow_ups": follow}
    if own and len(words) > 1:
        words = words[0].upper() + words[1:]
        first = re.split(r"(?<=[.!?])\s|\n", words)[0].rstrip(".")
        return {**out, "own_words": True, "words": words[:2800], "subject": _short(first, 80), "about": first[:600]}
    return {**out, "about": words[:600]}


def _you(text: str) -> str:
    for a, b in ((r"\bthey are\b", "you are"), (r"\bthey\b", "you"), (r"\bthem\b", "you"), (r"\btheir\b", "your")):
        text = re.sub(a, b, text, flags=re.I)
    return text


def point(about: str) -> str:
    """The owner's subject as one sentence to the reader."""
    about = _you(about.strip(" ."))
    if not about:
        return ""
    return f"I would like to {about[0].lower() + about[1:]}." if re.match(rf"{DO}\b", about, re.I) else f"I am writing about {about}."


OPENING = {"customers": ("A note from {b}", "Thank you for choosing {b}."), "quoted": ("Your proposal from {b}", "We sent you a proposal, and I wanted to see how it looks to you."),
           "interested": ("Your enquiry with {b}", "Thank you for your interest in {b}."), "no_reply": ("One more note from {b}", "I wrote to you a little while ago and may have missed you."),
           "lost": ("Is now a better time?", "You asked us for help some time ago, and it was not the right moment."), "not_contacted": ("An introduction from {b}", "I am writing from {b}."),
           "new_businesses": ("An introduction from {b}", "I am writing from {b}.")}


def template(d: dict[str, Any]) -> dict[str, Any]:
    subject, opening = (x.format(b=d["business"]) for x in OPENING.get(d["audience"], ("A note from {b}", "I am writing from {b}.")))
    say = point(d["about"]) or f"We would like to offer you a {str(d['appointment']).lower()}."
    return {"subject": subject[:120], "body": f"Hello {{name}},\n\n{opening} {say}\n\nJust reply to this email and we will take it from there.\n\nRegards,\n{d['business']}", "follow_ups": follow_ups(d)[:d["follow_ups"]]}


def follow_ups(d: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"after_days": n, "subject": subject, "body": f"Hello {{name}},\n\n{line}\n\nRegards,\n{d['business']}"} for n, subject, line in (
        (3, "A quick follow-up", "I wrote a few days ago and wanted to make sure you saw it. If you have a question, just reply here."),
        (7, "Closing the loop", "I will not keep writing. If this becomes useful later, reply to this email and we will help."),
        (14, "Whenever you are ready", "One last note from me. You can reply to this email at any time."))]
