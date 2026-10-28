"""Hand accepted events to the backend: POST /api/v1/events/ingest.

The backend validates every item and rejects the whole batch with 422 if any
one is invalid, then upserts on (source_id, external_id). Batches are sent per
target, so one source's problem never blocks another's events.
"""
from __future__ import annotations

import json

import httpx

import config


# ----------------------------------------------------------------------------
# In plain words: handing events to the backend
#
#     accepted records --> batches of 100 --> POST /api/v1/events/ingest
#                      <-- {"inserted": 3, "updated": 97}
#
# 422 means the backend refused a batch; any error stops this target only.
# ----------------------------------------------------------------------------
class IngestError(Exception):
    pass


def post_events(events: list[dict], client: httpx.Client) -> dict:
    """Post in batches. Returns the summed {"inserted", "updated"}; raises IngestError on any failure."""
    totals = {"inserted": 0, "updated": 0}
    url = f"{config.BACKEND_URL}/api/v1/events/ingest"
    for i in range(0, len(events), config.INGEST_BATCH_SIZE):
        batch = events[i: i + config.INGEST_BATCH_SIZE]
        try:
            response = client.post(url, json=batch, timeout=60)
        except httpx.HTTPError as exc:
            raise IngestError(f"could not reach the backend at {url}: {exc}") from exc
        if response.status_code == 422:
            raise IngestError(f"backend rejected the batch (422): {_detail(response)}")
        if response.status_code != 200:
            raise IngestError(f"backend returned HTTP {response.status_code}: {response.text[:300]}")
        result = response.json()
        totals["inserted"] += int(result.get("inserted", 0))
        totals["updated"] += int(result.get("updated", 0))
    return totals


def _detail(response: httpx.Response) -> str:
    try:
        return json.dumps(response.json().get("detail"))[:600]
    except ValueError:
        return response.text[:600]
