"""Seeds a demo account with last month's history, to show the Recap page (/recap) on real
events. The dev database has hundreds of events but almost nobody went to them, so every
recap there is empty; this gives one student a believable month.

    cd backend && uv run python dev/seed_recap_demo.py            # the database DATABASE_URL names
    cd backend && uv run python dev/seed_recap_demo.py --remove   # delete everything it made
    docker compose exec backend python dev/seed_recap_demo.py     # the same, inside the running stack

Then sign in as recap-demo@example.com (the password is printed at the end) and open /recap.

Who it makes. Every account has an email at @recap-demo.example.com, which is how --remove
finds them, and how a rerun starts over (it deletes them first):
  - recap_demo: the student whose recap you show. Joined a few days before last month,
    onboarded, with a small profile (arts, film screenings and exhibitions, evenings).
  - Three friends, maya_k, sam_r and leo_t (accepted), who went to some of the same events:
    the recap's "with friends" slide.
  - Nine classmates with 0 to 9 events each, so "busier than N% of students" has someone to
    be compared with: the recap shows a percentile only with 10 or more active users.

What it writes, dated as if it happened then:
  - Last month: 16 Going RSVPs on events that have happened (each with the heart a save
    sends), chosen by what the events are, never by id: mostly arts, mostly evenings, around
    campus and on both banks of the Charles, in every week of the month. Also 5 events
    hearted or saved as Maybe and not gone to, 9 turned down (Not for me), and about 180
    events seen in Catalog's list (logged looks the ranking does not count as evidence).
  - This month: 2 events already gone to, of kinds new to them (the Trailblazer badge),
    and 3 coming up (I'll go), so the month so far has something to chase.
Then it rebuilds each account's ranking totals (ranking.rebuild) as the API would have moved
them, so the demo student's feed leans the way their history does.

The events come from the database it runs against, so it needs events last month (the dev
data has about 350 in November 2026) and a few this month. Picks are deterministic for the
same data (a fixed seed); different data gives a different but similar month.
"""
from __future__ import annotations

import argparse
import hashlib
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from psycopg import sql
from pwdlib import PasswordHash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/, for `app`

from app import db, ranking, recap  # noqa: E402

DOMAIN = "recap-demo.example.com"
DEMO_EMAIL = "recap-demo@example.com"   # the one to sign in with; also removed by --remove
PASSWORD = "recap-demo-2026"
DEMO_USERNAME = "recap_demo"
FRIENDS = ("maya_k", "sam_r", "leo_t")
CLASSMATE_EVENTS = (0, 1, 2, 2, 3, 4, 5, 6, 9)   # how many events each classmate went to
SEED = 215                                      # the course number: same data, same month

# The demo month, slot by slot: (week of the month, category or None for any, part of the
# day or None, what to prefer). Weeks are days 1-7, 8-14, 15-21, 22-28, 29-31. Arts is 8 of
# the 16 (the Peacock needs 40%), 9 evenings (an "Evening person"), one in Allston (Both
# banks), food at the social ones (Free food finder), and one event in every week (On a roll).
# A slot that finds nothing relaxes: any part of the day, then any category that week, then
# its category in any week, then anything.
MONTH_SLOTS = (
    (0, None, "evening", ()),
    (1, "arts", "evening", ()),
    (1, "academic", "afternoon", ()),
    (1, "social", "evening", ("food",)),
    (1, "arts", "afternoon", ("home",)),
    (1, "career", "afternoon", ("allston",)),
    (1, "arts", "evening", ()),
    (1, "community", "evening", ("food",)),
    (2, "arts", "evening", ("home",)),
    (2, "academic", "afternoon", ()),
    (2, "career", "afternoon", ()),
    (2, "social", "evening", ("food",)),
    (2, "academic", "evening", ()),
    (2, "arts", "afternoon", ()),
    (3, "arts", "evening", ()),
    (4, "arts", None, ()),
)
# Which of those slots each friend went to as well (indexes into MONTH_SLOTS): maya is the
# event buddy. 7 of 16 with friends, under the Goose's half, so the bird stays the Peacock.
FRIEND_SLOTS = {"maya_k": (1, 5, 9, 12), "sam_r": (3, 10), "leo_t": (5, 14)}
EYED = 5            # hearted or Maybe, not gone to
TURNED_DOWN = 9     # Not for me
SEEN = 180          # looked at in Catalog's list
UPCOMING = 3        # I'll go, this month, still to come

