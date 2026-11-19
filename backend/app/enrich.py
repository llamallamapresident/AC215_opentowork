"""The classifier: topic tags and keywords from the model, for events whose text changed.

    python -m app.enrich                 upcoming visible events whose content changed since last time
    python -m app.enrich --all           past events too
    python -m app.enrich --force         re-classify even when nothing changed
    python -m app.enrich --event-id 12   one event (implies --force)
    python -m app.enrich --limit 50      at most this many events this run
    python -m app.enrich --dry-run       build the prompts and call the model, write nothing

Runs after the extractor (compose: the `enricher` one-shot; k8s: the enricher
CronJob) and behind POST /admin/events/{id}/retag.

What one run does:

1. Rule tags for any event that has none yet (tagging.backfill), so the cheap
   part is never missing.
2. Asks llm-service whether it is in stub mode. If so, stops here: stub
   answers are the first enum value for every field, which would make every
   event a career fair.
3. For each pending event, in batches of BATCH_SIZE: one chat completion with
   a JSON schema whose enums are the taxonomy, so the gateway rejects any
   invented topic. Code then checks what the schema cannot: subcategory
   parents, keyword cleanup, the blocklist, aliases. An event is pending when
   the hash of what the model would be shown differs from the hash stored at
   its last classification, so an unchanged event costs nothing.
4. Writes: the model's category and subcategory rows replace the rules'
   (set_by 'llm'); general tags are added, rule rows stay; keywords go
   through the keyword store; the hash is stored. One commit per batch, so a
   crash never makes a paid batch run again.

With ENRICH_CACHE_DIR set (compose: a host folder that survives `docker
compose down -v`), each event's answer is also kept on disk, keyed by its
content hash and the chat model. A pending event whose answer is already
there is classified from it with no model call, so a wiped database is
re-tagged for free. The cache is per event, not per batch, because a batch's
prompt also lists the most-used keywords, which change as the run goes, so
whole requests rarely repeat. --force and --dry-run ask the model regardless.

Admin overrides (event_tag_overrides) are never touched; they apply on top.
No retries here: the gateway owns them, and a 502 is final for that batch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Callable

import httpx

from . import db, keywords, llm, tagging, taxonomy

log = logging.getLogger("yardbird.enrich")

# Bump when the prompt or the interpretation changes in a way that should
# re-classify everything. Part of the content hash.
PROMPT_VERSION = 1
BATCH_SIZE = int(os.environ.get("ENRICH_BATCH_SIZE", "10"))
DESCRIPTION_CHARS = 800
EXISTING_KEYWORDS_SHOWN = 300
MIN_KEYWORDS, MAX_KEYWORDS = 3, 8
MAX_SUBCATEGORIES = 3
NO_SECONDARY = "none"

SYSTEM_PROMPT = (
    "You classify campus event listings for a student-facing events app. "
    "You choose tags only from the vocabulary you are given, you add short topical keywords, "
    "and you never invent facts about an event."
)

USER_PROMPT = """Classify each event below.

Use only the slugs in this vocabulary. Each description is the rule for when the tag applies.

{vocabulary}

Rules:
- primary_category: the one category that best matches the event's main purpose. Use "other" only when nothing fits.
- secondary_category: a second category only when the event clearly serves two purposes (a networking night is career and social). Otherwise "{no_secondary}".
- subcategories: one to {max_subcategories} slugs, each listed under the primary or secondary category. Choose the most specific that apply.
- general_tags: only the general slugs whose rule the event text clearly meets. Do not guess; a missing tag is better than a wrong one.
- keywords: {min_keywords} to {max_keywords} short lowercase noun phrases naming the topic, field, speaker, or organization, such as "machine learning", "consulting", "climate policy". Reuse an existing keyword when one fits. Never repeat a category or tag slug as a keyword.
- confidence: 0 to 1, how sure you are of primary_category and subcategories.
- Return exactly one result per event, carrying the event's id.

Existing keywords, reuse when they fit: {existing}

