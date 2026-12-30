"""How the demo's scripted model reads "post this on Instagram tomorrow at 6 pm: ...".

It follows fixed patterns, so it understands far less than the real model. It never adds to the owner's words.
"""
import re
from datetime import date, datetime, timedelta
from typing import Any

VERB = r"(?:please\s+|can you\s+|could you\s+|kindly\s+)*(?:post|publish|share|upload|announce|put up|put|make|create|write)\b"
PLATFORM = r"(?:instagram|insta|ig|facebook|fb)\b"
WHERE = rf"(?:(?:on|to|in|at|for)\s+)?(?:(?:my|our|the|both)\s+)?{PLATFORM}(?:\s+(?:page|account|feed)\b)?(?:\s*(?:,|and\b|&)\s*(?:on\s+)?{PLATFORM})?"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
CLOCK = r"(?:at\s+)?(?:\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)|\d{1,2}:\d{2}|noon)\b"
DAY = rf"(?:(?:on|this|next)\s+)?(?:today|tonight|tomorrow|{'|'.join(DAYS)}|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTH}(?:\s+\d{{4}})?|{MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?|\d{{4}}-\d{{2}}-\d{{2}})\b"
NOW = r"(?:\bright\s+(?:now|away)|\bnow|\bimmediately|\bstraight away)\b"
WHEN = rf"(?:{NOW}|{DAY}|{CLOCK}|in\s+\d+\s+(?:minutes?|hours?|days?)\b|(?:in the\s+)?(?:morning|afternoon|evening)\b)"
FILLER = r"(?:(?:a|an|the|this)\s+)?(?:new\s+)?(?:post|reel|video|picture|photo|message|update)\b|this\b"
OTHER = {"linkedin": "LinkedIn", "twitter": "Twitter", "youtube": "YouTube", "whatsapp": "WhatsApp", "tiktok": "TikTok", "threads": "Threads", "pinterest": "Pinterest", "telegram": "Telegram", "google": "Google"}
EXAMPLE = "for example: Post on Instagram tomorrow at 6 pm: We are closed for Pongal."


def is_request(text: str) -> bool:
    """True when the owner asks for one particular post rather than for a plan."""
    return bool(re.match(rf"\s*{VERB}", text, re.I) and re.search(rf"\b{PLATFORM}", text, re.I) and not re.search(r"\b(posts|reels|adverts?|ads|campaigns?|plan|calendar)\b", split(text)[0], re.I))


def split(text: str) -> tuple[str, str, bool]:
    """(instruction, message, whether the message is the owner's own wording)"""
    text = text.strip()
    if m := re.search(r"[\u201c\"]([^\u201c\u201d\"]{2,})[\u201d\"]", text):
        return f"{text[:m.start()]} {text[m.end():]}", m[1].strip(), True
    if (m := re.search(r":\s|\n", text)) and re.match(VERB, text[:m.start()], re.I):
        return text[:m.start()], text[m.end():].strip(), True
    if m := re.match(rf"({VERB}.*?)\s(?:that says|that|saying|to say)\s(.+)$", text, re.I | re.S):
        words, tail = _tail(m[2])
        return f"{m[1]} {tail}", words, True
    if m := re.match(rf"({VERB}.*?)\sabout\s(.+)$", text, re.I | re.S):
        words, tail = _tail(m[2])
        return f"{m[1]} {tail}", words, False
    start = re.match(VERB, text, re.I)
    if not start:
        return "", text, True
    head, rest = start[0], text[start.end():].strip()
    while m := re.match(rf"(?:{WHERE}|{WHEN}|{FILLER}|and\b|[,\-\u2013\u2014])\s*", rest, re.I):
        head, rest = f"{head} {m[0]}", rest[m.end():]
    words, tail = _tail(rest)
    if tail and (m := re.search(rf"\s(?:{DAY}\s+)?{CLOCK}$", words, re.I)):  # "... tomorrow at 9 am on Instagram"
        words, tail = words[:m.start()], f"{m[0]} {tail}"
    return f"{head} {tail}", words.strip(), True


def _tail(words: str) -> tuple[str, str]:
    """Cut a closing "on Instagram tomorrow at 6 pm" off the message."""
    words = words.strip()
    m = re.search(rf"(?:^|\s){WHERE}(?:[\s,]|{WHEN})*[.!]?$", words, re.I)
    return (words[:m.start()].strip(), m[0]) if m else (words, "")


