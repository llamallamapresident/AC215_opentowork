"""GET /me/recap (app/recap.py): one month, or one year, of a user's Yardbird.

Against a real Postgres, like the other suites. Events are placed in last month (the
recap's default period) at known local times and places, and every user's history is made
through the API (RSVPs, hearts, Not for me, friends), so the recap reads exactly what the
app writes. The pure parts (periods, distances, banks, runs, the bird, the badges) are
tested on their own at the end.
"""
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pytest

from app import db, recap

PREFIX = f"recap-{uuid.uuid4().hex[:6]}"
NOW = datetime.now(timezone.utc)
LAST = recap.parse_period(None, NOW)          # last month: what GET /me/recap shows by default

# Places, as (lat, lng, name).
YARD = (42.3744, -71.1169, "Harvard Yard")
MUSEUMS = (42.3743, -71.1143, "Harvard Art Museums")
SEC = (42.3632, -71.1273, "Science and Engineering Complex")      # Allston, across the river
LONGWOOD = (42.3359, -71.1045, "Countway Library")                # farther afield than campus


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """A local time on `day` (1 to 28) of last month."""
    return LAST.start.replace(day=day, hour=hour, minute=minute)


@pytest.fixture
def events():
    """events(start, tags=(...), place=..., hours=..., source_id=..., title=...) inserts one
    event with those taxonomy tags and returns its id. Removed afterwards."""
    ids = []

    def _make(start: datetime, *, tags=("academic",), place=None, hours=1.5, source_id="harvard_seas",
              title="Recap test event") -> int:
        record = {
            "source_id": source_id, "external_id": f"{PREFIX}-{uuid.uuid4().hex[:10]}",
            "source_url": "https://example.edu/events/recap", "title": f"{title} {uuid.uuid4().hex[:6]}",
            "start_time": start.isoformat(), "end_time": (start + timedelta(hours=hours)).isoformat(),
            "extracted_at": NOW.isoformat(),
        }
        if place:
            record["location"] = {"name": place[2], "lat": place[0], "lng": place[1]}
        with db.connect() as conn:
            event_id, _ = db.upsert_event_with_id(conn, record)
            for tag in tags:
                conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by) VALUES (%s, %s, 'rule')"
                             " ON CONFLICT DO NOTHING", (event_id, tag))
        ids.append(event_id)
        return event_id

    yield _make
    with db.connect() as conn:
        conn.execute("DELETE FROM interactions WHERE event_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM events WHERE id = ANY(%s)", (ids,))


def account(client, name: str = "r") -> dict:
    """A fresh account; its bearer header."""
    handle = f"{name}{uuid.uuid4().hex[:10]}"
    response = client.post("/auth/register", json={"email": f"{handle}@example.com", "username": handle,
                                                   "password": "a-good-password"})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def username(client, auth) -> str:
    return client.get("/me", headers=auth).json()["username"]


def rsvp(client, auth, event_id: int, status: str = "going") -> None:
    assert client.post(f"/events/{event_id}/rsvp", json={"status": status}, headers=auth).status_code == 204


def act(client, auth, event_id: int, action: str) -> None:
    assert client.post(f"/events/{event_id}/interaction", json={"action": action}, headers=auth).status_code == 204


def befriend(client, a, b) -> None:
    assert client.post(f"/friends/{username(client, b)}", headers=a).status_code == 200
    assert client.post(f"/friends/{username(client, a)}", headers=b).status_code == 200


