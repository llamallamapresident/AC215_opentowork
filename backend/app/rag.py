"""RAG for POST /ask: embed event chunks after ingest, retrieve by similarity, answer from them.

    python -m app.rag                 embed upcoming, visible events whose text changed since last time
    python -m app.rag --all           past events too
    python -m app.rag --force         re-embed even when nothing changed
    python -m app.rag --event-id 12   one event (implies --force)
    python -m app.rag --limit 50      at most this many events this run
    python -m app.rag --dry-run       chunk and call the model, write nothing
    python -m app.rag --ask "..."     one retrieval from the shell: prints the chunks it
                                      found, then the model's answer (no user, so no RSVP state)

The embedding half runs after the classifier (compose: the `embedder` one-shot;
k8s: the embedder CronJob). The retrieval half is behind POST /ask (main.py).

What one embedding run does:

1. Asks llm-service whether it is in stub mode. If so, stops: a stub vector is
   a hash of the text, so retrieval over them is random. LLM_ALLOW_STUB=true
   overrides that for development of the flow itself.
2. Drops the chunks of events nobody can see any more (hidden, duplicate, or
   over for more than PRUNE_DAYS), so the index only holds what /ask may return.
3. For each pending event, in groups of EVENTS_PER_COMMIT: cuts its text into
   chunks (chunking.py), asks llm-service for their embeddings EMBED_BATCH
   texts at a time, replaces the event's rows in event_chunks and stores the
   content hash on the event. An event is pending when that hash differs from
   the stored one, so an unchanged event costs nothing. One commit per group.

What /ask does (answer below):

1. Embeds the question with the same model.
2. Finds the TOP_CHUNKS nearest chunks (cosine, HNSW index) among upcoming,
   visible events, keeps the best chunk per event, and takes TOP_EVENTS events.
3. One chat completion with those chunks as the only context and a JSON
   schema: the answer, plus the ids of the events it relied on. The response
   carries those events as EventCards, in the model's order.

No retries here: the gateway owns them, and a 502 is final for that batch.
See docs/decisions/0003-rag.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime

import httpx

from . import chunking, db, llm, tagging

log = logging.getLogger("yardbird.rag")

# Bump when the answer prompt changes in a way worth noting in the eval.
PROMPT_VERSION = 1
# Texts per embeddings call. Gemini accepts up to 100; small batches keep one
# failure cheap.
EMBED_BATCH = int(os.environ.get("EMBED_BATCH_SIZE", "16"))
EVENTS_PER_COMMIT = 20
# Chunks of events this long over are dropped from the index.
PRUNE_DAYS = int(os.environ.get("RAG_PRUNE_DAYS", "30"))
# Retrieval: nearest chunks considered, events handed to the model.
TOP_CHUNKS = int(os.environ.get("RAG_TOP_CHUNKS", "24"))
TOP_EVENTS = int(os.environ.get("RAG_TOP_EVENTS", "6"))
# The gateway's stub mode invents vectors and answers; accept them only when asked to.
ALLOW_STUB = os.environ.get("LLM_ALLOW_STUB", "false").lower() in {"1", "true", "yes"}

SYSTEM_PROMPT = (
    "You are Yardbird's events assistant for students at Harvard. You answer questions "
    "about upcoming campus events using only the event excerpts you are given. You never "
    "invent an event, a date, a place or a speaker. When nothing you were given fits the "
    "question, you say so plainly."
)

USER_PROMPT = """Today is {today} ({timezone}).

Question: {question}

Event excerpts you may use. Each starts with its id.

{events}

Answer in two to five sentences, as a knowledgeable friend would. Name each event you recommend with its day and place, and say briefly why it fits. If none of the excerpts fit the question, say that and recommend nothing. In event_ids, list the ids of the events your answer relies on, best first; leave it empty if none."""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "event_ids": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["answer", "event_ids"],
    "additionalProperties": False,
}

NOTHING_INDEXED = ("No events are in the index yet, so I cannot answer. An admin needs to run "
                   "the embedder (python -m app.rag) after the next extraction.")


# -- the index ------------------------------------------------------------------------

CANDIDATES_SQL = f"""
SELECT e.id, e.source_id, e.source_url, e.title, e.description, e.category,
       e.start_time, e.end_time, e.location_name, e.location_address, e.tags,
       raw.embedded_hash,
       (SELECT array_agg(t.tag_slug ORDER BY t.sort_order)
        FROM event_effective_tags t WHERE t.event_id = e.id) AS topic_slugs
