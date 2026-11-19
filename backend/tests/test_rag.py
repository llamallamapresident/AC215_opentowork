"""The RAG pipeline (app/chunking.py, app/rag.py), against a fake gateway.

The fake embeds text as a normalised bag of words hashed into 768 dimensions,
so cosine similarity is real: a question that shares words with one event's
chunk lands nearest to that chunk. That is enough to test the flow end to end
(chunk, embed, store, retrieve, answer) without a model or a key. POST /ask is
the assistant now (tests/test_assistant.py); retrieve_among() below is its
question channel.
"""
import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import chunking, db, llm, rag

DIM = 768


# --- a fake llm-service ---------------------------------------------------------------

# Each word its own dimension, in the order words are first seen. Hashed slots let a
# header word that changes with the clock (a minute, a weekday) collide with a question's
# word now and then, which made "the only similar event" assertions flaky.
SLOTS: dict[str, int] = {}


def bag_of_words_vector(text: str) -> list[float]:
    vector = [0.0] * DIM
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vector[SLOTS.setdefault(word, len(SLOTS) % DIM)] += 1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def fake_gateway(*, mode="proxy", embed_status=200, chat_status=200, cite="first"):
    """An httpx client whose transport plays llm-service. `cite`: which of the ids in
    the prompt the fake answer cites ("first", "none"). Returns (client, calls)."""
    calls = {"embeddings": [], "chat": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "mode": mode})
        body = json.loads(request.content)
        if path.endswith("/embeddings"):
            calls["embeddings"].append(body)
            if embed_status != 200:
                return httpx.Response(embed_status, json={"detail": "the fake refused"})
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            return httpx.Response(200, json={
                "object": "list", "model": "fake-embedding",
                "data": [{"object": "embedding", "index": i, "embedding": bag_of_words_vector(t)}
                         for i, t in enumerate(inputs)],
                "usage": {"prompt_tokens": 10 * len(inputs), "total_tokens": 10 * len(inputs)},
            })
        calls["chat"].append(body)
        if chat_status != 200:
            return httpx.Response(chat_status, json={"detail": "the fake refused"})
        prompt = body["messages"][-1]["content"]
        ids = [int(m) for m in re.findall(r"^### id (\d+)$", prompt, re.M)]
        cited = ids[:1] if cite == "first" and ids else []
        content = json.dumps({"answer": f"Try event {cited[0]}." if cited else "Nothing fits.", "event_ids": cited})
        return httpx.Response(200, json={
            "id": "chatcmpl-fake", "object": "chat.completion", "model": "fake-chat",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }, headers={"X-Yardbird-Retries": "0"})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


# --- fixtures -----------------------------------------------------------------------------

def make_event(**overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=3)
    event = {
        "source_id": "test_source",
        "external_id": f"rag-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Documentary night",
        "description": "A screening followed by a reception.",
        "category": "academic",
        "start_time": start.isoformat(timespec="seconds"),
        "end_time": (start + timedelta(hours=2)).isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": ["free"],
    }
    event.update(overrides)
    return event