Events:
{events}"""


# -- the prompt ---------------------------------------------------------------

def llm_general(vocab: list[dict]) -> list[dict]:
    """General tags the model may assign: those the file marks llm or either, never rule."""
    return [r for r in vocab if r["kind"] == "general" and r.get("assigned_by") in ("llm", "either")]


def vocabulary_text(vocab: list[dict]) -> str:
    lines = ["Categories, each with its subcategories:"]
    for cat in (r for r in vocab if r["kind"] == "category"):
        lines.append(f"- {cat['slug']}: {cat['description']}")
        for sub in (r for r in vocab if r["kind"] == "subcategory" and r["parent_slug"] == cat["slug"]):
            lines.append(f"    - {sub['slug']}: {sub['description']}")
    lines.append("General tags (add only when the text says so):")
    lines += [f"- {g['slug']}: {g['description']}" for g in llm_general(vocab)]
    return "\n".join(lines)


def event_text(row: dict) -> str:
    start = tagging._as_datetime(row["start_time"]).astimezone(tagging.LOCAL_TZ)
    description = (row.get("description") or "").strip()
    if len(description) > DESCRIPTION_CHARS:
        description = description[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + " ..."
    return "\n".join([
        f"### id {row['id']}",
        f"source: {row['source_id']}",
        f"title: {row['title']}",
        f"when: {start.strftime('%A %Y-%m-%d %H:%M')}",
        f"where: {row.get('location_name') or 'not stated'}",
        f"hints from the source: {', '.join(row.get('tags') or []) or 'none'}",
        f"description: {description or 'none'}",
    ])


def build_messages(vocab: list[dict], batch: list[dict], existing_keywords: list[str]) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT.format(
            vocabulary=vocabulary_text(vocab),
            no_secondary=NO_SECONDARY,
            max_subcategories=MAX_SUBCATEGORIES,
            min_keywords=MIN_KEYWORDS,
            max_keywords=MAX_KEYWORDS,
            existing=", ".join(existing_keywords) or "none yet",
            events="\n\n".join(event_text(row) for row in batch),
        )},
    ]


def response_schema(vocab: list[dict]) -> dict:
    """Enums straight from the taxonomy, so the gateway rejects an invented slug.

    Deliberately no minItems/maxItems/maxLength: those would fail the whole
    batch at the gateway for one long keyword, and code trims them anyway.
    """
    categories = [r["slug"] for r in vocab if r["kind"] == "category"]
    subcategories = [r["slug"] for r in vocab if r["kind"] == "subcategory"]
    general = [r["slug"] for r in llm_general(vocab)]
    item = {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "primary_category": {"type": "string", "enum": categories},
            "secondary_category": {"type": "string", "enum": categories + [NO_SECONDARY]},
            "subcategories": {"type": "array", "items": {"type": "string", "enum": subcategories}},
            "general_tags": {"type": "array", "items": {"type": "string", "enum": general}},
            "keywords": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["id", "primary_category", "secondary_category", "subcategories",
                     "general_tags", "keywords", "confidence"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"results": {"type": "array", "items": item}},
        "required": ["results"],
        "additionalProperties": False,
    }


# -- reading the answer -----------------------------------------------------------

@dataclass
class Decision:
    primary: str
    secondary: str | None
    subcategories: list[str]
    general: list[str]
    keywords: list[str]
    confidence: float
    dropped: list[str] = field(default_factory=list)   # what the model said that code refused

    @property
    def categories(self) -> list[str]:
        return [self.primary] + ([self.secondary] if self.secondary else [])

    def describe(self) -> str:
        return (f"{'/'.join(self.categories)} {self.subcategories} general={self.general} "
                f"keywords={self.keywords} confidence={self.confidence:.2f}")


Resolver = Callable[[list[str]], dict[str, str | None]]


def interpret(item: dict, known: dict[str, dict], resolve: Resolver) -> Decision:
    """One result from the model -> what will be stored, after the checks the schema cannot do.

    `resolve` maps normalized keyword slugs to the slug to store (aliases,
    merges) or None (banned): keywords.resolve bound to a connection in the
    app, identity in the eval.
    """
    dropped: list[str] = []

    def is_kind(slug, kind) -> bool:
        return isinstance(slug, str) and slug in known and known[slug]["kind"] == kind

    primary = item.get("primary_category")
    if not is_kind(primary, "category"):
        dropped.append(f"primary {primary!r}")
        primary = "other"

    secondary = item.get("secondary_category")
    if secondary in (None, NO_SECONDARY, primary):
        secondary = None
    elif not is_kind(secondary, "category"):
        dropped.append(f"secondary {secondary!r}")
        secondary = None
    categories = [primary] + ([secondary] if secondary else [])

    subcategories: list[str] = []
    for slug in item.get("subcategories") or []:
        if is_kind(slug, "subcategory") and known[slug]["parent_slug"] in categories:
            if slug not in subcategories:
                subcategories.append(slug)
        else:
            dropped.append(f"subcategory {slug!r}")
    subcategories = subcategories[:MAX_SUBCATEGORIES]

    general: list[str] = []
    for slug in item.get("general_tags") or []:
        if is_kind(slug, "general"):
            if slug not in general:
                general.append(slug)
        else:
            dropped.append(f"general {slug!r}")

    candidates: list[str] = []
    for raw in item.get("keywords") or []:
        slug = keywords.normalize(raw)
        if slug is None or slug in known:
            dropped.append(f"keyword {raw!r}")
        elif slug not in candidates:
            candidates.append(slug)
    resolved = resolve(candidates)
    kept: list[str] = []
    for slug in candidates:
        target = resolved.get(slug)
        if target is None:
            dropped.append(f"keyword {slug!r} (banned)")
        elif target not in kept:
            kept.append(target)
    kept = kept[:MAX_KEYWORDS]

    try:
        confidence = min(1.0, max(0.0, float(item.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5

    return Decision(primary, secondary, subcategories, general, kept, confidence, dropped)


# -- storing it ---------------------------------------------------------------------

# sha256 of vocabulary_text() for the vocabulary of taxonomy version 1. Before the
# vocabulary itself went into the content hash, the taxonomy's version number stood in
# its place: 1, for every hash stored then. A vocabulary that has not changed since keys
# as that same 1 (vocabulary_key), so those hashes, and the answer cache's keys made from
# them, stay valid; version 2 only added rule tags the model never sees.
LEGACY_VOCABULARY_SHA256 = "05c6df68306acc69ca7717b0434a4c0233e060c57ddc679d6f45a4371edb5929"


def vocabulary_key(vocab: list[dict]) -> int | str:
    """What the content hash knows of the vocabulary: the text the prompt shows the
    model (vocabulary_text), digested. Editing a tag the model may assign, or its rule,
    re-classifies every event; what the model never sees does not: a rule-only tag, a
    label, a display group, the taxonomy's version number."""
    digest = hashlib.sha256(vocabulary_text(vocab).encode("utf-8")).hexdigest()
    return 1 if digest == LEGACY_VOCABULARY_SHA256 else digest[:16]


