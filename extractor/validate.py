"""Accept or reject each candidate, with a reason either way.

The gateway guarantees the model's reply matches the response schema. That
says nothing about whether the content is true, so model output gets extra
checks here: the title must appear in the page text, and every link must be
one that is actually on the page. Every record, from any method, is then
validated against contracts/event.schema.json with the same validator the
backend uses. The backend rejects a whole batch if one record is invalid, so
an invalid record must never reach it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from jsonschema import Draft202012Validator

import config
from normalize import Candidate, canonical_url, clean_text, to_event
from parsers.llm import PreparedPage

# Events further out than this are almost always a misread year.
MAX_FUTURE_DAYS = 400
# Longer than this is a season or a term, not an event; kept, but flagged.
LONG_EVENT_DAYS = 120
# Share of a title's words that must appear on the page for model output.
TITLE_WORD_COVERAGE = 0.8

# Listed like events, but nothing to attend: closures ("Museums Closed", "Department
# Closed for Thanksgiving", "Libraries closed (Veterans Day)") and deadlines ("[Submission
# Deadline]", "Fellowship Applications Due"). From any source: calendars list both.
# "Closed" must end the phrase or be followed by for/on/through/a bracket, so "Closed
# Loop Recycling" or "closed captioning" stay events.
NOT_AN_EVENT = re.compile(
    r"^(?:[\w&'’.\-]+\s+){0,4}closed\s*(?:$|[\-–—:(\[]|for\b|on\b|today\b|through\b|until\b)"
    r"|^no\s+classes\b"
    r"|\[\s*(?:submission\s+|application\s+|registration\s+)?deadline\s*\]"
    r"|^(?:[\w&'’.\-]+\s+){0,4}(?:submission|application|registration|nomination)s?\s+"
    r"(?:deadline|due|close[sd]?)\b"
    r"|\bapplications?\s+(?:are\s+)?due\b",
    re.I)


@dataclass
class Verdict:
    accepted: bool
    record: dict | None
    reasons: list[str] = field(default_factory=list)   # why it was rejected
    warnings: list[str] = field(default_factory=list)  # accepted, but something was fixed or doubtful
    candidate: Candidate | None = None


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def title_on_page(title: str, page_text: str) -> bool:
    norm_title, norm_page = _norm(title), _norm(page_text)
    if norm_title.strip() and norm_title in norm_page:
        return True
    words = [w for w in norm_title.split() if len(w) >= 3]
    if not words:
        return False
    page_words = set(norm_page.split())
    return sum(w in page_words for w in words) / len(words) >= TITLE_WORD_COVERAGE


class Checker:
    def __init__(self, event_schema: dict, now: datetime):
        self.schema_validator = Draft202012Validator(
            event_schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
        self.now = now
        self.seen: set[tuple[str, str]] = set()

    def check(self, c: Candidate, *, source_id: str, listing_url: str, tz, default_category,
              extracted_at: str, page: PreparedPage | None = None) -> Verdict:
        def reject(reason: str) -> Verdict:
            return Verdict(False, None, [reason], list(c.warnings), c)

        title = clean_text(c.title, single_line=True) or ""
        if c.cancelled:
            return reject("cancelled by the publisher")
        if len(title) < 3:
            return reject(f"title missing or too short: {title!r}")
        if len(title) > 300:
            return reject("title longer than 300 characters; probably not a title")
        if NOT_AN_EVENT.search(title):
            return reject(f"not an event: a closure or a deadline ({title!r})")
        if not c.start:
            return reject("no start time")

        if c.method == "llm" and page is not None:
            if not title_on_page(title, page.text):
                return reject(f"title not found in the page text (possible hallucination): {title!r}")
            on_page = {canonical_url(u) for u in page.urls}
            for attr in ("url", "rsvp_url", "image_url"):
                value = getattr(c, attr)
                if value and canonical_url(value) not in on_page:
                    c.warnings.append(f"{attr} {value!r} is not a link on the page; dropped")
                    setattr(c, attr, None)

        try:
            record = to_event(c, source_id=source_id, listing_url=listing_url, tz=tz,
                              default_category=default_category, extracted_at=extracted_at)
        except ValueError as exc:
            return reject(f"unreadable time (start={c.start!r}, end={c.end!r}): {exc}")

        start = datetime.fromisoformat(record["start_time"])
        end = datetime.fromisoformat(record["end_time"]) if record.get("end_time") else None
        # An all-day event with no end runs to the end of its day, not to its 00:00 start.
        last = end or (start + timedelta(days=1) if "all-day" in record["tags"] else start)
        if last < self.now - timedelta(days=config.PAST_DAYS):
            return reject(f"already over ({record.get('end_time') or record['start_time']})")
        if start > self.now + timedelta(days=MAX_FUTURE_DAYS):
            return reject(f"starts implausibly far ahead ({record['start_time']}); likely a misread year")
        if end and end - start > timedelta(days=LONG_EVENT_DAYS):
            c.warnings.append(f"runs {(end - start).days} days; may be a season, not an event")
            record["confidence"] = round(max(0.1, record["confidence"] - 0.1), 2)

        errors = [
            f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
            for e in self.schema_validator.iter_errors(record)
        ]
        if errors:
            return reject("fails event.schema.json: " + "; ".join(errors))

        key = (record["source_id"], record["external_id"])
        if key in self.seen:
            return reject(f"duplicate of an earlier record in this run: {key[1]}")
        self.seen.add(key)
        return Verdict(True, record, [], list(c.warnings), c)
