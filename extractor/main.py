"""STUB: extractor.

What it stubs: the pipeline that turns target web pages into normalized events.
What it does: reads contracts/fixtures/targets.json and prints the URLs it
would fetch, then POSTs contracts/fixtures/events.json unchanged to
BACKEND_URL/api/v1/events/ingest and prints the response. No fetching, no
LLM calls. Runs once and exits.
What the real version should do: for each target, fetch the page (httpx),
strip boilerplate, call POST {LLM_BASE_URL}/chat/completions (OpenAI format,
auth header from LLM_API_KEY) with a prompt that returns records matching
contracts/event.schema.json, validate each record, fill in source_id /
external_id / extracted_at / confidence, and post in batches. Later: images
and emails as inputs, and targets coming from the crawler instead of a file.
"""
import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[1] / "contracts"))
BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8001/v1")

targets = json.loads((CONTRACTS_DIR / "fixtures" / "targets.json").read_text(encoding="utf-8"))
for target in targets:
    print(f"[extractor] would fetch {target['source_id']}: {target['url']} (kind={target['kind']})")
print(f"[extractor] would send page text to the LLM at {LLM_BASE_URL} (skipped: stub)")

events = json.loads((CONTRACTS_DIR / "fixtures" / "events.json").read_text(encoding="utf-8"))
print(f"[extractor] posting {len(events)} fixture events to {BACKEND_URL}/api/v1/events/ingest")
response = requests.post(f"{BACKEND_URL}/api/v1/events/ingest", json=events, timeout=30)
print(f"[extractor] ingest response: {response.status_code} {response.text}")
response.raise_for_status()
