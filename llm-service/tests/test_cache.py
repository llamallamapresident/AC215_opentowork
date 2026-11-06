"""The local response cache (cache.py): a request the model already answered is
replayed from disk, no call made; anything new still goes upstream. Proxy mode
with the upstream monkeypatched, as in test_gateway.py: no key, no network."""
import json

from test_gateway import JSON_REQUEST, _usage, build_client

PROXY = dict(UPSTREAM_BASE_URL="https://example.com/v1beta", UPSTREAM_API_KEY="k")
GOOD = json.dumps({"ticket_id": "abc", "severity": "low", "opened_at": "2026-10-12T09:00:00+00:00"})


def counting_chat(monkeypatch, main, reply=GOOD):
    calls = []

    def chat(*args, **kwargs):
        calls.append(kwargs.get("temperature"))
        return reply, _usage()

    monkeypatch.setattr(main.upstream, "chat", chat)
    return calls


def test_a_repeated_chat_request_is_replayed_without_a_call(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, **PROXY)
    calls = counting_chat(monkeypatch, main)

    first = client.post("/v1/chat/completions", json=JSON_REQUEST)
    second = client.post("/v1/chat/completions", json=JSON_REQUEST)

    assert first.status_code == second.status_code == 200
    assert len(calls) == 1
    assert first.headers["X-Yardbird-Cache"] == "miss" and second.headers["X-Yardbird-Cache"] == "hit"
    assert second.json()["choices"][0]["message"]["content"] == GOOD
    assert second.json()["usage"]["total_tokens"] == 0        # a replay costs nothing
    health = client.get("/health").json()
    assert health["cache"] == "on" and health["cache_hits"] == 1


def test_a_different_request_is_a_different_entry(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, **PROXY)
    calls = counting_chat(monkeypatch, main)
    client.post("/v1/chat/completions", json=JSON_REQUEST)
    client.post("/v1/chat/completions", json={**JSON_REQUEST, "temperature": 0.7})
    client.post("/v1/chat/completions", json={**JSON_REQUEST, "model": "another-model"})
    assert len(calls) == 3


def test_an_invalid_answer_is_never_stored(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, **PROXY)
    calls = counting_chat(monkeypatch, main, reply="{}")       # fails the schema, twice
    assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 502
    assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 502
    assert len(calls) == 4                                      # asked again, not replayed


def test_the_cache_survives_a_restart(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, **PROXY)
    counting_chat(monkeypatch, main)
    client.post("/v1/chat/completions", json=JSON_REQUEST)
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, **PROXY)  # a new process
    calls = counting_chat(monkeypatch, main)
    assert client.post("/v1/chat/completions", json=JSON_REQUEST).headers["X-Yardbird-Cache"] == "hit"
    assert calls == []


def test_embeddings_only_send_the_texts_not_seen_before(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, EMBEDDING_DIM=4, **PROXY)
    sent = []

    def embed(inputs, **kwargs):
        sent.append(list(inputs))
        return [[float(len(t)), 1.0, 0.0, 0.0] for t in inputs], {"prompt_tokens": 0, "total_tokens": 0}

    monkeypatch.setattr(main.upstream, "embed", embed)
    first = client.post("/v1/embeddings", json={"input": ["a", "bb"]})
    second = client.post("/v1/embeddings", json={"input": ["bb", "ccc", "a"]})
    third = client.post("/v1/embeddings", json={"input": ["ccc"]})

    assert sent == [["a", "bb"], ["ccc"]]
    assert [first.headers["X-Yardbird-Cache"], second.headers["X-Yardbird-Cache"],
            third.headers["X-Yardbird-Cache"]] == ["miss", "partial", "hit"]
    by_text = {t: d["embedding"] for t, d in zip(["bb", "ccc", "a"], second.json()["data"])}
    assert by_text["a"] == first.json()["data"][0]["embedding"]   # replayed in the right order
    assert by_text["bb"] == first.json()["data"][1]["embedding"]


def test_off_by_default_and_never_in_stub_mode(monkeypatch, tmp_path):
    client, main = build_client(monkeypatch, **PROXY)
    calls = counting_chat(monkeypatch, main)
    client.post("/v1/chat/completions", json=JSON_REQUEST)
    response = client.post("/v1/chat/completions", json=JSON_REQUEST)
    assert len(calls) == 2 and "X-Yardbird-Cache" not in response.headers
    assert client.get("/health").json()["cache"] == "off"

    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path)    # stub mode
    client.post("/v1/chat/completions", json=JSON_REQUEST)
    client.post("/v1/embeddings", json={"input": ["a"]})
    assert not any(tmp_path.rglob("*.json"))


def test_cache_hits_do_not_use_up_the_rate_limit(monkeypatch, tmp_path):
    """The limit guards spend; a replayed answer spends nothing. With a limit of 2,
    a burst of hits still goes through, and a new request still gets its slot."""
    client, main = build_client(monkeypatch, LLM_CACHE_DIR=tmp_path, RATE_LIMIT_PER_MIN=2,
                                EMBEDDING_DIM=4, **PROXY)
    calls = counting_chat(monkeypatch, main)
    monkeypatch.setattr(main.upstream, "embed",
                        lambda inputs, **k: ([[1.0, 0.0, 0.0, 0.0] for _ in inputs], {}))
    assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 200
    for _ in range(5):
        assert client.post("/v1/chat/completions", json=JSON_REQUEST).status_code == 200
    assert client.post("/v1/embeddings", json={"input": ["a"]}).status_code == 200
    for _ in range(5):
        assert client.post("/v1/embeddings", json={"input": ["a"]}).status_code == 200
    assert len(calls) == 1
    # Two slots spent on real calls; the next new request is over the limit.
    assert client.post("/v1/embeddings", json={"input": ["new"]}).status_code == 429
