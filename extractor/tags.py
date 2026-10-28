"""Tags from a controlled vocabulary, so the same idea gets the same chip everywhere.

Sources label events in their own words ("Colloquia / Seminar / Lecture",
"Event – IID – Research Updates"); the model invents its own keywords. Left
as they are, the feed would show a different tag for every source. Instead,
each event is matched against the vocabulary below, in four groups shown in
this order:

    format     what kind of event it is      lecture, workshop, networking, exhibition
    topic      what it is about              ai, entrepreneurship, public-health, climate
    audience   who it is for                 undergraduates, phd-students, open-to-public
    logistics  what to know before going     free-food, registration-required, virtual

Format and topic are read from the title and the source's own labels, which
are short and reliable, and from the start of the description. Audience is
read only from explicit phrases, because a speaker's bio ("received her PhD
from ...") would otherwise tag a talk as being for PhD students.
"""
from __future__ import annotations

import re

MAX_TAGS = 10
MAX_FREE_TAGS = 2      # source or model keywords kept beyond the vocabulary
DESCRIPTION_CHARS = 1200

FORMAT = {
    "lecture": r"lecture|keynote|colloqui|distinguished speaker|fireside chat|book talk|author talk|in conversation",
    "seminar": r"seminar|research updates?|brown ?bag",
    "workshop": r"workshop|bootcamp|boot camp|hands-on|training|carpentry|tutorial|clinic|master ?class",
    "panel": r"panel|roundtable|round table|debate",
    "conference": r"conference|symposium|summit|forum\b|convening",
    "networking": r"networking|mixer|meet (and|&) greet|coffee chats?|coffee (\+|and|&) connections|career conversations?",
    "info-session": r"info(rmation(al)?)? session|recruiting event|employer (visit|presentation)|campus connect",
    "career-fair": r"career fair|job fair|career expo",
    "office-hours": r"office hours|drop-?in hours|advising hours",
    "reading-group": r"reading group|journal club|book club",
    "hackathon": r"hackathon|datathon|pitch (competition|night)|demo day",
    "competition": r"competition|challenge|contest|prize|award ceremony",
    "screening": r"screening|film series|movie night|cinema|documentary",
    "performance": r"concert|performance|recital|theat(er|re) production|dance show|open mic|comedy|choir|orchestra|a cappella",
    "exhibition": r"exhibition|exhibit\b|gallery|on view|installation",
    "tour": r"\btours?\b|walking tour|open house|visit day",
    # Not a bare "social": that also matches "Social Sciences" and "social impact".
    "social": r"socials?(?= hour| event| night|$)|ice cream social|party|reception|happy hour|celebration|gathering|game night|trivia|festival|picnic|halloween",
    "service": r"prayers?|worship|service of|mass\b|shabbat|vespers|evensong|meditation|chapel",
    "fitness": r"yoga|fitness|\brun\b|running club|pilates|workout|intramural",
    "orientation": r"orientation|welcome (week|event)|kickoff|kick-off",
}