def get_recap(client, auth, period: str | None = LAST.key) -> dict:
    """The recap of `period` (last month unless told otherwise; None asks for the default)."""
    response = client.get("/me/recap", params={"period": period} if period else None, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


# -- the route ----------------------------------------------------------------------------------

def test_recap_needs_a_token(client):
    assert client.get("/me/recap").status_code == 401


@pytest.mark.parametrize("period", ["2026-13", "2026-1", "november", "20261", "1999"])
def test_recap_refuses_a_period_it_cannot_read(client, auth, period):
    response = client.get("/me/recap", params={"period": period}, headers=auth)
    assert response.status_code == 422


def test_recap_refuses_a_period_that_has_not_started(client, auth):
    later = NOW.astimezone(recap.LOCAL_TZ) + timedelta(days=40)
    response = client.get("/me/recap", params={"period": f"{later.year:04d}-{later.month:02d}"}, headers=auth)
    assert response.status_code == 422
    assert "hasn't started" in response.json()["detail"]


def test_a_new_account_starts_on_this_month_so_far(client, auth):
    # Made today, so last month has nothing of theirs: the default is this month.
    out = get_recap(client, auth, None)
    this_month = NOW.astimezone(recap.LOCAL_TZ).strftime("%Y-%m")
    assert out["period"]["key"] == this_month and out["period"]["complete"] is False
    assert out["totals"]["went"] == 0 and out["events"] == [] and out["places"] == []
    assert out["rank"] is None
    assert out["persona"]["key"] == "egg"
    assert all(not b["earned"] for b in out["badges"])
    # The picker starts at the month they joined, then the year.
    keys = [p["key"] for p in out["periods"]]
    assert keys == [this_month, this_month[:4]]


def test_an_older_account_starts_on_last_month(client, auth):
    with db.connect() as conn:
        conn.execute("UPDATE users SET created_at = %s WHERE username = %s",
                     (LAST.start - timedelta(days=3), username(client, auth)))
    out = get_recap(client, auth, None)
    assert out["period"]["key"] == LAST.key and out["period"]["complete"] is True
    assert [p["key"] for p in out["periods"]][:2] == [NOW.astimezone(recap.LOCAL_TZ).strftime("%Y-%m"), LAST.key]


def test_went_is_a_going_rsvp_on_an_event_that_has_started(client, auth, events):
    went = events(at(3, 18), tags=("arts",), place=MUSEUMS)
    maybe = events(at(4, 18), tags=("arts",))
    hearted = events(at(5, 12))
    turned_down = events(at(6, 12))
    rsvp(client, auth, went)
    rsvp(client, auth, maybe, "interested")
    act(client, auth, hearted, "like")
    act(client, auth, turned_down, "dislike")

    out = get_recap(client, auth)
    assert [e["id"] for e in out["events"]] == [went]
    totals = out["totals"]
    assert totals["went"] == 1
    assert totals["eyed"] == 2            # the Maybe and the heart, not the Going
    # Decisions are counted when they were made (now, this month), not last month.
    assert totals["hearts"] == 0 and totals["turned_down"] == 0
    event = out["events"][0]
    assert event["category"] == "arts" and event["category_label"] == "Arts & Culture"
    assert event["location_name"] == "Harvard Art Museums" and event["bank"] == "cambridge"
    assert event["source_label"] == "Harvard SEAS" and event["timed"] is True


def test_this_months_recap_counts_decisions_and_plans(client, auth, events):
    soon = events(NOW + timedelta(hours=6))
    act(client, auth, events(NOW - timedelta(days=40)), "dislike")   # an old event, turned down now
    rsvp(client, auth, soon)
    act(client, auth, soon, "like")                # the heart the app sends with I'll go
    local = NOW.astimezone(recap.LOCAL_TZ)
    out = get_recap(client, auth, f"{local.year:04d}-{local.month:02d}")
    assert out["period"]["complete"] is False
    assert out["totals"]["turned_down"] == 1
    assert out["totals"]["hearts"] == 1
    assert out["totals"]["seen"] == 2
    # A Going still to come is a plan, not an event gone to: in this month if it falls in
    # it, and always in next month's plans.
    assert out["totals"]["went"] == 0
    assert out["next"]["planned"] == 1
    if (NOW + timedelta(hours=6)).astimezone(recap.LOCAL_TZ).month == local.month:
        assert out["totals"]["planned"] == 1


def test_the_map_counts_places_distance_and_both_banks(client, auth, events):
    plan = [(2, 12, MUSEUMS), (9, 18, SEC), (16, 18, MUSEUMS), (17, 19, LONGWOOD), (20, 18, None)]
    for day, hour, place in plan:
        rsvp(client, auth, events(at(day, hour), place=place))
    out = get_recap(client, auth)
    totals = out["totals"]
    assert totals["went"] == 5
    assert totals["places"] == 3                       # the museums twice, Allston, Longwood; one unmapped
    assert out["home_base"]["name"] == "Harvard Art Museums" and out["home_base"]["count"] == 2
    assert out["banks"] == ["allston", "cambridge"]    # Longwood is on neither
    assert out["farthest"]["location_name"] == "Countway Library" and out["farthest"]["km"] > 3
    # The flight path: museums -> Allston -> museums -> Longwood, in a straight line each time.
    legs = [(MUSEUMS, SEC), (SEC, MUSEUMS), (MUSEUMS, LONGWOOD)]
    expected = sum(recap.km_between(a[:2], b[:2]) for a, b in legs)
    assert totals["km"] == round(expected, 1)
    badge = {b["key"]: b for b in out["badges"]}
    assert badge["both-banks"]["earned"] is True


def test_topics_rhythm_and_calendar(client, auth, events):
    plan = [  # (day, hour, tags)
        (2, 18, ("arts", "film-screening")), (3, 19, ("arts", "film-screening", "food-provided")),
        (4, 17, ("arts", "exhibition")), (10, 12, ("academic", "lecture")), (17, 9, ("career",)),
    ]
    for day, hour, tags in plan:
        rsvp(client, auth, events(at(day, hour), tags=tags))
    rsvp(client, auth, events(at(24, 0), tags=("arts", "all-day"), hours=24))   # off the clock
    out = get_recap(client, auth)
    # Most first; a tie in taxonomy order (Career before Academic).
    assert [(c["slug"], c["count"]) for c in out["categories"]] == [("arts", 4), ("career", 1), ("academic", 1)]
    assert out["categories"][0]["share"] == round(4 / 6, 3)
    assert out["subcategories"][0] == {"slug": "film-screening", "label": "Film", "count": 2}
    assert out["totals"]["food"] == 1
    rhythm = out["rhythm"]
    assert rhythm["timed"] == 5 and sum(rhythm["hours"]) == 5 and rhythm["hours"][18] == 1
    assert rhythm["dayparts"] == {"morning": 1, "afternoon": 1, "evening": 3}
    assert rhythm["key"] == "evening" and rhythm["label"] == "Evening person"
    assert sum(rhythm["weekdays"]) == 6                 # the all-day event counts on its day
    calendar = out["calendar"]
    assert calendar["active_days"] == 6 and calendar["day_streak"] == 3   # days 2, 3 and 4
    expected_weeks = recap.longest_run(
        sorted({LAST.start.replace(day=d).date() - timedelta(days=LAST.start.replace(day=d).weekday())
                for d in (2, 3, 4, 10, 17, 24)}), timedelta(weeks=1))
    assert calendar["week_streak"] == expected_weeks
    # 7.5 hours of timed events (5 x 1.5), the 24-hour listing counted as 1.5.
    assert out["totals"]["hours"] == 9.0
    # Four arts of six is the Peacock.
    assert out["persona"]["key"] == "arts" and out["persona"]["emoji"] == "🦚"
    assert out["persona"]["why"] == "4 of your 6 events were arts and culture."


def test_friends_who_went_too_and_the_percentile(client, auth, events, monkeypatch):
    friend, stranger = account(client, "f"), account(client, "s")
    befriend(client, auth, friend)
    shared = [events(at(day, 18), tags=(tag,)) for day, tag in ((3, "arts"), (10, "social"), (17, "career"))]
    alone = events(at(20, 18))
    for event_id in [*shared, alone]:
        rsvp(client, auth, event_id)
    for event_id in shared:
        rsvp(client, friend, event_id)
    rsvp(client, stranger, alone)                      # not a friend: never named
    monkeypatch.setattr(recap, "RANK_MIN_POPULATION", 1)
    out = get_recap(client, auth)
    me = username(client, friend)
    assert out["friends"] == [{"username": me, "count": 3}]
    assert out["totals"]["with_friends"] == 3
    assert [e["friends"] for e in out["events"]] == [[me], [me], [me], []]
    assert 0 < out["rank"]["percentile"] <= 100 and out["rank"]["population"] >= 3
    # Three of four with a friend, and no topic over a quarter: the Goose.
    assert out["persona"]["key"] == "flock" and out["persona"]["why"] == "3 of your 4 events were with friends."


def test_a_hidden_event_leaves_the_recap(client, auth, events):
    kept, hidden = events(at(5, 18)), events(at(6, 18))
    rsvp(client, auth, kept)
    rsvp(client, auth, hidden)
    with db.connect() as conn:
        db.set_event_hidden(conn, hidden, True)
    assert [e["id"] for e in get_recap(client, auth)["events"]] == [kept]


def test_the_year_adds_up_its_months(client, auth, events):
    rsvp(client, auth, events(at(5, 18)))
    rsvp(client, auth, events(at(6, 18)))
    out = get_recap(client, auth, str(LAST.start.year))
    assert out["period"]["kind"] == "year" and out["totals"]["went"] == 2
    year_entry = next(p for p in out["periods"] if p["key"] == str(LAST.start.year))
    assert year_entry["went"] == 2
    month_entry = next(p for p in out["periods"] if p["key"] == LAST.key)
    assert month_entry["went"] == 2


def test_next_months_picks_are_upcoming_undecided_cards(client, auth, events):
    decided = events(NOW + timedelta(days=2), tags=("arts",))
    open_ones = [events(NOW + timedelta(days=d), tags=("arts",)) for d in (1, 3, 5, 8)]
    rsvp(client, auth, decided)
    rsvp(client, auth, events(at(5, 18)))
    out = get_recap(client, auth)
    picks = out["next"]["picks"]
    assert 1 <= len(picks) <= recap.NEXT_PICKS
    assert all(p["id"] != decided for p in picks)
    # Real EventCards: the page opens them in the event panel and saves them from there.
    for card in picks:
        assert {"id", "title", "start_time", "rsvp_status", "liked", "category", "reasons"} <= card.keys()
        assert card["rsvp_status"] == "none" and card["liked"] is False
    assert out["next"]["goal"] == 2 and out["next"]["planned"] == 1
    assert all(datetime.fromisoformat(p["start_time"]) <= NOW + timedelta(days=recap.NEXT_PICK_DAYS) for p in picks)
    assert open_ones


# -- the pure parts ----------------------------------------------------------------------------

def test_periods():
    now = datetime(2026, 12, 5, 15, tzinfo=timezone.utc)
    assert recap.parse_period(None, now).key == "2026-11"
    assert recap.parse_period(None, datetime(2027, 1, 2, 15, tzinfo=timezone.utc)).key == "2026-12"
    november = recap.parse_period("2026-11", now)
    assert (november.label, november.name, november.kind) == ("November 2026", "November", "month")
    # Local midnights, with the offsets of their own dates (EDT then EST).
    assert november.start.isoformat() == "2026-11-01T00:00:00-04:00"
    assert november.end.isoformat() == "2026-12-01T00:00:00-05:00"
    assert recap.month(2026, 1).previous().key == "2025-12"
    assert recap.parse_period("2026", now).previous().key == "2025"
    assert recap.parse_period("2026-12", now).as_json(now)["complete"] is False
    with pytest.raises(ValueError):
        recap.parse_period("2027-01", now)


def test_distances_and_banks():
    # The Yard to the Science and Engineering Complex is about 1.5 km as the bird flies.
    assert 1.3 < recap.km_between(YARD[:2], SEC[:2]) < 1.7
    assert recap.bank(SEC[:2]) == "allston"
    assert recap.bank((42.3680, -71.1225)) == "allston"        # Baker Library, HBS
    assert recap.bank((42.3710, -71.1220)) == "cambridge"      # the Kennedy School
    assert recap.bank((42.3685, -71.1160)) == "cambridge"      # Dunster House, on the river
    assert recap.bank(LONGWOOD[:2]) is None


def test_longest_run():
    days = [date(2026, 11, d) for d in (1, 2, 3, 7, 8, 20)]
    assert recap.longest_run(days, timedelta(days=1)) == 3
    assert recap.longest_run([], timedelta(days=1)) == 0
    weeks = [date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 23)]
    assert recap.longest_run(weeks, timedelta(weeks=1)) == 2