FROM events_effective e
JOIN events raw ON raw.id = e.id
WHERE (%(ids)s::int[] IS NOT NULL OR (NOT e.hidden AND e.duplicate_of IS NULL))
  AND (%(include_past)s::boolean OR {db.UPCOMING})
  AND (%(ids)s::int[] IS NULL OR e.id = ANY(%(ids)s::int[]))
ORDER BY e.start_time, e.id
"""

PRUNE_SQL = """
WITH gone AS (
    DELETE FROM event_chunks c
    USING events e
    WHERE e.id = c.event_id
      AND (e.hidden OR e.duplicate_of IS NOT NULL
           OR COALESCE(e.end_time, e.start_time) < now() - make_interval(days => %(days)s))
    RETURNING c.event_id
)
UPDATE events SET embedded_hash = NULL, embedded_at = NULL
WHERE id IN (SELECT DISTINCT event_id FROM gone)
"""


def vector_literal(vector: list[float]) -> str:
    """pgvector's text form, cast with ::vector in SQL. No extra dependency needed."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def prune(conn) -> int:
    """Drop the chunks of events /ask may no longer return. Returns how many events lost theirs."""
    return conn.execute(PRUNE_SQL, {"days": PRUNE_DAYS}).rowcount


def write_chunks(conn, event_id: int, chunks: list[str], vectors: list[list[float]], *,
                 model: str, digest: str) -> None:
    conn.execute("DELETE FROM event_chunks WHERE event_id = %s", (event_id,))
    conn.cursor().executemany(
        "INSERT INTO event_chunks (event_id, chunk_index, content, content_hash, embedding, embedding_model) "
        "VALUES (%s, %s, %s, %s, %s::vector, %s)",
        [(event_id, i, text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:32], vector_literal(v), model)
         for i, (text, v) in enumerate(zip(chunks, vectors))],
    )
    conn.execute("UPDATE events SET embedded_at = now(), embedded_hash = %s WHERE id = %s", (digest, event_id))


def new_summary() -> dict:
    return {"mode": None, "note": None, "pruned": 0, "considered": 0, "pending": 0, "embedded_events": 0,
            "chunks": 0, "calls": 0, "failed_batches": 0, "prompt_tokens": 0, "model": None,
            "chunk_version": chunking.CHUNK_VERSION, "git_commit": os.environ.get("GIT_COMMIT") or None}