def content_hash(row: dict, vocabulary: int | str) -> str:
    """What the model is shown, hashed: the event's text and the vocabulary's key
    (vocabulary_key). Equal hash means nothing to re-classify."""
    basis = json.dumps(
        [PROMPT_VERSION, vocabulary, row["source_id"], row["title"], row.get("description"),
         row.get("location_name"), sorted(row.get("tags") or [])],
        ensure_ascii=False,
    )
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:32]


def write_decision(conn, event_id: int, decision: Decision, *, model: str, digest: str) -> None:
    # The model owns category and subcategory from now on: its rows replace
    # whatever the rules put there. General rule tags stay (DO NOTHING below).
    conn.execute(
        "DELETE FROM event_tags WHERE event_id = %s AND (set_by = 'llm' OR tag_slug IN "
        "(SELECT slug FROM tags WHERE kind IN ('category', 'subcategory')))",
        (event_id,),
    )
    rows = [(event_id, slug, "llm", i == 0, decision.confidence) for i, slug in enumerate(decision.categories)]
    rows += [(event_id, slug, "llm", False, decision.confidence) for slug in decision.subcategories]
    rows += [(event_id, slug, "llm", False, None) for slug in decision.general]
    conn.cursor().executemany(
        "INSERT INTO event_tags (event_id, tag_slug, set_by, is_primary, confidence) VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (event_id, tag_slug) DO NOTHING",
        rows,
    )
    keywords.link(conn, event_id, decision.keywords, confidence=decision.confidence)
    conn.execute(
        "UPDATE events SET enriched_at = now(), enriched_hash = %s, enriched_model = %s WHERE id = %s",
        (digest, model, event_id),
    )


