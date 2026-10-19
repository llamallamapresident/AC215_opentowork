"""Turning one event into the text chunks that get embedded (app/rag.py).

Pure functions, no database: tests run them on dicts, and the eval can too.

Why chunk at all. Most event records are a title, a time, a place and a
paragraph, which is one chunk. Some sources paste a whole programme into the
description (a conference schedule, a multi-week series), and one vector for
three thousand words answers nothing well. So long descriptions are cut into
windows of about CHUNK_CHARS characters on paragraph and sentence boundaries,
with a little overlap so a sentence split at a boundary is still whole in one
of them.

Every chunk starts with the same header: the title, when, where and the
tags. A question like "anything on Friday evening about AI?" then matches a
chunk by its date and topic even when the matching paragraph itself names
neither. The header is short, so repeating it costs little.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import tagging

# Bump when the text shown to the embedding model changes shape, so every
# event is re-embedded. Part of the content hash.
CHUNK_VERSION = 1
# About 250 tokens of English: a paragraph or two.
CHUNK_CHARS = 1000
# Carried over from the end of one window to the start of the next.
CHUNK_OVERLAP = 120
# A last piece shorter than this is folded into the chunk before it rather
# than embedded on its own.
MIN_TAIL = 200
MAX_CHUNKS_PER_EVENT = 12

_PARAGRAPH = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def event_header(row: dict) -> str:
    """Title, when, where, tags: what every chunk of the event opens with."""
    start = tagging._as_datetime(row["start_time"]).astimezone(tagging.LOCAL_TZ)
    when = start.strftime("%A %B %d, %Y at %I:%M %p").replace(" 0", " ")
    end = row.get("end_time")
    if end:
        end_dt = tagging._as_datetime(end).astimezone(tagging.LOCAL_TZ)
        when += " to " + (end_dt.strftime("%I:%M %p") if end_dt.date() == start.date()
                          else end_dt.strftime("%A %B %d, %Y at %I:%M %p")).replace(" 0", " ")
    where = row.get("location_name") or ("Online" if "virtual" in (row.get("tags") or []) else "location not stated")
    if row.get("location_address"):
        where += f", {row['location_address']}"
    labels = list(row.get("topic_slugs") or []) + [t for t in (row.get("tags") or []) if t not in (row.get("topic_slugs") or [])]
    lines = [
        f"Event: {row['title']}",
        f"When: {when}",
        f"Where: {where}",
    ]
    if row.get("category"):
        lines.append(f"Category: {row['category']}")
    if labels:
        lines.append(f"Tags: {', '.join(labels)}")
    if row.get("source_id"):
        lines.append(f"Source: {row['source_id'].replace('_', ' ')}")
    return "\n".join(lines)


def split_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Windows of about `size` characters, cut at paragraph ends, then sentence
    ends, then spaces, with `overlap` characters repeated between neighbours."""
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]

    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start:end]
            cut = _last_boundary(window, size // 2)
            if cut:
                end = start + cut
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)

    # A short tail says little on its own; let the previous chunk carry it.
    if len(pieces) > 1 and len(pieces[-1]) < MIN_TAIL:
        pieces[-2] = (pieces[-2] + " " + pieces[-1]).strip()
        pieces.pop()
    return pieces[:MAX_CHUNKS_PER_EVENT]


def _last_boundary(window: str, not_before: int) -> int | None:
    """Where to cut `window`: the last paragraph break, else sentence end, else
    space, as long as it leaves at least `not_before` characters."""
    for pattern in (_PARAGRAPH, _SENTENCE_END):
        matches = [m for m in pattern.finditer(window) if m.start() >= not_before]
        if matches:
            return matches[-1].end()
    space = window.rfind(" ", not_before)
    return space + 1 if space > 0 else None


def chunk_event(row: dict) -> list[str]:
    """The texts to embed for one event: the header on its own when there is
    no description, else the header above each window of the description."""
    header = event_header(row)
    pieces = split_text(row.get("description") or "")
    if not pieces:
        return [header]
    return [f"{header}\n\n{piece}" for piece in pieces]


def content_hash(row: dict) -> str:
    """Everything chunk_event reads, hashed. Equal hash means nothing to re-embed."""
    basis = json.dumps(
        [CHUNK_VERSION, CHUNK_CHARS, CHUNK_OVERLAP, row["title"], row.get("description"),
         _iso(row["start_time"]), _iso(row.get("end_time")), row.get("location_name"),
         row.get("location_address"), row.get("category"), row.get("source_id"),
         sorted(row.get("tags") or []), list(row.get("topic_slugs") or [])],
        ensure_ascii=False, default=str,
    )
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32]


def _iso(value) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value