def run(conn, client: httpx.Client, *, limit: int | None = None, force: bool = False,
        event_ids: list[int] | None = None, include_past: bool = False, dry_run: bool = False,
        allow_stub: bool = ALLOW_STUB) -> dict:
    """One embedding pass. Commits per group of events. Returns a summary dict for the log."""
    summary = new_summary()

    mode = llm.gateway_mode(client)
    summary["mode"] = mode
    if mode is None:
        summary["note"] = f"llm-service at {llm.LLM_BASE_URL} is unreachable; nothing embedded"
        log.warning(summary["note"])
        return summary
    if mode == "stub" and not allow_stub:
        summary["note"] = ("llm-service is in stub mode; nothing embedded. Stub vectors are a hash of "
                           "the text, so retrieval over them would be random (LLM_ALLOW_STUB=true overrides)")
        log.warning(summary["note"])
        return summary

    if not dry_run:
        summary["pruned"] = prune(conn)
        conn.commit()

    rows = conn.execute(CANDIDATES_SQL, {"ids": event_ids or None, "include_past": include_past}).fetchall()
    pending = [r for r in rows if force or chunking.content_hash(r) != r["embedded_hash"]]
    if limit is not None:
        pending = pending[:limit]
    summary.update(considered=len(rows), pending=len(pending))
    if not pending:
        return summary

    for start in range(0, len(pending), EVENTS_PER_COMMIT):
        group = pending[start:start + EVENTS_PER_COMMIT]
        owners = [(row, chunking.chunk_event(row)) for row in group]
        texts = [text for _, chunks in owners for text in chunks]

        vectors: list[list[float]] = []
        model = summary["model"] or "unknown"
        failed = False
        for s in range(0, len(texts), EMBED_BATCH):
            try:
                got, usage, model = llm.embed(client, texts[s:s + EMBED_BATCH])
            except llm.LLMError as exc:
                summary["failed_batches"] += 1
                log.error("embedding %d texts (events %s to %s) failed, moving on: %s",
                          len(texts), group[0]["id"], group[-1]["id"], exc)
                failed = True
                break
            vectors.extend(got)
            summary["calls"] += 1
            summary["model"] = model
            summary["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        if failed:
            continue

        position = 0
        for row, chunks in owners:
            own = vectors[position:position + len(chunks)]
            position += len(chunks)
            if dry_run:
                log.info("event %s %r -> %d chunk(s), %d chars", row["id"], row["title"][:60], len(chunks),
                         sum(len(c) for c in chunks))
                continue
            write_chunks(conn, row["id"], chunks, own, model=model, digest=chunking.content_hash(row))
            summary["embedded_events"] += 1
            summary["chunks"] += len(chunks)
        conn.commit()
    return summary


# -- retrieval ----------------------------------------------------------------------------

RETRIEVE_SQL = f"""
WITH hits AS (
    SELECT c.event_id, c.chunk_index, c.content, (c.embedding <=> %(vector)s::vector) AS distance
    FROM event_chunks c
    JOIN events_effective e ON e.id = c.event_id
    WHERE {db.UPCOMING} AND {db.VISIBLE}
    ORDER BY c.embedding <=> %(vector)s::vector
    LIMIT %(top_chunks)s
), best AS (
    SELECT DISTINCT ON (event_id) event_id, chunk_index, content, distance
    FROM hits
    ORDER BY event_id, distance
)
SELECT e.*, COALESCE(r.status, 'none') AS rsvp_status, {db.CARD_TAGS_COLUMNS}, {db.LIKED},
       best.distance, best.chunk_index AS matched_chunk_index, best.content AS matched_chunk
FROM best
JOIN events_effective e ON e.id = best.event_id
LEFT JOIN rsvps r ON r.event_id = e.id AND r.user_id = %(user_id)s
{db.CARD_TAGS_JOIN}
ORDER BY best.distance, e.id
LIMIT %(top_events)s
"""


def retrieve(conn, user_id: int | None, vector: list[float], *, top_chunks: int = TOP_CHUNKS,
             top_events: int = TOP_EVENTS) -> list[dict]:
    """The events whose chunks lie nearest `vector`, nearest first, each row carrying the
    chunk that matched (`matched_chunk`, `distance`) and this user's card fields."""
    # More candidates than the default 40 from the HNSW index, because the
    # upcoming/visible filter is applied after the index returns its nearest.
    conn.execute("SET LOCAL hnsw.ef_search = 100")
    return conn.execute(RETRIEVE_SQL, {
        "vector": vector_literal(vector), "top_chunks": top_chunks, "top_events": top_events,
        "user_id": user_id,
    }).fetchall()


@dataclass
class Answer:
    answer: str
    events: list[dict]                       # the rows the model cited, in its order
    retrieved: list[dict] = field(default_factory=list)   # everything retrieval handed it
    cited_ids: list[int] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    models: dict = field(default_factory=dict)
    gateway_retries: int = 0


def context_text(rows: list[dict]) -> str:
    parts = []
    for row in rows:
        link = f"\nLink: {row['source_url']}" if row.get("source_url") else ""
        parts.append(f"### id {row['id']}\n{row['matched_chunk']}{link}")
    return "\n\n".join(parts)


def build_messages(question: str, rows: list[dict], now: datetime | None = None) -> list[dict]:
    today = (now or datetime.now(tagging.LOCAL_TZ)).astimezone(tagging.LOCAL_TZ)
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_PROMPT.format(
            today=today.strftime("%A, %B %d, %Y").replace(" 0", " "),
            timezone=str(tagging.LOCAL_TZ),
            question=question.strip(),
            events=context_text(rows),
        )},
    ]


def retrieve_for(conn, client: httpx.Client, user_id: int | None, question: str) -> tuple[list[dict], dict, str]:
    """Embed the question and find the nearest events: (rows, embedding usage, embedding model)."""
    (vector,), usage, model = llm.embed(client, [question.strip()])
    return retrieve(conn, user_id, vector), usage, model