TOPIC = {
    "ai": r"\bai\b|artificial intelligence|machine learning|\bml\b|deep learning|neural|large language model|\bllms?\b|generative",
    "data-science": r"data science|data scien|statistic|analytics|\bdata\b",
    "computer-science": r"computer science|computing|software|programming|algorithm|robot|cyber|quantum comput",
    "engineering": r"engineering|bioengineering|materials science|mechanical|electrical",
    "entrepreneurship": r"entrepreneur|start-?ups?|founder|venture|innovation lab|i-?lab|product-market fit|customer discovery",
    "business": r"business|management|strategy|marketing|leadership|\bmba\b|operations",
    "finance": r"finance|financial|investment|investing|banking|private equity|hedge fund|fintech|economy of",
    "consulting": r"consulting|consultanc",
    "law": r"\blaw\b|legal|attorney|lawyer|court|justice|constitution",
    "policy": r"policy|policies|regulation|governance|government|public service|legislat",
    "politics": r"politic|election|democra|ballot|voting|congress|geopolitic",
    "public-health": r"public health|epidemiolog|global health|health policy|infectious|vaccine|pandemic",
    "medicine": r"medicine|medical|clinical|patient|hospital|physician|cancer|disease",
    "life-sciences": r"biology|genetic|genom|neuroscien|brain|cell\b|molecular|ecology|evolution",
    "climate": r"climate|energy|sustainab|environment|carbon|renewable|clean tech",
    "economics": r"economic|econom(y|ies)|labor market|inequality|growth and|trade\b",
    "history": r"histor|revolution|archive|heritage|1776|centur(y|ies)",
    "arts": r"\bart\b|\barts\b|artist|painting|sculpture|photograph|ceramics|drawing|museum",
    "music": r"music|concert|jazz|orchestra|choir|song",
    "film": r"\bfilm|cinema|movie",
    "literature": r"literature|poetry|poet\b|novel|fiction|writing|author|book\b",
    "religion": r"religio|faith|interfaith|spiritual|theolog|divinity|prayer",
    "humanities": r"humanities|philosoph|classics|linguistic",
    "social-sciences": r"social sciences?|sociolog|anthropolog|psycholog|demograph",
    "education": r"education|teaching|pedagog|learning sciences|school reform",
    "global": r"international|global|worldwide|foreign|diplomac|africa|asia|europe|latin america|middle east|china|india|iran|morocco",
    "diversity": r"diversity|inclusion|equity|belonging|\bdei\b|lgbtq|women in|black history|latinx|indigenous",
    "wellbeing": r"wellbeing|well-being|wellness|mental health|mindful|resilience|stress",
    "design": r"design|architecture|urban planning|landscape",
    "math-physics": r"mathemat|physics|astronom|astrophys|cosmolog",
    "ethics": r"ethic|moral|responsib",
    "media": r"journalis|media\b|news\b|communication|podcast",
    "careers": r"career|job search|resume|résumé|interview prep|internship|recruit|hiring|fellowship",
}

AUDIENCE = {
    "undergraduates": r"undergraduates?|college students|first-years|freshm[ae]n|seniors and juniors|for undergrads",
    "graduate-students": r"graduate students|grad students|master'?s students",
    "phd-students": r"ph\.?d\.? students|doctoral students|postdocs?",
    "alumni": r"\balumni\b|alumnae",
    "faculty-staff": r"faculty and staff|for staff|for faculty",
    "open-to-public": r"open to the public|free and open|general public|all are welcome|everyone is welcome",
    "harvard-only": r"harvard (id|key) (holders|required)|huid holders|harvard affiliates only|current harvard affiliates",
}

LOGISTICS = {
    # Food at the event. Words that only mean food, and receptions only in phrasings that
    # mean a party ("followed by a reception", "networking reception"): a bare "reception"
    # is also "the reception of Darwin's work". Not "coffee chat" (a meeting), "cookies"
    # (browser cookies) or "lunchtime" (a time).
    "free-food": "|".join([
        r"(lunch|dinner|breakfast|brunch|food|meal|snacks?)s? (is |are |will be )?(provided|served|included|available)",
        r"refreshments|free food|pizza|food will be|light (bites|fare|lunch|dinner|breakfast)|snacks",
        r"food (and|&) (beverages?|drinks?)|(beverages?|drinks?) (and|&) (food|snacks)",
        r"food trucks?|ice cream|\bdesserts?\b|\b(donuts|doughnuts|bagels|tacos|boba)\b|\bbrunch\b|catered",
        r"lunch (and|&) learn",
        r"(networking|opening|evening|holiday|welcome|closing|wine|cocktail|book|celebratory) reception",
        r"reception (to follow|will follow|follows|afterwards?|immediately (after|following))",
        r"followed by (a|an) [a-z ]{0,20}reception|join us for (a|an|the) [a-z ]{0,20}reception",
    ]),
    # Explicit phrases only: a bare "free" also matches "feel free" and "free speech".
    "free": r"free and open|free of charge|free admission|admission is free|free event|no cost|free entry",
    "ticketed": r"tickets? (required|available)|\$\d+|admission fee|early bird pricing",
    "registration-required": r"registration (is )?required|must register|please register|rsvp required|registration required|register (here|by|in advance|now)",
    "walk-in": r"drop-?in|walk-?ins? welcome|no registration (needed|required)|first come,? first served",
    "recorded": r"recorded|recording will be",
}