# -- a run --------------------------------------------------------------------------

CANDIDATES_SQL = f"""
SELECT e.id, e.source_id, e.title, e.description, e.location_name, e.start_time, e.end_time, e.tags,
       raw.enriched_hash
FROM events_effective e
JOIN events raw ON raw.id = e.id
WHERE (%(ids)s::int[] IS NOT NULL OR (NOT e.hidden AND e.duplicate_of IS NULL))
  AND (%(include_past)s::boolean OR {db.UPCOMING})
  AND (%(ids)s::int[] IS NULL OR e.id = ANY(%(ids)s::int[]))
ORDER BY e.start_time, e.id
"""


# The per-event answer cache (see the module docstring). Unset: every pending event asks the model.
ENRICH_CACHE_DIR = os.environ.get("ENRICH_CACHE_DIR") or None


def _answer_key(row: dict, vocabulary: int | str, model: str) -> str:
    return hashlib.sha256(f"{content_hash(row, vocabulary)}|{model}".encode("utf-8")).hexdigest()


def _answer_path(key: str) -> str:
    return os.path.join(ENRICH_CACHE_DIR, key[:2], f"{key}.json")


def cached_answer(key: str) -> dict | None:
    """{'model', 'item'} for an event the model already classified, or None."""
    if not ENRICH_CACHE_DIR:
        return None
    try:
        with open(_answer_path(key), encoding="utf-8") as fh:
            hit = json.load(fh)
    except (OSError, ValueError):
        return None
    return hit if isinstance(hit, dict) and isinstance(hit.get("item"), dict) else None


def store_answer(key: str, item: dict, model: str) -> None:
    """Keep one event's answer (without its database id, which a fresh database
    reassigns). Written to a temporary name and renamed; a failure only logs."""
    if not ENRICH_CACHE_DIR:
        return
    path = _answer_path(key)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"model": model, "item": {k: v for k, v in item.items() if k != "id"}}, fh)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("could not cache the answer for %s: %s", key[:12], exc)


def new_summary() -> dict:
    return {"mode": None, "note": None, "rules_backfilled": 0, "considered": 0, "pending": 0,
            "classified": 0, "cache_hits": 0, "calls": 0, "failed_batches": 0, "prompt_tokens": 0,
            "completion_tokens": 0, "gateway_retries": 0, "model": None,
            # Which code and data this run used (docs/data-versioning.md): the vocabulary
            # key is what the content hash holds of the taxonomy (vocabulary_key).
            "prompt_version": PROMPT_VERSION, "taxonomy_version": None, "vocabulary": None,
            "git_commit": os.environ.get("GIT_COMMIT") or None}