hasher = PasswordHash.recommended()   # the same hasher as app/security.py


# -- the events to choose from -------------------------------------------------------------

CANDIDATES_SQL = """
SELECT e.id, e.title, e.start_time, e.end_time, e.location_name, e.location_lat, e.location_lng,
       e.source_id, e.external_id, tg.tags_json
FROM events_effective e
LEFT JOIN LATERAL (
    SELECT json_agg(json_build_object('slug', t.tag_slug, 'kind', t.kind, 'auto_primary', t.auto_primary,
                                      'admin_primary', t.admin_primary) ORDER BY t.sort_order) AS tags_json
    FROM event_effective_tags t WHERE t.event_id = e.id
) tg ON true
WHERE NOT e.hidden AND e.duplicate_of IS NULL AND e.start_time >= %(start)s AND e.start_time < %(end)s
ORDER BY e.start_time, e.id
"""


def candidates(conn, start: datetime, end: datetime) -> list[dict]:
    """Every visible event between `start` and `end`, with what the slots ask about."""
    out = []
    for row in conn.execute(CANDIDATES_SQL, {"start": start, "end": end}):
        local = recap.local_start(row)
        point = recap.point_of(row)
        out.append({
            **row,
            "category": ranking.primary_category(row) or "other",
            "week": (local.day - 1) // 7,
            "part": recap.daypart(local.hour),
            "timed": recap.is_timed(row),
            "food": "food-provided" in recap.general_tags(row),
            "bank": recap.bank(point) if point else None,
            "place": (round(point[0], 4), round(point[1], 4)) if point else None,
            # A stable tiebreak: the same data picks the same events on every run.
            "tiebreak": hashlib.sha256(f"{SEED}:{row['source_id']}:{row['external_id']}".encode()).hexdigest(),
        })
    return out


def choose(pool: list[dict], slots, avoid: set[int]) -> list[dict]:
    """One event per slot, by the slot's wishes, never the same event twice, spreading
    over places (except the "home" slots, which go back to the first arts event's place)."""
    chosen: list[dict] = []
    visits: dict = {}
    home = None

    def score(event: dict, part, prefer) -> tuple:
        place = event["place"]
        points = 0
        points += 3 if part is None or event["part"] == part else 0
        points += 2 if place else 0
        if place and "home" in prefer and home and place == home:
            points += 5
        elif place:
            points += 2 if visits.get(place, 0) == 0 else -3 * visits[place]
        points += 2 if "food" in prefer and event["food"] else 0
        points += 4 if "allston" in prefer and event["bank"] == "allston" else 0
        return (points, event["tiebreak"])

    for week, category, part, prefer in slots:
        used = avoid | {e["id"] for e in chosen}
        open_events = [e for e in pool if e["timed"] and e["id"] not in used]
        tiers = (
            [e for e in open_events if e["week"] == week and category in (None, e["category"])],
            [e for e in open_events if e["week"] == week],
            [e for e in open_events if category in (None, e["category"])],
            open_events,
        )
        tier = next((t for t in tiers if t), None)
        if tier is None:
            break   # nothing left at all
        event = max(tier, key=lambda e: score(e, part, prefer))
        chosen.append(event)
        if event["place"]:
            visits[event["place"]] = visits.get(event["place"], 0) + 1
        if home is None and event["category"] == "arts" and event["place"]:
            home = event["place"]
    return chosen


# -- writing ----------------------------------------------------------------------------------

def remove(conn) -> int:
    """Delete every account the script made, and everything that points at them (found
    from the foreign keys, so a table added later is covered too)."""
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM users WHERE email LIKE %s OR email = %s", (f"%@{DOMAIN}", DEMO_EMAIL))]
    if not ids:
        return 0
    refs = conn.execute(
        """
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
        """).fetchall()
    for ref in refs:
        conn.execute(sql.SQL("DELETE FROM {} WHERE {} = ANY(%s)").format(
            sql.Identifier(ref["tbl"]), sql.Identifier(ref["col"])), (ids,))
    conn.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))
    return len(ids)