def test_the_bird():
    month = recap.month(2026, 11)

    def categories(**counts):
        return [{"slug": s, "count": c} for s, c in Counter(counts).most_common()]

    assert recap.persona(0, [], 0, month)["key"] == "egg"
    assert recap.persona(0, [], 0, month)["why"] == "No events in November."
    assert recap.persona(0, [], 0, month, complete=False)["why"] == "No events yet in November."
    hatchling = recap.persona(2, categories(arts=2), 0, month)
    assert hatchling["key"] == "hatchling" and hatchling["why"] == "2 events in November. 1 more and your bird takes shape."
    assert recap.persona(10, categories(career=5, arts=5), 0, month)["key"] == "career"
    # The flock wins only when it is the stronger pull, relative to its own bar.
    assert recap.persona(10, categories(arts=4, academic=3, social=3), 6, month)["key"] == "flock"
    assert recap.persona(10, categories(arts=6, academic=4), 6, month)["key"] == "arts"
    assert recap.persona(10, categories(arts=3, academic=3, career=2, social=2), 1, month)["key"] == "yardbird"
    # "other" has no bird of its own: an all-rounder there is the Yardbird.
    other = recap.persona(5, categories(other=5), 0, month)
    assert other["key"] == "yardbird" and other["why"] == "5 events, and not one of them fits in a box."
    assert recap.persona(10, categories(arts=3, academic=3, career=2, social=2), 1, month)["why"] == \
        "4 kinds of events, and none more than 30% of them."


def test_badges_count_progress_and_say_what_is_left():
    stats = {"went": 5, "evening": 2, "early": 0, "schools": 4, "categories": 2, "food": 3, "with_friends": 0,
             "week_streak": 3, "banks": 1, "first_time": 0, "hours": 7.5}
    by_key = {b["key"]: b for b in recap.badges(stats, recap.month(2026, 11))}
    assert by_key["regular"]["earned"] and by_key["explorer"]["earned"] and by_key["on-a-roll"]["earned"]
    assert by_key["night-owl"] == {**by_key["night-owl"], "earned": False, "progress": 2, "goal": 3,
                                   "hint": "1 more evening event"}
    assert by_key["marathon"]["hint"] == "7.5 more hours"
    assert by_key["both-banks"]["hint"] == "One event across the river"
    # A year asks for more.
    year = {b["key"]: b for b in recap.badges(stats, recap.year(2026))}
    assert year["regular"]["goal"] == 24 and not year["regular"]["earned"]
    # Earned badges come first.
    ordered = recap.badges(stats, recap.month(2026, 11))
    earned = [b["earned"] for b in ordered]
    assert earned == sorted(earned, reverse=True)