@pytest.fixture
def ingest(client):
    keys = []

    def _ingest(*events):
        assert client.post("/api/v1/events/ingest", json=list(events)).status_code == 200
        ids = []
        with db.connect() as conn:
            for e in events:
                keys.append((e["source_id"], e["external_id"]))
                ids.append(conn.execute("SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                                        (e["source_id"], e["external_id"])).fetchone()["id"])
        return ids

    yield _ingest
    with db.connect() as conn:
        # ON DELETE CASCADE takes the chunks with the events.
        for key in keys:
            conn.execute("DELETE FROM events WHERE source_id = %s AND external_id = %s", key)


@pytest.fixture
def clean_index():
    """Only this test's events in the index, so nearest-neighbour results are predictable."""
    with db.connect() as conn:
        conn.execute("DELETE FROM event_chunks")
        conn.execute("UPDATE events SET embedded_hash = NULL, embedded_at = NULL")
    yield


def chunks_of(event_id):
    with db.connect() as conn:
        return conn.execute("SELECT chunk_index, content, embedding_model FROM event_chunks WHERE event_id = %s "
                            "ORDER BY chunk_index", (event_id,)).fetchall()


def embed(gateway, ids, **kwargs):
    """One embedding run over just these events, so whatever else the shared database
    holds (a scraped feed, other tests' rows) never changes the counts."""
    client, _ = gateway
    with db.connect() as conn:
        return rag.run(conn, client, event_ids=ids, **kwargs)


# --- chunking, no database ------------------------------------------------------------------

def test_short_description_is_one_chunk_with_the_header():
    row = {"id": 1, "source_id": "harvard_seas", "title": "Robots in the wild", "description": "A short talk.",
           "start_time": datetime(2026, 11, 3, 18, 0, tzinfo=timezone.utc), "end_time": None,
           "location_name": "Pierce Hall", "location_address": None, "category": "academic",
           "tags": ["free"], "topic_slugs": ["academic", "seminar-colloquium"]}
    chunks = chunking.chunk_event(row)
    assert len(chunks) == 1
    assert chunks[0].startswith("Event: Robots in the wild\nWhen: Tuesday November 3, 2026 at 1:00 PM")
    assert "Where: Pierce Hall" in chunks[0] and "Tags: academic, seminar-colloquium, free" in chunks[0]
    assert chunks[0].endswith("A short talk.")


def test_no_description_embeds_the_header_alone():
    row = {"id": 1, "source_id": "x", "title": "T", "description": None, "start_time": datetime.now(timezone.utc),
           "tags": ["virtual"]}
    (chunk,) = chunking.chunk_event(row)
    assert "Where: Online" in chunk and "\n\n" not in chunk


def test_long_description_is_split_with_overlap():
    sentences = [f"Sentence number {i} says something about topic {i % 7}." for i in range(120)]
    text = " ".join(sentences)
    pieces = chunking.split_text(text)
    assert len(pieces) > 1
    assert all(len(p) <= chunking.CHUNK_CHARS + 1 for p in pieces)
    assert all(p.endswith(".") for p in pieces), "cut at sentence ends"
    # Overlap: the start of each piece is already in the one before it.
    for earlier, later in zip(pieces, pieces[1:]):
        assert later[:40] in earlier
    assert len(pieces[-1]) >= chunking.MIN_TAIL
    # Every sentence is in at least one piece.
    assert all(any(s in p for p in pieces) for s in sentences)
    row = {"id": 1, "source_id": "x", "title": "Long", "description": text, "start_time": datetime.now(timezone.utc)}
    chunks = chunking.chunk_event(row)
    assert len(chunks) == len(pieces) and all(c.startswith("Event: Long\n") for c in chunks)


def test_content_hash_tracks_what_the_model_sees():
    row = {"id": 1, "source_id": "x", "title": "T", "description": "d", "start_time": datetime.now(timezone.utc),
           "tags": ["a"]}
    same = chunking.content_hash(row)
    assert chunking.content_hash({**row, "tags": ["a"]}) == same
    assert chunking.content_hash({**row, "description": "changed"}) != same
    assert chunking.content_hash({**row, "topic_slugs": ["arts"]}) != same


def test_vector_literal_is_pgvector_text():
    assert rag.vector_literal([0.5, -1.0, 2]) == "[0.5,-1.0,2.0]"


# --- the embedding run ------------------------------------------------------------------------

def test_stub_mode_writes_nothing(ingest, clean_index):
    (event_id,) = ingest(make_event())
    gateway = fake_gateway(mode="stub")
    summary = embed(gateway, [event_id], allow_stub=False)
    assert summary["mode"] == "stub" and summary["calls"] == 0 and summary["embedded_events"] == 0
    assert gateway[1]["embeddings"] == [] and chunks_of(event_id) == []


def test_unreachable_gateway_writes_nothing(ingest, clean_index):
    (event_id,) = ingest(make_event())

    def handler(request):
        raise httpx.ConnectError("refused")
    dead = httpx.Client(transport=httpx.MockTransport(handler))
    with db.connect() as conn:
        summary = rag.run(conn, dead)
    assert summary["mode"] is None and "unreachable" in summary["note"]
    assert chunks_of(event_id) == []


def test_run_embeds_changed_events_only(ingest, clean_index):
    long_text = " ".join(f"Paragraph {i} of the programme covers topic {i}." for i in range(80))
    a, b = ingest(make_event(title="Short one"), make_event(title="Long one", description=long_text))
    gateway = fake_gateway()

    first = embed(gateway, [a, b])
    assert first["mode"] == "proxy" and first["pending"] == 2 and first["embedded_events"] == 2
    assert first["model"] == "fake-embedding" and first["calls"] >= 1
    assert len(chunks_of(a)) == 1
    assert len(chunks_of(b)) > 1 and first["chunks"] == 1 + len(chunks_of(b))
    assert all(c["embedding_model"] == "fake-embedding" for c in chunks_of(b))
    with db.connect() as conn:
        row = conn.execute("SELECT embedded_hash, embedded_at FROM events WHERE id = %s", (a,)).fetchone()
    assert row["embedded_hash"] and row["embedded_at"]

    # Nothing changed: no call, nothing rewritten.
    sent_before = len(gateway[1]["embeddings"])
    second = embed(gateway, [a, b])
    assert second["pending"] == 0 and second["calls"] == 0 and len(gateway[1]["embeddings"]) == sent_before

    # The text changed: only that event is redone.
    changed = make_event(title="Short one", description="Now about robotics and pizza.")
    changed["external_id"] = None
    with db.connect() as conn:
        external_id = conn.execute("SELECT external_id FROM events WHERE id = %s", (a,)).fetchone()["external_id"]
    changed["external_id"] = external_id
    ingest(changed)
    third = embed(gateway, [a, b])
    assert third["pending"] == 1 and third["embedded_events"] == 1
    assert "robotics and pizza" in chunks_of(a)[0]["content"]

    # --force redoes everything; --dry-run calls the model but writes nothing.
    assert embed(gateway, [a, b], force=True)["embedded_events"] == 2
    before = chunks_of(b)
    dry = embed(gateway, [a, b], force=True, dry_run=True)
    assert dry["calls"] >= 1 and dry["embedded_events"] == 0 and chunks_of(b) == before


def test_failed_embedding_batch_is_skipped_not_retried(ingest, clean_index):
    (event_id,) = ingest(make_event())
    gateway = fake_gateway(embed_status=502)
    summary = embed(gateway, [event_id])
    assert summary["failed_batches"] == 1 and summary["embedded_events"] == 0
    assert len(gateway[1]["embeddings"]) == 1, "no retry on a 502"
    assert chunks_of(event_id) == []


def test_prune_drops_hidden_and_past_events(ingest, clean_index):
    past_start = datetime.now(timezone.utc) - timedelta(days=rag.PRUNE_DAYS + 5)
    visible, hidden, past = ingest(
        make_event(title="Visible"),
        make_event(title="Hidden"),
        make_event(title="Past", start_time=past_start.isoformat(timespec="seconds"),
                   end_time=(past_start + timedelta(hours=1)).isoformat(timespec="seconds")),
    )
    gateway = fake_gateway()
    embed(gateway, [visible, hidden, past], include_past=True)
    assert all(chunks_of(i) for i in (visible, hidden, past))
    with db.connect() as conn:
        db.set_event_hidden(conn, hidden, True)
    # Naming an event means "do it anyway", so only the visible one is named here;
    # the prune at the start of the run is what the test is about.
    summary = embed(gateway, [visible])
    assert summary["pruned"] == 2
    assert chunks_of(visible) and not chunks_of(hidden) and not chunks_of(past)


# --- retrieval and the one-shot answer -------------------------------------------------------------

def test_retrieval_finds_the_event_that_shares_the_words(ingest, clean_index):
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    gateway = fake_gateway()
    embed(gateway, [film, robots])
    client, calls = gateway
    question = "robotics workshop with free pizza"
    with db.connect() as conn:
        rows, usage, model = rag.retrieve_for(conn, client, None, question, mode="vector")
    assert [r["id"] for r in rows][:2] == [robots, film]
    assert rows[0]["score"] > rows[1]["score"]
    assert "Robotics workshop" in rows[0]["matched_chunk"]
    assert model == "fake-embedding" and usage["prompt_tokens"] == 10
    text, cited, _, chat_model, retries = rag.generate(client, question, rows)
    assert cited == [robots] and text == f"Try event {robots}." and chat_model == "fake-chat" and retries == 0
    prompt = calls["chat"][-1]["messages"][-1]["content"]
    assert f"### id {robots}" in prompt and f"### id {film}" in prompt and question in prompt
    assert calls["chat"][-1]["response_format"]["json_schema"]["schema"] == rag.ANSWER_SCHEMA


# --- full-text search and hybrid -------------------------------------------------------------

def test_search_vector_is_generated_from_the_chunk(ingest, clean_index):
    (event_id,) = ingest(make_event(title="Quantum computing seminar", description="Qubits and error correction."))
    embed(fake_gateway(), [event_id])
    with db.connect() as conn:
        row = conn.execute("SELECT search_vector::text AS v FROM event_chunks WHERE event_id = %s",
                           (event_id,)).fetchone()
    assert "'quantum'" in row["v"] and "'qubit'" in row["v"], "stemmed English lexemes"
    assert "'quantum':2A" in row["v"] or ":2A" in row["v"], "the title line is weighted A"


def test_fts_matches_any_telling_word_without_a_model_call(ingest, clean_index):
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    embed(fake_gateway(), [film, robots])
    client, calls = fake_gateway()
    with db.connect() as conn:
        # Most of these words appear nowhere; one that does is enough (OR, not AND).
        rows, usage, model = rag.retrieve_for(conn, client, None, "any hands-on robotics thing next week?", mode="fts")
    assert [r["id"] for r in rows] == [robots]
    assert calls["embeddings"] == [], "full-text search embeds nothing"
    assert usage == {} and model is None


def test_fts_query_drops_filler_and_stop_words():
    with db.connect() as conn:
        query = rag.fts_query(conn, "Are there any upcoming Harvard events about climate policy next week?")
    assert "'climat'" in query and "'polici'" in query
    for dropped in ("harvard", "event", "upcom", "next", "week", "there", "any"):
        assert f"'{dropped}'" not in query


def test_fts_drops_words_most_chunks_share(ingest, clean_index, monkeypatch):
    ids = ingest(*[make_event(title=f"Lecture {i}", description=f"Lecture number {i} on volcanoes.")
                   for i in range(3)], make_event(title="Ceramics", description="Pottery for beginners."))
    embed(fake_gateway(), ids)
    monkeypatch.setattr(rag, "FTS_MIN_CHUNKS_FOR_SHARE", 1)
    with db.connect() as conn:
        # "volcano" is in three of four chunks: over the share, so it no longer counts.
        assert "'volcano'" not in (rag.fts_query(conn, "volcano pottery") or "")
        assert [r["id"] for r in rag.retrieve_fts(conn, None, "volcano pottery")] == [ids[3]]


def test_fts_ranks_a_title_match_above_a_passing_mention(ingest, clean_index):
    mention, titled = ingest(
        make_event(title="Department social", description="Snacks, games, and a short chat about origami."),
        make_event(title="Origami workshop", description="Fold paper cranes with the art club."),
    )
    embed(fake_gateway(), [mention, titled])
    with db.connect() as conn:
        rows = rag.retrieve_fts(conn, None, "origami")
    assert [r["id"] for r in rows] == [titled, mention]


def test_the_command_line_says_when_nothing_matches_without_calling_chat(ingest, clean_index, capsys):
    (event_id,) = ingest(make_event())
    embed(fake_gateway(), [event_id])
    client, calls = fake_gateway()
    with db.connect() as conn:
        assert rag._print_ask(conn, client, "underwater basket weaving", "fts") == 0
    out = capsys.readouterr().out
    assert "retrieved 0 event(s) by fts" in out and rag.NOTHING_MATCHED in out and calls["chat"] == []


def test_the_command_line_retrieves_by_the_mode_it_was_given(ingest, clean_index, capsys):
    """It once overwrote the retrieval mode with the gateway's ("proxy")."""
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    embed(fake_gateway(), [film, robots])
    client, calls = fake_gateway()
    with db.connect() as conn:
        assert rag._print_ask(conn, client, "robotics", "fts") == 0
    out = capsys.readouterr().out
    assert "full-text query: 'robot'" in out and "by fts (ts_rank" in out and calls["embeddings"] == []
    assert f"cited: [{robots}]" in out


def test_vector_falls_back_to_fts_when_the_question_cannot_be_embedded(ingest, clean_index):
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    embed(fake_gateway(), [film, robots])
    client, calls = fake_gateway(embed_status=429)
    with db.connect() as conn:
        rows, usage, model = rag.retrieve_for(conn, client, None, "robotics", mode="vector")
    assert [r["id"] for r in rows] == [robots], "still found, by full-text search"
    assert model is None and len(calls["embeddings"]) == 1, "no retry here"


def test_daily_copies_of_one_event_come_back_once_as_the_soonest(ingest, clean_index):
    soon = datetime.now(timezone.utc) + timedelta(days=1)
    copies = [make_event(title="Rubies", description="Gemstones from the mineral collection.",
                         start_time=(soon + timedelta(days=d)).isoformat(timespec="seconds"),
                         end_time=(soon + timedelta(days=d, hours=8)).isoformat(timespec="seconds"))
              for d in (2, 0, 1)]
    ids = ingest(*copies, make_event(title="Mineral walk", description="Gemstones and rocks outdoors."))
    embed(fake_gateway(), ids)
    client, _ = fake_gateway()
    for mode in ("vector", "fts"):
        with db.connect() as conn:
            rows, _, _ = rag.retrieve_for(conn, client, None, "gemstones", mode=mode)
        titles = [r["title"] for r in rows]
        assert titles.count("Rubies") == 1 and "Mineral walk" in titles, mode
        assert next(r["id"] for r in rows if r["title"] == "Rubies") == ids[1], "the soonest copy"


def test_fuse_rewards_events_both_lists_like():
    a, b, c = ({"id": i, "score": 0.0, "matched_chunk": f"chunk {i}"} for i in (1, 2, 3))
    # b is second on both lists; a and c are each first on one list only.
    fused = rag.fuse([a, b], [c, b], top_events=3)
    assert [r["id"] for r in fused] == [2, 1, 3]
    assert fused[0]["score"] == pytest.approx(2 / (rag.RRF_K + 2))
    # A lighter second list: its first place no longer beats the first list's.
    weighted = rag.fuse([a, b], [c, b], weights=[1.0, 0.5], top_events=3)
    assert [r["id"] for r in weighted] == [2, 1, 3] and weighted[1]["score"] > weighted[2]["score"]


def test_hybrid_finds_what_either_side_finds(ingest, clean_index):
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    embed(fake_gateway(), [film, robots])
    client, calls = fake_gateway()
    with db.connect() as conn:
        rows, _, _ = rag.retrieve_for(conn, client, None, "robotics workshop", mode="hybrid")
    assert [r["id"] for r in rows][0] == robots
    assert len(calls["embeddings"]) == 1, "hybrid embeds the question once"


def test_the_command_line_says_when_the_index_is_empty(clean_index, capsys):
    client, calls = fake_gateway()
    with db.connect() as conn:
        assert rag.index_is_empty(conn)
        assert rag._print_ask(conn, client, "anything?", "vector") == 0
    assert rag.NOTHING_INDEXED in capsys.readouterr().out and calls["chat"] == []


# --- retrieval among chosen events: the assistant's question channel -------------------------------

def test_retrieval_among_events_ranks_only_those_events(ingest, clean_index, monkeypatch):
    film, robots, robot_film = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; robotics club."),
        make_event(title="Robot film festival", description="Films about robotics."),
    )
    embed(fake_gateway(), [film, robots, robot_film])
    client, calls = fake_gateway()
    monkeypatch.setattr(rag, "MATCH_QUANTILE", 0.0)  # the floor has its own test below
    with db.connect() as conn:
        rows, how = rag.retrieve_among(conn, client, "robotics workshop", [film, robot_film], mode="vector")
        assert how == "vector" and [r["id"] for r in rows] == [robot_film], "the workshop was not among them"
        assert "Robot film festival" in rows[0]["content"] and rows[0]["score"] > 0
        assert rag.retrieve_among(conn, client, "robotics", [], mode="vector") == ([], "none")
        assert rag.retrieve_among(conn, client, "   ", [film], mode="vector") == ([], "none")
    assert [e["input"] for e in calls["embeddings"]] == [["robotics workshop"]]


def test_only_events_closer_than_most_count_as_matching(ingest, clean_index, monkeypatch):
    ids = ingest(make_event(title="Robotics workshop", description="robotics robotics robotics"),
                 make_event(title="Robotics and dance", description="An evening of movement."),
                 *[make_event(title=f"Pottery {i}", description="Clay, wheels and glaze.") for i in range(5)])
    embed(fake_gateway(), ids)
    client, _ = fake_gateway()
    with db.connect() as conn:
        found, _ = rag.retrieve_among(conn, client, "robotics", ids, mode="vector")
        # Of seven, the 0.85 quantile lies between the second-closest and the closest.
        assert [r["id"] for r in found] == [ids[0]], "only the best of seven clears the 0.85 quantile"
        everything, _ = rag.retrieve_among(conn, client, "robotics", ids, mode="vector", top=10)
        monkeypatch.setattr(rag, "MATCH_QUANTILE", 0.0)
        similar, _ = rag.retrieve_among(conn, client, "robotics", ids, mode="vector")
    assert everything == found
    assert [r["id"] for r in similar] == ids[:2], "with no floor, every event similar at all; none of the pottery"


def test_retrieval_among_events_falls_back_to_words(ingest, clean_index):
    film, robots = ingest(
        make_event(title="Documentary night", description="A screening followed by a reception."),
        make_event(title="Robotics workshop", description="Build a robot arm; free pizza afterwards."),
    )
    embed(fake_gateway(), [film, robots])
    client, calls = fake_gateway(embed_status=502)
    with db.connect() as conn:
        rows, how = rag.retrieve_among(conn, client, "robotics", [film, robots], mode="vector", timeout=2)
        assert how == "fts" and [r["id"] for r in rows] == [robots]
        assert rag.retrieve_among(conn, client, "robotics", [film], mode="fts") == ([], "fts")
        hybrid, how = rag.retrieve_among(conn, fake_gateway()[0], "robotics workshop", [film, robots], mode="hybrid")
    assert how == "hybrid" and hybrid[0]["id"] == robots
    assert len(calls["embeddings"]) == 1, "the failed embedding is not retried"


def test_chunk_body_drops_the_repeated_header():
    row = {"id": 1, "source_id": "x", "title": "T", "description": "The talk itself.", "start_time": datetime.now(timezone.utc)}
    (chunk,) = chunking.chunk_event(row)
    assert rag.chunk_body(chunk) == "The talk itself."
    assert rag.chunk_body(chunking.event_header(row)) == ""


def test_embed_client_checks_the_dimension():
    def handler(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 10}], "model": "m"})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(llm.LLMError, match="dimension 10"):
        llm.embed(client, ["x"])