def make_user(conn, email: str, username: str, joined: datetime, profile: dict | None = None) -> int:
    taken = conn.execute("SELECT 1 FROM users WHERE username = %s", (username,)).fetchone()
    if taken:
        sys.exit(f"The username {username} belongs to an account this script did not make. "
                 "Rename it in dev/seed_recap_demo.py and run again.")
    row = conn.execute(
        """
        INSERT INTO users (email, username, password_hash, created_at, onboarded_at, profile, profile_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (email, username, hasher.hash(PASSWORD), joined, joined, db.Jsonb(profile or {}), joined if profile else None),
    ).fetchone()
    return row["id"]


def befriend(conn, a: int, b: int, when: datetime) -> None:
    lo, hi = db.pair(a, b)
    conn.execute(
        "INSERT INTO friendships (user_lo, user_hi, requested_by, status, created_at, responded_at)"
        " VALUES (%s, %s, %s, 'accepted', %s, %s)", (lo, hi, a, when, when + timedelta(hours=3)))


def decided_at(rng: random.Random, event: dict, joined: datetime, now: datetime) -> datetime:
    """When the user saved an event: a day to a week before it, never before they joined
    and never in the future."""
    when = event["start_time"] - timedelta(days=rng.uniform(1, 7), minutes=rng.randint(0, 600))
    return min(max(when, joined + timedelta(hours=2)), now - timedelta(minutes=5))


def going(conn, user_id: int, event: dict, when: datetime) -> None:
    """I'll go, as the app records it: the RSVP and the heart that comes with it."""
    conn.execute("INSERT INTO rsvps (user_id, event_id, status, created_at, updated_at) VALUES (%s, %s, 'going', %s, %s)"
                 " ON CONFLICT (user_id, event_id) DO NOTHING", (user_id, event["id"], when, when))
    interaction(conn, user_id, event, "like", when)


def interaction(conn, user_id: int, event: dict, action: str, when: datetime) -> None:
    conn.execute("INSERT INTO interactions (user_id, event_id, action, created_at) VALUES (%s, %s, %s, %s)",
                 (user_id, event["id"], action, when))


def seed(conn, now: datetime) -> dict:
    rng = random.Random(SEED)
    period = recap.parse_period(None, now)            # last month: the recap that is "ready"
    current = recap.month(now.astimezone(recap.LOCAL_TZ).year, now.astimezone(recap.LOCAL_TZ).month)
    pool = candidates(conn, period.start, period.end)
    this_month = candidates(conn, current.start, current.end)
    past = [e for e in pool if e["start_time"] <= now]
    if len(past) < 40:
        sys.exit(f"Only {len(past)} events in {period.label}: the demo needs at least 40. "
                 "Run the extractor first (docker compose up extractor).")

    joined = period.start - timedelta(days=4, hours=-10)
    profile = {"categories": ["arts"], "subcategories": ["film-screening", "exhibition"], "tags": ["evening"]}
    demo = make_user(conn, DEMO_EMAIL, DEMO_USERNAME, joined, profile)
    friends = {name: make_user(conn, f"{name}@{DOMAIN}", name, joined - timedelta(days=rng.randint(5, 30)))
               for name in FRIENDS}
    for name, friend in friends.items():
        befriend(conn, friend, demo, joined + timedelta(days=rng.uniform(0.5, 3)))

    # Last month: the slots, then the friends at their slots and a few events of their own.
    month_events = choose(past, MONTH_SLOTS, set())
    for event in month_events:
        going(conn, demo, event, decided_at(rng, event, joined, now))
    taken = {e["id"] for e in month_events}
    for name, slots in FRIEND_SLOTS.items():
        for i in slots:
            if i < len(month_events):
                event = month_events[i]
                going(conn, friends[name], event, decided_at(rng, event, joined - timedelta(days=30), now))
        for event in rng.sample([e for e in past if e["id"] not in taken and e["timed"]], 2 + len(slots) // 2):
            going(conn, friends[name], event, decided_at(rng, event, joined - timedelta(days=30), now))

    rest = [e for e in past if e["id"] not in taken]
    rng.shuffle(rest)
    eyed, turned_down = rest[:EYED], rest[EYED:EYED + TURNED_DOWN]
    for i, event in enumerate(eyed):
        when = decided_at(rng, event, joined, now)
        if i % 2:
            conn.execute("INSERT INTO rsvps (user_id, event_id, status, created_at, updated_at)"
                         " VALUES (%s, %s, 'interested', %s, %s)", (demo, event["id"], when, when))
        interaction(conn, demo, event, "like", when)
    for event in turned_down:
        interaction(conn, demo, event, "dislike", decided_at(rng, event, joined, now))
    # Looks in Catalog's list: logged, never evidence (signals.is_evidence), so they show in
    # the recap's "events that crossed your screen" without moving the ranking.
    for event in rng.sample(pool, min(SEEN, len(pool))):
        seen_at = min(max(event["start_time"] - timedelta(days=rng.uniform(1, 10)), joined + timedelta(hours=1)),
                      now - timedelta(minutes=10))
        conn.execute("INSERT INTO event_signals (user_id, event_id, kind, surface, position, created_at)"
                     " VALUES (%s, %s, 'impression', 'catalog', %s, %s)",
                     (demo, event["id"], rng.randint(0, 60), seen_at))

    # This month: two events already gone to, of kinds new to them when there are any (the
    # Trailblazer badge); three still to come.
    known = {e["category"] for e in month_events}
    started = [e for e in this_month if e["start_time"] <= now]
    gone = choose([e for e in started if e["category"] not in known] or started,
                  ((0, None, None, ()), (0, None, "evening", ())), taken)
    coming = choose([e for e in this_month if e["start_time"] > now + timedelta(hours=6)],
                    ((1, "arts", "evening", ()), (1, "academic", None, ()), (2, None, "evening", ())), taken)
    for event in gone:
        going(conn, demo, event, decided_at(rng, event, joined, now))
    for event in coming[:UPCOMING]:
        going(conn, demo, event, now - timedelta(days=rng.uniform(0.2, 2)))
    if coming:
        going(conn, friends["maya_k"], coming[0], now - timedelta(days=1))

    # Classmates: some events each, so the percentile has a crowd; one with none still
    # hearts something, which is what makes them an active user.
    for n, count in enumerate(CLASSMATE_EVENTS, start=1):
        mate = make_user(conn, f"classmate{n:02d}@{DOMAIN}", f"yb_classmate{n:02d}",
                         joined - timedelta(days=rng.randint(1, 40)))
        events = rng.sample([e for e in past if e["timed"]], count)
        for event in events:
            going(conn, mate, event, decided_at(rng, event, joined - timedelta(days=40), now))
        if not events:
            event = rng.choice(past)
            interaction(conn, mate, event, "like", decided_at(rng, event, joined - timedelta(days=40), now))

    seeded = [r["id"] for r in conn.execute("SELECT id FROM users WHERE email LIKE %s OR email = %s",
                                            (f"%@{DOMAIN}", DEMO_EMAIL))]
    for user_id in seeded:
        ranking.rebuild(conn, user_id, now)
    return {"period": period, "events": month_events, "gone": gone, "coming": coming[:UPCOMING],
            "accounts": len(seeded)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--remove", action="store_true", help="delete every account the script made, and stop")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    with db.connect() as conn:
        removed = remove(conn)
        if args.remove:
            print(f"Removed {removed} demo accounts.")
            return 0
        out = seed(conn, now)
    period = out["period"]
    print(f"{'Replaced' if removed else 'Made'} {out['accounts']} demo accounts. {DEMO_USERNAME} went to "
          f"{len(out['events'])} events in {period.label}:")
    for event in sorted(out["events"], key=lambda e: e["start_time"]):
        local = recap.local_start(event)
        print(f"  {local:%a %b %d %I:%M %p}  {event['category']:<10} {event['title'][:70]}")
    print(f"This month: {len(out['gone'])} gone to, {len(out['coming'])} coming up.")
    print(f"\nSign in as {DEMO_EMAIL} / {PASSWORD} and open /recap.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