def generate(client: httpx.Client, question: str, rows: list[dict]) -> tuple[str, list[int], dict, str, int]:
    """One chat completion over the retrieved rows: (answer, cited ids, usage, model, gateway retries).
    Ids the model names that were not among `rows` are dropped: it cannot cite what it was not shown."""
    parsed, usage, model, retries = llm.chat_json(
        client, build_messages(question, rows), schema_name="AskAnswer", schema=ANSWER_SCHEMA)
    by_id = {row["id"]: row for row in rows}
    cited: list[int] = []
    for raw in parsed.get("event_ids") or []:
        try:
            event_id = int(raw)
        except (TypeError, ValueError):
            continue
        if event_id in by_id and event_id not in cited:
            cited.append(event_id)
    text = str(parsed.get("answer") or "").strip() or "I could not put together an answer from the events I found."
    return text, cited, usage, model, retries


def answer(conn, client: httpx.Client, user_id: int | None, question: str) -> Answer:
    """The whole flow for one question. Raises llm.LLMError when a model call fails."""
    rows, embed_usage, embed_model = retrieve_for(conn, client, user_id, question)
    if not rows:
        log.info("ask %r: nothing indexed", question[:80])
        return Answer(NOTHING_INDEXED, [], usage=embed_usage, models={"embedding": embed_model})

    text, cited, chat_usage, chat_model, retries = generate(client, question, rows)
    by_id = {row["id"]: row for row in rows}
    log.info("ask %r: %d event(s) retrieved (nearest %.3f), cited %s", question[:80], len(rows),
             float(rows[0]["distance"]), cited)
    return Answer(text, [by_id[i] for i in cited], retrieved=rows, cited_ids=cited,
                  usage={"embedding": embed_usage, "chat": chat_usage},
                  models={"embedding": embed_model, "chat": chat_model}, gateway_retries=retries)


# -- command line ----------------------------------------------------------------------------

def _print_ask(conn, client: httpx.Client, question: str) -> int:
    mode = llm.gateway_mode(client)
    if mode is None:
        print(f"llm-service at {llm.LLM_BASE_URL} is unreachable", file=sys.stderr)
        return 1
    if mode == "stub" and not ALLOW_STUB:
        print("llm-service is in stub mode; set UPSTREAM_* on it, or LLM_ALLOW_STUB=true here", file=sys.stderr)
        return 1
    # Retrieval first, and printed before the model is asked: the retrieved context is
    # worth seeing on its own, and it survives a failed or rate-limited chat call.
    rows, embed_usage, embed_model = retrieve_for(conn, client, None, question)
    print(f"question: {question}\n")
    print(f"retrieved {len(rows)} event(s) ({embed_model}, nearest first, cosine distance):")
    for row in rows:
        print(f"  id {row['id']}  distance {float(row['distance']):.3f}  {row['title'][:70]}")
        print("      " + row["matched_chunk"].replace("\n", "\n      ")[:400].rstrip())
    if not rows:
        print(NOTHING_INDEXED)
        return 0
    try:
        text, cited, chat_usage, chat_model, _ = generate(client, question, rows)
    except llm.LLMError as exc:
        print(f"\nanswer: none, the chat call failed and is not retried here: {str(exc)[:300]}")
        return 2
    print(f"\nanswer ({chat_model}):\n{text}")
    titles = ", ".join(f"[{i}] {next(r['title'] for r in rows if r['id'] == i)[:50]}" for i in cited)
    print(f"\ncited: {cited}  {titles}")
    print(f"usage: {json.dumps({'embedding': embed_usage, 'chat': chat_usage})}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="past events too, not only upcoming ones")
    parser.add_argument("--force", action="store_true", help="re-embed even when nothing changed")
    parser.add_argument("--event-id", type=int, action="append", default=[], help="one event; repeatable")
    parser.add_argument("--limit", type=int, default=None, help="at most this many events this run")
    parser.add_argument("--dry-run", action="store_true", help="call the model, write nothing")
    parser.add_argument("--ask", metavar="QUESTION", help="retrieve and answer one question, then exit")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[rag] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    with db.connect() as conn, httpx.Client() as client:
        if args.ask:
            return _print_ask(conn, client, args.ask)
        summary = run(conn, client, limit=args.limit, force=args.force or bool(args.event_id),
                      event_ids=args.event_id or None, include_past=args.all, dry_run=args.dry_run)
    print(json.dumps(summary, indent=2))
    nothing_worked = summary["failed_batches"] and not summary["calls"]
    return 1 if nothing_worked else 0


if __name__ == "__main__":
    sys.exit(main())