def run(conn, client: httpx.Client, *, limit: int | None = None, force: bool = False,
        event_ids: list[int] | None = None, include_past: bool = False, dry_run: bool = False) -> dict:
    """One enrichment pass. Commits per batch. Returns a summary dict for the log."""
    summary = new_summary()
    known = db.tag_index(conn)
    summary["rules_backfilled"] = tagging.backfill(conn, known)
    conn.commit()

    health = llm.gateway_health(client)
    mode = (health or {}).get("mode")
    summary["mode"] = mode
    if mode is None:
        summary["note"] = f"llm-service at {llm.LLM_BASE_URL} is unreachable; rules only"
        log.warning(summary["note"])
        return summary
    if mode == "stub":
        summary["note"] = ("llm-service is in stub mode; rules only. Stub answers are the first enum "
                           "value for every field and must never reach the feed")
        log.warning(summary["note"])
        return summary

    vocab = db.list_tags(conn)
    vocabulary = vocabulary_key(vocab)
    summary["taxonomy_version"] = int(taxonomy.load()["version"])
    summary["vocabulary"] = vocabulary
    rows = conn.execute(CANDIDATES_SQL, {"ids": event_ids or None, "include_past": include_past}).fetchall()
    pending = [r for r in rows if force or content_hash(r, vocabulary) != r["enriched_hash"]]
    if limit is not None:
        pending = pending[:limit]
    summary.update(considered=len(rows), pending=len(pending))
    if not pending:
        return summary

    schema = response_schema(vocab)

    def resolve(slugs: list[str]) -> dict[str, str | None]:
        return keywords.resolve(conn, slugs)

    # Answers the model already gave for exactly this text and model: no call.
    cache_model = llm.LLM_MODEL or (health or {}).get("chat_model") or "default"
    use_cache = bool(ENRICH_CACHE_DIR) and not dry_run
    if use_cache and not force:
        remaining = []
        for row in pending:
            hit = cached_answer(_answer_key(row, vocabulary, cache_model))
            if hit is None:
                remaining.append(row)
                continue
            decision = interpret({**hit["item"], "id": row["id"]}, known, resolve)
            write_decision(conn, row["id"], decision, model=str(hit.get("model") or cache_model),
                           digest=content_hash(row, vocabulary))
            summary["classified"] += 1
            summary["cache_hits"] += 1
        conn.commit()
        pending = remaining

    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start:start + BATCH_SIZE]
        # Refreshed per batch so later batches can reuse keywords earlier ones created.
        messages = build_messages(vocab, batch, keywords.top(conn, EXISTING_KEYWORDS_SHOWN))
        try:
            parsed, usage, model, retries = llm.chat_json(
                client, messages, schema_name="EventClassification", schema=schema)
        except llm.LLMError as exc:
            summary["failed_batches"] += 1
            log.error("batch of %d (ids %s to %s) failed, moving on: %s",
                      len(batch), batch[0]["id"], batch[-1]["id"], exc)
            continue
        summary["calls"] += 1
        summary["model"] = model
        summary["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        summary["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        summary["gateway_retries"] += retries

        by_id: dict[int, dict] = {}
        for item in parsed.get("results") or []:
            if isinstance(item, dict):
                try:
                    by_id[int(item.get("id"))] = item
                except (TypeError, ValueError):
                    pass
        for row in batch:
            item = by_id.get(row["id"])
            if item is None:
                log.warning("event %s: no result in the model's answer", row["id"])
                continue
            decision = interpret(item, known, resolve)
            if decision.dropped:
                log.info("event %s: refused %s", row["id"], "; ".join(decision.dropped))
            if dry_run:
                log.info("event %s %r -> %s", row["id"], row["title"][:60], decision.describe())
                continue
            write_decision(conn, row["id"], decision, model=model, digest=content_hash(row, vocabulary))
            if use_cache:
                store_answer(_answer_key(row, vocabulary, cache_model), item, model)
            summary["classified"] += 1
        conn.commit()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="past events too, not only upcoming ones")
    parser.add_argument("--force", action="store_true", help="re-classify even when nothing changed")
    parser.add_argument("--event-id", type=int, action="append", default=[], help="one event; repeatable")
    parser.add_argument("--limit", type=int, default=None, help="at most this many events this run")
    parser.add_argument("--dry-run", action="store_true", help="call the model, write nothing")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[enrich] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    with db.connect() as conn, httpx.Client() as client:
        # Naming an event means "do this one now", so it implies --force.
        summary = run(conn, client, limit=args.limit, force=args.force or bool(args.event_id),
                      event_ids=args.event_id or None, include_past=args.all, dry_run=args.dry_run)
    print(json.dumps(summary, indent=2))
    # Non-zero only when every model call failed, so one bad batch does not fail a scheduled run.
    nothing_worked = summary["failed_batches"] and not summary["calls"]
    return 1 if nothing_worked else 0


if __name__ == "__main__":
    sys.exit(main())
