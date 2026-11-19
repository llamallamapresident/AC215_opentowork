"""The classifier (app/enrich.py) against a fake gateway, the keyword store, and the admin routes for both."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import db, enrich, keywords, main, taxonomy

# --- a fake llm-service -------------------------------------------------------------

def fake_gateway(answer, *, mode="proxy", status=200):
    """An httpx client whose transport plays llm-service. `answer(event_id) -> result dict`.
    Returns (client, calls): every chat body the client sent."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "mode": mode})
        body = json.loads(request.content)
        calls.append(body)
        if status != 200:
            return httpx.Response(status, json={"detail": "the fake refused"})
        prompt = body["messages"][-1]["content"]
        ids = [int(m) for m in re.findall(r"^### id (\d+)$", prompt, re.M)]
        results = [r for r in (answer(i) for i in ids) if r is not None]
        return httpx.Response(200, json={
            "id": "chatcmpl-fake", "object": "chat.completion", "model": "fake-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps({"results": results})},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }, headers={"X-Yardbird-Retries": "0"})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def arts_answer(event_id):
    return {
        "id": event_id, "primary_category": "arts", "secondary_category": "social",
        "subcategories": ["film-screening", "party-mixer", "career-fair"],      # career-fair: wrong parent
        "general_tags": ["food-provided", "no-such-tag"],
        "keywords": ["Documentary Film", "harvard", "documentary-film", "Film Festival", "2026", "The Brattle"],
        "confidence": 0.9,
    }


# --- fixtures ------------------------------------------------------------------------

def make_event(**overrides) -> dict:
    start = datetime.now(timezone.utc) + timedelta(days=3)
    event = {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        "title": "Documentary night",
        "description": "A screening followed by a reception.",
        "category": "career",
        "start_time": start.isoformat(timespec="seconds"),
        "end_time": (start + timedelta(hours=2)).isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": ["free", "info-session"],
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
        for key in keys:
            conn.execute("DELETE FROM events WHERE source_id = %s AND external_id = %s", key)
        # Keywords only the tests created. Harmless if a real run shares one.
        conn.execute("DELETE FROM keywords WHERE usage_count = 0 AND slug LIKE 'documentary-%%' "
                     "OR slug IN ('film-festival', 'brattle', 'ml', 'machine-learning', 'test-kw')")


@pytest.fixture
def admin(client):
    email = f"admin-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    with db.connect() as conn:
        conn.execute("UPDATE users SET role = 'admin' WHERE email = %s", (email,))
    return {"Authorization": f"Bearer {token}"}


def card(client, auth, event_id):
    cards = client.get("/feed", headers=auth).json()["events"]
    return next((c for c in cards if c["id"] == event_id), None)


def enrichment(event_id):
    with db.connect() as conn:
        return conn.execute("SELECT enriched_at, enriched_hash, enriched_model FROM events WHERE id = %s",
                            (event_id,)).fetchone()


def run(conn_client, **kwargs):
    client, _ = conn_client
    with db.connect() as conn:
        return enrich.run(conn, client, **kwargs)


# --- pure pieces ------------------------------------------------------------------------

@pytest.mark.parametrize("raw, slug", [
    ("Machine Learning", "machine-learning"),
    ("machine-learning", "machine-learning"),
    ("The Kempner Institute", "kempner-institute"),
    ("AI & Society", "ai-and-society"),
    ("Café Culture", "cafe-culture"),
    ("Harvard", None),
    ("2026", None),
    ("x", None),
    ("", None),
    (None, None),
    ("free", None),
    ("a" * 60, "a" * 40),
])
def test_normalize_keyword(raw, slug):
    assert keywords.normalize(raw) == slug


def test_response_schema_enums_come_from_the_taxonomy():
    with db.connect() as conn:
        vocab = db.list_tags(conn)
    schema = enrich.response_schema(vocab)
    item = schema["properties"]["results"]["items"]["properties"]
    assert set(item["primary_category"]["enum"]) == {"career", "academic", "social", "arts", "wellness", "community", "other"}
    assert "none" in item["secondary_category"]["enum"]
    assert {"film-screening", "career-fair"} <= set(item["subcategories"]["items"]["enum"])
    general = set(item["general_tags"]["items"]["enum"])
    assert "food-provided" in general and "virtual" in general
    assert not general & {"evening", "morning", "afternoon", "weekend", "all-day", "multi-day"}, \
        "rule-only tags are never asked of the model"


def test_the_content_hash_sees_what_the_model_sees_and_nothing_else():
    """The hash keys on the vocabulary the prompt shows the model, not on the taxonomy's
    version: version 2 added two rule tags (morning, afternoon) and must not
    re-classify a single event, while a changed rule for a tag the model assigns must."""
    vocab = taxonomy.flatten(taxonomy.load())
    key = enrich.vocabulary_key(vocab)
    without_rule_tags = [t for t in vocab if t.get("assigned_by") != "rule"]
    assert enrich.vocabulary_key(without_rule_tags) == key
    relabelled = [{**t, "label": t["label"].upper()} for t in vocab]
    assert enrich.vocabulary_key(relabelled) == key, "labels are not shown to the model"
    reruled = [{**t, "description": t["description"] + " Also brunch."} if t["slug"] == "food-provided" else t
               for t in vocab]
    assert enrich.vocabulary_key(reruled) != key
    # A vocabulary unchanged since version 1 keys as the 1 every stored hash was made with,
    # so the hashes stored before this change (and the answer cache's keys) still match.
    row = {"source_id": "harvard_seas", "title": "Robots", "description": "x", "location_name": None, "tags": ["b", "a"]}
    legacy = hashlib.sha256(json.dumps([enrich.PROMPT_VERSION, 1, "harvard_seas", "Robots", "x", None, ["a", "b"]],
                                       ensure_ascii=False).encode("utf-8")).hexdigest()[:32]
    assert enrich.content_hash(row, 1) == legacy
    assert enrich.content_hash(row, "0123456789abcdef") != legacy


def test_prompt_carries_the_vocabulary_rules_and_the_events():
    with db.connect() as conn:
        vocab = db.list_tags(conn)
    row = {"id": 42, "source_id": "harvard_seas", "title": "Robots in the wild", "description": "x" * 2000,
           "location_name": None, "start_time": datetime.now(timezone.utc), "tags": ["free"]}
    messages = enrich.build_messages(vocab, [row], ["consulting", "ai"])
    prompt = messages[-1]["content"]
    assert "### id 42" in prompt and "title: Robots in the wild" in prompt and "where: not stated" in prompt
    assert "- career-fair: Career fairs" in prompt and "- food-provided:" in prompt
    assert "- evening:" not in prompt and "- morning:" not in prompt and "- afternoon:" not in prompt
    assert "consulting, ai" in prompt
    assert "..." in prompt and len(prompt) < 2000 + 6000, "long descriptions are cut"


def test_interpret_refuses_what_the_schema_cannot():
    with db.connect() as conn:
        known = db.tag_index(conn)
    decision = enrich.interpret(arts_answer(1), known, resolve=lambda slugs: {s: s for s in slugs})
    assert decision.categories == ["arts", "social"]
    assert decision.subcategories == ["film-screening", "party-mixer"]
    assert decision.general == ["food-provided"]
    assert decision.keywords == ["documentary-film", "film-festival", "brattle"]
    assert any("career-fair" in d for d in decision.dropped) and any("no-such-tag" in d for d in decision.dropped)
    assert any("'harvard'" in d for d in decision.dropped) and any("'2026'" in d for d in decision.dropped)

    nonsense = enrich.interpret({"id": 1, "primary_category": "sports", "secondary_category": "arts",
                                 "subcategories": ["lecture"], "keywords": [], "confidence": "high"},
                                known, resolve=lambda s: {})
    assert nonsense.primary == "other" and nonsense.secondary == "arts" and nonsense.subcategories == []
    assert nonsense.confidence == 0.5


# --- a run against the fake gateway --------------------------------------------------------

def test_stub_mode_runs_the_rules_and_never_calls_the_model(client, auth, ingest):
    (event_id,) = ingest(make_event())
    with db.connect() as conn:
        conn.execute("DELETE FROM event_tags WHERE event_id = %s", (event_id,))
    gateway = fake_gateway(arts_answer, mode="stub")
    summary = run(gateway)
    assert summary["mode"] == "stub" and summary["calls"] == 0 and summary["rules_backfilled"] >= 1
    assert gateway[1] == []
    assert card(client, auth, event_id)["categories"] == ["career"], "the rules ran"
    assert enrichment(event_id)["enriched_at"] is None


def test_unreachable_gateway_is_rules_only(client, ingest):
    def handler(request):
        raise httpx.ConnectError("refused")
    dead = httpx.Client(transport=httpx.MockTransport(handler))
    with db.connect() as conn:
        summary = enrich.run(conn, dead)
    assert summary["mode"] is None and "unreachable" in summary["note"]


def test_classifier_writes_topics_keywords_and_hash_then_skips_unchanged(client, auth, admin, ingest):
    event = make_event()
    (event_id,) = ingest(event)
    assert card(client, auth, event_id)["category"] == "career", "rules first"

    # Always scoped to this event: the suite runs against a shared dev database.
    gateway = fake_gateway(arts_answer)
    summary = run(gateway, event_ids=[event_id])
    assert summary["pending"] == 1 and summary["classified"] == 1 and summary["calls"] == 1
    assert summary["model"] == "fake-model"
    sent = gateway[1][0]
    assert sent["response_format"]["type"] == "json_schema"
    assert "arts" in sent["response_format"]["json_schema"]["schema"]["properties"]["results"]["items"]["properties"]["primary_category"]["enum"]
    assert sent["temperature"] == 0

    c = card(client, auth, event_id)
    assert c["category"] == "arts" and c["categories"] == ["arts", "social"]
    # Cards list tags in taxonomy order, not in the model's order.
    assert set(c["subcategories"]) == {"film-screening", "party-mixer"}
    assert "food-provided" in c["general_tags"] and "free" in c["general_tags"], "rule logistics stay"
    assert "info-session" not in c["subcategories"], "the model owns subcategories now"
    assert c["keywords"] == ["brattle", "documentary-film", "film-festival"]
    row = enrichment(event_id)
    assert row["enriched_at"] is not None and row["enriched_model"] == "fake-model" and row["enriched_hash"]
    with db.connect() as conn:
        kw = keywords.get(conn, "documentary-film")
        assert kw["usage_count"] >= 1 and kw["banned"] is False
        assert conn.execute("SELECT 1 FROM event_keywords WHERE event_id = %s AND keyword_slug = 'documentary-film'",
                            (event_id,)).fetchone()

    # Nothing changed: the next run makes no call for it.
    summary = run(gateway, event_ids=[event_id])
    assert summary["considered"] == 1 and summary["pending"] == 0 and summary["calls"] == 0

    # A re-scrape reruns the rules but the model's topics hold, and the hash still matches.
    ingest(event)
    assert card(client, auth, event_id)["category"] == "arts"
    assert run(gateway, event_ids=[event_id])["pending"] == 0

    # An admin changes the title: the hash differs, so it is pending again.
    client.put(f"/admin/events/{event_id}/overrides", json={"title": "Documentary night, retitled"}, headers=admin)
    summary = run(gateway, event_ids=[event_id])
    assert summary["pending"] == 1 and summary["calls"] == 1

    # force always calls.
    summary = run(gateway, force=True, event_ids=[event_id])
    assert summary["calls"] == 1 and summary["classified"] == 1


def test_admin_tag_overrides_survive_reclassification(client, auth, admin, ingest):
    (event_id,) = ingest(make_event())
    gateway = fake_gateway(arts_answer)
    run(gateway, event_ids=[event_id])
    client.put(f"/admin/events/{event_id}/tags", json={
        "categories": ["arts"], "subcategories": ["film-screening"], "general_tags": ["free"],
    }, headers=admin)
    run(gateway, event_ids=[event_id])
    c = card(client, auth, event_id)
    assert c["categories"] == ["arts"] and c["subcategories"] == ["film-screening"]
    assert "food-provided" not in c["general_tags"]


def test_failed_batch_writes_nothing_and_is_counted(client, ingest):
    (event_id,) = ingest(make_event())
    summary = run(fake_gateway(arts_answer, status=502), event_ids=[event_id])
    assert summary["failed_batches"] == 1 and summary["classified"] == 0 and summary["calls"] == 0
    assert enrichment(event_id)["enriched_at"] is None


def test_missing_result_and_dry_run_write_nothing(client, ingest):
    (event_id,) = ingest(make_event())
    summary = run(fake_gateway(lambda i: None), event_ids=[event_id])
    assert summary["calls"] == 1 and summary["classified"] == 0
    summary = run(fake_gateway(arts_answer), event_ids=[event_id], dry_run=True)
    assert summary["calls"] == 1 and summary["classified"] == 0
    assert enrichment(event_id)["enriched_at"] is None


# --- the keyword store ------------------------------------------------------------------------

def test_merge_moves_links_and_aliases_future_mentions(client, auth, ingest):
    # Two titles: the ranked feed shows one card per title and start time (ranking.distinct_rows).
    a, b = ingest(make_event(), make_event(title="Documentary night 2"))
    with db.connect() as conn:
        keywords.link(conn, a, ["ml"])
        keywords.link(conn, b, ["machine-learning"])
        keywords.merge(conn, "ml", "machine-learning")
        assert keywords.get(conn, "machine-learning")["usage_count"] == 2
        assert keywords.get(conn, "ml")["merged_into"] == "machine-learning"
        assert keywords.resolve(conn, ["ml", "machine-learning", "new-one"]) == {
            "ml": "machine-learning", "machine-learning": "machine-learning", "new-one": "new-one"}
        keywords.set_banned(conn, "machine-learning", True)
        assert keywords.resolve(conn, ["ml"]) == {"ml": None}
    assert card(client, auth, a)["keywords"] == [] and card(client, auth, b)["keywords"] == []


def test_admin_keyword_routes(client, auth, admin, ingest):
    a, b = ingest(make_event(), make_event())
    with db.connect() as conn:
        keywords.link(conn, a, ["ml", "test-kw"])
        keywords.link(conn, b, ["machine-learning"])

    assert client.get("/admin/keywords", headers=auth).status_code == 403
    listed = {k["slug"]: k for k in client.get("/admin/keywords", params={"q": "m"}, headers=admin).json()}
    assert listed["ml"]["usage_count"] == 1 and "banned" in listed["ml"]

    merged = client.post("/admin/keywords/ml/merge", json={"into": "machine-learning"}, headers=admin).json()
    assert merged["slug"] == "machine-learning" and merged["usage_count"] == 2
    assert client.post("/admin/keywords/ml/merge", json={"into": "ml"}, headers=admin).status_code == 422
    assert client.post("/admin/keywords/nope/merge", json={"into": "ml"}, headers=admin).status_code == 404
    assert "ml" not in {k["slug"] for k in client.get("/admin/keywords", headers=admin).json()}
    assert "ml" in {k["slug"] for k in client.get("/admin/keywords", params={"include_retired": True}, headers=admin).json()}

    banned = client.patch("/admin/keywords/test-kw", json={"banned": True}, headers=admin).json()
    assert banned["banned"] is True and banned["usage_count"] == 0
    assert card(client, auth, a)["keywords"] == ["machine-learning"]
    assert client.patch("/admin/keywords/nope", json={"banned": True}, headers=admin).status_code == 404


def test_admin_retag_uses_the_gateway_and_reports_its_mode(client, auth, admin, ingest, monkeypatch):
    (event_id,) = ingest(make_event())

    monkeypatch.setattr(main, "llm_client", lambda: fake_gateway(arts_answer, mode="stub")[0])
    response = client.post(f"/admin/events/{event_id}/retag", headers=admin)
    assert response.status_code == 503 and "stub" in response.json()["detail"]

    monkeypatch.setattr(main, "llm_client", lambda: fake_gateway(arts_answer, status=502)[0])
    assert client.post(f"/admin/events/{event_id}/retag", headers=admin).status_code == 502

    monkeypatch.setattr(main, "llm_client", lambda: fake_gateway(arts_answer)[0])
    body = client.post(f"/admin/events/{event_id}/retag", headers=admin).json()
    assert body["category"] == "arts" and body["enriched_model"] == "fake-model" and body["enriched_at"]
    assert body["keywords"] == ["brattle", "documentary-film", "film-festival"]
    assert client.post(f"/admin/events/{event_id}/retag", headers=auth).status_code == 403
    assert client.post("/admin/events/999999999/retag", headers=admin).status_code == 404


def test_a_wiped_database_is_retagged_from_the_answer_cache(client, auth, ingest, tmp_path, monkeypatch):
    """With ENRICH_CACHE_DIR set, an event the model already classified is
    classified again from disk, no call, when its hash no longer matches (a fresh
    database, here: the stored hash cleared). force and dry runs still call."""
    monkeypatch.setattr(enrich, "ENRICH_CACHE_DIR", str(tmp_path))
    (event_id,) = ingest(make_event())
    gateway = fake_gateway(arts_answer)
    first = run(gateway, event_ids=[event_id])
    assert first["calls"] == 1 and first["cache_hits"] == 0
    assert any(tmp_path.rglob("*.json"))

    with db.connect() as conn:   # as if the database had been wiped and the event re-ingested
        conn.execute("UPDATE events SET enriched_hash = NULL WHERE id = %s", (event_id,))
        conn.execute("DELETE FROM event_tags WHERE event_id = %s AND set_by = 'llm'", (event_id,))
    refusing = fake_gateway(arts_answer, status=502)
    again = run(refusing, event_ids=[event_id])
    assert again["calls"] == 0 and again["cache_hits"] == 1 and again["classified"] == 1
    assert refusing[1] == []                                  # the model was never asked
    c = card(client, auth, event_id)
    assert c["category"] == "arts" and c["keywords"] == ["brattle", "documentary-film", "film-festival"]
    assert enrichment(event_id)["enriched_model"] == "fake-model"

    assert run(gateway, force=True, event_ids=[event_id])["calls"] == 1