# Generic words that say nothing as a chip.
STOP_TAGS = {"event", "events", "other", "general", "community", "harvard", "students", "student",
             "special-events", "featured", "misc", "news", "public", "university"}

# Tags other code already sets from structured fields, kept if present.
STRUCTURED = ["multi-day", "in-person", "virtual", "hybrid", "all-day", "recurring", "registration-required",
              "walk-in", "free", "ticketed", "harvard-id-required"]

_COMPILED = {name: re.compile(rf"\b(?:{pattern})", re.I)
             for group in (FORMAT, TOPIC, AUDIENCE, LOGISTICS) for name, pattern in group.items()}
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")[:40]


def _matches(group: dict, text: str) -> list[str]:
    return [name for name in group if _COMPILED[name].search(text)]


# Toy example (checked by running it):
#   title "AI Founders Mixer", description "Meet other student founders. Pizza will be served."
#   -> ["networking", "ai", "entrepreneurship", "free-food"]
#      format: "mixer"   topic: "AI", "founder"   logistics: "pizza"
# Every source ends up speaking the same tags, so one filter chip works everywhere.
def tag_event(*, title: str, description: str | None, labels: list[str], existing: list[str]) -> list[str]:
    """The event's tags: vocabulary matches first, then structured tags, then a few free ones.

    labels    the source's own categories and types (Localist event types, Gazette classifications)
    existing  tags set so far: structured ones (virtual, free...) and the source's or model's keywords
    """
    head = " ".join([title] + labels)
    body = (description or "")[:DESCRIPTION_CHARS]
    found: list[str] = []

    found += _matches(FORMAT, head) or _matches(FORMAT, body)[:1]
    topics = _matches(TOPIC, head)
    # The description adds at most two topics, and only ones it mentions at least twice:
    # a long abstract or speaker bio names many fields in passing.
    if len(topics) < 2:
        repeated = [t for t in TOPIC if t not in topics and len(_COMPILED[t].findall(body)) >= 2]
        topics += repeated[: 2 - len(topics)]
    found += topics
    found += _matches(AUDIENCE, f"{head} {body}")
    # Logistics phrases are specific enough to search the whole description, and they sit
    # at its end ("Refreshments will be served before the talk"), past the cut above.
    found += _matches(LOGISTICS, f"{head} {description or ''}")

    existing_slugs = [slug(t) for t in existing if t]
    label_slugs = {slug(t) for t in labels if t}
    found += [t for t in STRUCTURED if t in existing_slugs]
    # "Talk" with no better format: a lecture.
    if not any(t in FORMAT for t in found) and re.search(r"\btalk\b|\bspeaker\b", head, re.I):
        found.insert(0, "lecture")

    # Keep a couple of the model's or source's own topic keywords for flavor ("morocco",
    # "founder"), when they add something the vocabulary does not already say. Source
    # labels ("Special Events", "OSRDS") are not kept: they were already matched against
    # the vocabulary above, and what is left of them is office jargon.
    vocabulary = set(FORMAT) | set(TOPIC) | set(AUDIENCE) | set(LOGISTICS) | set(STRUCTURED)
    free = [t for t in existing_slugs
            if t and t not in vocabulary and t.rstrip("s") not in vocabulary and t not in label_slugs
            and t not in STOP_TAGS and t.count("-") <= 1 and len(t) <= 20 and not t.isdigit()]

    out: list[str] = []
    for tag in found + free[:MAX_FREE_TAGS]:
        if tag not in out:
            out.append(tag)
    # free and ticketed contradict; the explicit price wins.
    if "ticketed" in out and "free" in out:
        out.remove("free")
    if "walk-in" in out and "registration-required" in out:
        out.remove("walk-in")
    return out[:MAX_TAGS]
