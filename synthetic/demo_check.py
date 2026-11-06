"""The demo, as a script: prove the recommender reacts to a few clicks, end to end.

Runs against a live stack (docker compose up, extractor done) with nothing but the
standard library. It does exactly what a person at the demo would do:

    1. sign up as a fresh user,
    2. read the feed (soonest-first for a brand-new account, unless the offline
       pass has built a population prior),
    3. heart two events of one topic and linger on them (the same POST /signals
       the frontend sends from the Discover deck),
    4. read the feed again and show the reorder.

Exit 0 when events sharing the hearted topic moved up; 1 otherwise, printing the
before and after top of the feed either way.

    python synthetic/demo_check.py [--backend http://localhost:8000] [--topic career]
"""
import argparse
import json
import sys
import urllib.request
import uuid
from collections import Counter


def call(backend, method, path, token=None, body=None):
    request = urllib.request.Request(backend + path, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(request, data) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def bag(card):
    """The card's visible topic handles: its category plus its tag slugs."""
    slugs = {t["slug"] if isinstance(t, dict) else t for t in (card.get("tags") or [])}
    if card.get("category"):
        slugs.add(card["category"])
    return slugs


def show(cards, mark=()):
    for i, card in enumerate(cards[:8]):
        star = " <-- hearted" if card["id"] in mark else ""
        print(f"  {i + 1:>2}. [{card.get('category') or '?':>9}] {card['title'][:60]}{star}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default="http://localhost:8000")
    parser.add_argument("--topic", default=None, help="a category or tag slug; default: the most common one")
    args = parser.parse_args()

    email = f"demo-{uuid.uuid4().hex[:10]}@example.com"
    token = call(args.backend, "POST", "/auth/register",
                 body={"email": email, "password": "demo-password-1"})["token"]
    print(f"signed up {email}")

    # The soonest order pages (PR 10); follow next_cursor to read all of it.
    before, cursor = [], None
    while True:
        page = call(args.backend, "GET", "/feed?sort=soonest&limit=100" + (f"&cursor={cursor}" if cursor else ""), token)
        before += page["events"]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    if len(before) < 6:
        print(f"only {len(before)} upcoming events; run the extractor first "
              "(EXTRACTOR_ARGS=--fixtures docker compose up extractor)")
        return 1

    topic = args.topic or Counter(s for c in before for s in bag(c)
                                  if s not in ("in-person", "open-to-public", "free")).most_common(1)[0][0]
    matching = [c for c in before if topic in bag(c)]
    others = [c for c in before if topic not in bag(c)]
    if len(matching) < 3 or not others:
        print(f"topic {topic!r} has {len(matching)} events; pick another with --topic")
        return 1
    # Heart the two soonest of the topic; the test is whether the REST of the topic rises.
    hearted = [c["id"] for c in matching[:2]]
    held_out = {c["id"] for c in matching[2:]}

    print(f"\nfeed before (soonest first), topic {topic!r}:")
    show(before)
    rank_before = {c["id"]: i for i, c in enumerate(before)}

    for position, event_id in enumerate(hearted):
        call(args.backend, "POST", "/signals", token, body={"signals": [
            {"event_id": event_id, "kind": "impression", "surface": "deck", "position": position},
            {"event_id": event_id, "kind": "dwell", "ms": 20_000, "surface": "deck", "position": position},
            {"event_id": event_id, "kind": "detail", "surface": "deck"},
        ]})
        call(args.backend, "POST", f"/events/{event_id}/interaction", token, body={"action": "like"})
    print(f"\nhearted and lingered on {len(hearted)} {topic!r} events (as a Discover swipe would)")

    after = call(args.backend, "GET", "/feed", token)["events"]
    print("\nfeed after (recommended):")
    show(after, mark=set(hearted))
    rank_after = {c["id"]: i for i, c in enumerate(after)}

    moves = [rank_before[i] - rank_after[i] for i in held_out if i in rank_after]
    mean_move = sum(moves) / len(moves) if moves else 0.0
    top = sum(1 for c in after[:len(held_out) + len(hearted)] if topic in bag(c))
    print(f"\nheld-out {topic!r} events moved up {mean_move:+.1f} places on average; "
          f"{top} of the top {len(held_out) + len(hearted)} now carry the topic")
    if mean_move > 0:
        print("OK: the feed follows the clicks")
        return 0
    print("FAIL: the held-out events did not move; is the ranking wired in?")
    return 1


if __name__ == "__main__":
    sys.exit(main())
