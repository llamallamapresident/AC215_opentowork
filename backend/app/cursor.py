"""Opaque feed cursors.

The spec calls `next_cursor` opaque, and that is worth honouring literally: it
is base64 here, not encryption, and anyone can decode it. Treating it as opaque
means clients cannot build one by hand or depend on its contents, so the sort
key can change later (when ranking arrives) without breaking them.

A cursor carries the sort key of the last row on a page -- (start_time, id) --
which is what the keyset predicate in db.py compares against.
"""
import base64
import json
from datetime import datetime


def encode(start_time: datetime, event_id: int) -> str:
    raw = json.dumps({"t": start_time.isoformat(), "i": event_id}, separators=(",", ":"))
    # urlsafe so it survives a query string; '=' padding stripped for tidiness.
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode(cursor: str) -> tuple[datetime, int]:
    """Return the (start_time, id) in a cursor.

    Raises ValueError on anything malformed. The caller turns that into a 422;
    a cursor the client invented or corrupted is a bad request, not a 500.
    """
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
        return datetime.fromisoformat(payload["t"]), int(payload["i"])
    except Exception as exc:
        raise ValueError("malformed cursor") from exc