def _day(text: str, today: date) -> date | None:
    if m := re.search(r"\b\d{4}-\d{2}-\d{2}\b", text):
        return date.fromisoformat(m[0])
    if re.search(r"\b(today|tonight)\b", text):
        return today
    if re.search(r"\btomorrow\b", text):
        return today + timedelta(days=1)
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH})(?:\s+(\d{{4}}))?", text) or re.search(rf"\b({MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", text):
        n, name = (m[1], m[2]) if m[1].isdigit() else (m[2], m[1])
        month, year = MONTHS.index(name[:3]) + 1, int(m[3] or today.year)
        day = date(year, month, int(n))
        return day if m[3] or day >= today else date(year + 1, month, int(n))
    for i, name in enumerate(DAYS):
        if re.search(rf"\b{name}\b", text):
            return today + timedelta(days=(i - today.weekday() - 1) % 7 + 1)
    return None


def _clock(text: str) -> str:
    if m := re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", text):
        return f"{int(m[1]) % 12 + (12 if m[3] == 'pm' else 0):02d}:{m[2] or '00'}"
    if m := re.search(r"\b(\d{1,2}):(\d{2})\b", text):
        return f"{int(m[1]):02d}:{m[2]}"
    return next((v for k, v in (("noon", "12:00"), ("morning", "09:00"), ("afternoon", "15:00"), ("evening", "18:30"), ("tonight", "19:30")) if re.search(rf"\b{k}\b", text)), "")


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rsplit(" ", 1)[0] + "\u2026"


def write(d: dict[str, Any]) -> dict[str, Any]:
    if re.match(r"\s*(delete|remove|cancel|change|edit)\b", d["request"], re.I):
        return {"cannot": "I can only prepare a new post here. To change or remove one, use the buttons beside it on the calendar."}
    instruction, words, own = split(d["request"])
    low = instruction.lower()
    if m := re.search(rf"\b({'|'.join(OTHER)})\b", low):
        return {"cannot": f"I can post on Facebook and Instagram only, not on {OTHER[m[1]]}."}
    if re.search(r"\b(posts|reels)\b", low) or re.match(rf"\s*{VERB}\s+(?:me\s+)?(?:\d+|some|several|a few)\s+(?:\w+\s+)?(?:posts|reels)\b", d["request"], re.I):
        return {"cannot": "I prepare one post at a time here. For several, use Plan posts."}
    if re.search(r"\bstor(y|ies)\b", low):
        return {"cannot": "I can publish posts and reels, but not stories."}
    if len(words) < 2:
        return {"cannot": f"Say what the post should say, {EXAMPLE}"}
    now = datetime.fromisoformat(d["now"].split(" ")[1])
    try:
        day = _day(low, now.date())
    except ValueError:
        return {"cannot": "I could not find that date in the calendar. Write it like \u201c14 January at 6 pm\u201d."}
    clock = _clock(low)
    if m := re.search(r"\bin (\d{1,4}) (minute|hour|day)", low):
        later = now + timedelta(**{f"{m[2]}s": int(m[1])})
        day, clock = later.date(), clock if m[2] == "day" else f"{later:%H:%M}"
    words = words[0].upper() + words[1:]
    caption = words if own else f"{words.rstrip('.')}. Message us if you would like to know more."
    lines = [x.strip() for x in re.split(r"(?<=[.!?])\s|\n", words) if x.strip()]
    head = _short(lines[0].rstrip("."), 80)
    reel = bool(re.search(r"\b(reel|video)\b", low))
    photo = d["chosen_photo"] or next((p["id"] for p in d["photos"] if len(p["shows"]) > 3 and p["shows"].lower() in low), "")
    scenes = [{"headline": _short(x, 60), "text": ""} for x in lines[:5] if len(x) > 1]
    if len(scenes) < 2:
        scenes.append({"headline": _short(str(d["business"]), 60), "text": ""})
    show = _short(f"A calm, bright picture that fits this message: {words}", 600)
    if reel and d.get("ai_videos"):
        design: dict[str, Any] = {"clip": {"scene": show, "headline": _short(head, 60), "seconds": 6}}
    elif reel:
        design = {"image": {"template": "statement", "headline": head}, "scenes": scenes}
    elif photo:
        design = {"image": {"template": "photo", "photo_id": photo}}
    else:
        design = {"image": {"template": "ai", "scene": show, "headline": head} if d.get("ai_pictures") else {"template": "statement", "headline": head}}
    platforms = [name for name, rule in (("facebook", r"\b(facebook|fb)\b"), ("instagram", r"\b(instagram|insta|ig)\b")) if re.search(rule, low)]
    tags = [] if own else [t for t in (re.sub(r"\W", "", str(x).title()) for x in (*d["products"][:1], *d["locations"][:1])) if 2 <= len(t) <= 40]
    return {"platforms": platforms, "right_away": bool(re.search(NOW, low)), "date": day.isoformat() if day else "", "time": clock, "own_words": own, "format": "reel" if reel else "image", "caption": caption[:1800], "hashtags": tags,
            "design": design, "alt_text": "" if photo else head}
