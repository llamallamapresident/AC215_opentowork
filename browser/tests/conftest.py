import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def candidate(url, name="A Place", region="massachusetts", kind="university", language="en"):
    return {"url": url, "name": name, "region": region, "kind": kind,
            "language": language, "why": "lists upcoming talks"}


@pytest.fixture
def gateway():
    """An httpx client playing llm-service: it answers with queued candidate lists
    and records every request body, so a test can read the prompt that was sent."""
    def make(batches):
        sent = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            sent.append(body)
            found = batches.pop(0) if batches else []
            content = json.dumps({"candidates": found})
            return httpx.Response(200, json={
                "id": "chatcmpl-fake", "object": "chat.completion", "model": "fake",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            })

        return httpx.Client(transport=httpx.MockTransport(handler)), sent
    return make


@pytest.fixture
def web():
    """An httpx client playing the open web: every host answers a plain events
    page unless the test says otherwise."""
    def make(pages=None, default=(200, "text/html", "<html>" + "upcoming events " * 60 + "</html>")):
        pages = pages or {}

        def handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            status, kind, text = pages.get(host, default)
            return httpx.Response(status, text=text, headers={"content-type": kind})

        return httpx.Client(transport=httpx.MockTransport(handler))
    return make


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """No test reads the repo's real targets, seeds or proposals."""
    import config
    monkeypatch.setattr(config, "TARGETS_FILE", tmp_path / "targets.json")
    monkeypatch.setattr(config, "SEEDS_FILE", tmp_path / "seeds.json")
    monkeypatch.setattr(config, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(config, "REJECTED_FILE", tmp_path / "rejected.json")
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")
    return tmp_path
