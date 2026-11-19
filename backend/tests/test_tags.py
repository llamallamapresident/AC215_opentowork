"""Topic tags: the taxonomy endpoint, rule tags at ingest, feed filters, and admin overrides."""
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import db, tagging

BOSTON = ZoneInfo("America/New_York")


def local_start(*, weekday: int, hour: int, weeks_ahead: int = 1) -> datetime:
    """The next `weekday` (0 = Monday) at `hour` o'clock Boston time, at least a week out."""
    now = datetime.now(BOSTON)
    days = (weekday - now.weekday()) % 7 + 7 * weeks_ahead
    return (now + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def make_event(start: datetime, *, hours: float | None = 1, **overrides) -> dict:
    event = {
        "source_id": "test_source",
        "external_id": f"test-{uuid.uuid4().hex[:12]}",
        "source_url": "https://example.edu/events/test",
        # Distinct titles: the ranked feed shows one card per title and start time
        # (ranking.distinct_rows), and several tests here start events at the same hour.
        "title": f"Tagged event {uuid.uuid4().hex[:6]}",
        "category": "academic",
        "start_time": start.isoformat(timespec="seconds"),
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tags": [],
    }
    if hours is not None:
        event["end_time"] = (start + timedelta(hours=hours)).isoformat(timespec="seconds")
    event.update(overrides)
    return event


@pytest.fixture
def ingest(client):
    """POST events through ingest (so the rules run) and delete them afterwards."""
    keys: list[tuple[str, str]] = []

    def _ingest(*events: dict) -> list[int]:
        response = client.post("/api/v1/events/ingest", json=list(events))
        assert response.status_code == 200, response.text
        ids = []
        with db.connect() as conn:
            for event in events:
                keys.append((event["source_id"], event["external_id"]))
                row = conn.execute("SELECT id FROM events WHERE source_id = %s AND external_id = %s",
                                   (event["source_id"], event["external_id"])).fetchone()
                ids.append(row["id"])
        return ids

    yield _ingest
    with db.connect() as conn:
        for source_id, external_id in keys:
            # event_tags, overrides, rsvps and interactions cascade from events.
            conn.execute("DELETE FROM events WHERE source_id = %s AND external_id = %s", (source_id, external_id))


@pytest.fixture
def admin(client):
    email = f"admin-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={"email": email, "username": email.split("@")[0].replace("-", "")[:20], "password": "a-good-password"}).json()["token"]
    with db.connect() as conn:
        conn.execute("UPDATE users SET role = 'admin' WHERE email = %s", (email,))
    return {"Authorization": f"Bearer {token}"}


def card(client, auth, event_id, **params):
    query = [(k, v) for k, vs in params.items() for v in (vs if isinstance(vs, list) else [vs])]
    cards = client.get("/feed", params=query, headers=auth).json()["events"]
    return next((c for c in cards if c["id"] == event_id), None)


def feed_ids(client, auth, **params):
    query = [(k, v) for k, vs in params.items() for v in (vs if isinstance(vs, list) else [vs])]
    return {c["id"] for c in client.get("/feed", params=query, headers=auth).json()["events"]}


# --- the taxonomy -------------------------------------------------------------

def test_tags_endpoint_serves_the_taxonomy_with_counts(client, auth):
    assert client.get("/tags").status_code == 401
    body = client.get("/tags", headers=auth).json()
    assert body["version"] >= 1
    assert set(body["groups"]) == {"format", "access", "perks", "audience", "timing"}
    by_slug = {c["slug"]: c for c in body["categories"]}
    assert set(by_slug) == {"career", "academic", "social", "arts", "wellness", "community", "other"}
    assert [c["slug"] for c in body["categories"]][-1] == "other" and by_slug["other"]["fallback"] is True
    assert {s["slug"] for s in by_slug["career"]["subcategories"]} >= {"career-fair", "info-session", "networking"}
    assert all(s["parent"] == "career" for s in by_slug["career"]["subcategories"])
    general = {g["slug"]: g for g in body["general"]}
    assert general["free"]["group"] == "access" and isinstance(general["free"]["count"], int)
    assert all(isinstance(c["count"], int) for c in body["categories"])


# --- rule tags at ingest ------------------------------------------------------

def test_ingest_applies_rule_tags_from_hints_and_times(client, auth, ingest):
    saturday_evening = local_start(weekday=5, hour=18)
    (event_id,) = ingest(make_event(saturday_evening, category="career",
                                    tags=["free", "virtual", "info-session", "consulting"]))
    c = card(client, auth, event_id)
    assert c["category"] == "career" and c["categories"] == ["career"]
    assert c["subcategories"] == ["info-session"]
    assert set(c["general_tags"]) == {"free", "virtual", "evening", "weekend"}
    assert c["keywords"] == []
    # The two fields BACKEND_NEEDS.md asked for ride along.
    assert c["source_url"] == "https://example.edu/events/test" and "location_address" in c


def test_source_label_picks_the_category_when_the_hint_is_other(client, auth, ingest):
    weekday_morning = local_start(weekday=1, hour=10)
    (event_id,) = ingest(make_event(weekday_morning, category="other", tags=["exhibitions", "art-design"]))
    c = card(client, auth, event_id)
    assert c["category"] == "arts" and c["categories"] == ["arts"]
    assert c["subcategories"] == ["exhibition"]
    assert c["general_tags"] == ["morning"], "10 am on a Tuesday: morning, not evening, not weekend"


def test_mapped_subcategory_elsewhere_adds_a_secondary_category(client, auth, ingest):
    (event_id,) = ingest(make_event(local_start(weekday=2, hour=19), category="academic", tags=["music"]))
    c = card(client, auth, event_id)
    assert c["category"] == "academic"
    assert c["categories"] == ["academic", "arts"] and c["subcategories"] == ["music-concert"]


def test_all_day_and_multi_day_timing(client, auth, ingest):
    start = local_start(weekday=3, hour=0)
    (event_id,) = ingest(make_event(start, hours=72, tags=["all-day"]))
    general = card(client, auth, event_id)["general_tags"]
    assert "all-day" in general and "multi-day" in general
    assert not {"morning", "afternoon", "evening"} & set(general), "a listing with no time has no time of day"


@pytest.mark.parametrize("hour, minute, expected", [
    (0, 30, "morning"), (9, 0, "morning"), (11, 59, "morning"),
    (12, 0, "afternoon"), (16, 59, "afternoon"),
    (17, 0, "evening"), (23, 30, "evening"),
])
def test_time_of_day_is_judged_by_the_local_start(hour, minute, expected):
    # A Wednesday in July (daylight time) and one in January (standard time): the hour is
    # Boston's either way, never UTC's.
    for day in (datetime(2026, 7, 15, hour, minute, tzinfo=BOSTON), datetime(2027, 1, 13, hour, minute, tzinfo=BOSTON)):
        utc = day.astimezone(timezone.utc)
        assert tagging.timing_tags(utc, utc + timedelta(hours=1), all_day=False) == [expected]


def test_the_other_timing_tags_stand_beside_the_time_of_day():
    saturday_morning = datetime(2026, 11, 21, 10, 0, tzinfo=BOSTON)
    assert tagging.timing_tags(saturday_morning, saturday_morning + timedelta(days=3), all_day=False) == \
        ["morning", "weekend", "multi-day"]
    assert tagging.timing_tags(saturday_morning, None, all_day=True) == ["all-day", "weekend"]


def test_tagging_all_recomputes_the_rule_tags_of_events_tagged_before_a_rule_change(client, auth, ingest):
    """Events tagged before morning and afternoon existed carry neither until the rules
    run again: `python -m app.tagging --all` rewrites every event's rule rows."""
    weekday_morning, weekday_afternoon = local_start(weekday=1, hour=9), local_start(weekday=2, hour=14)
    morning, afternoon = ingest(make_event(weekday_morning), make_event(weekday_afternoon))
    assert card(client, auth, morning)["general_tags"] == ["morning"]
    with db.connect() as conn:   # as the rules left them before taxonomy version 2
        conn.execute("DELETE FROM event_tags WHERE event_id = ANY(%s) AND tag_slug IN ('morning', 'afternoon')",
                     ([morning, afternoon],))
    assert card(client, auth, morning)["general_tags"] == [] and card(client, auth, afternoon)["general_tags"] == []
    assert tagging.main(["--all"]) == 0
    assert card(client, auth, morning)["general_tags"] == ["morning"]
    assert card(client, auth, afternoon)["general_tags"] == ["afternoon"]


def test_events_inserted_without_ingest_fall_back_to_the_hint_until_backfilled(client, auth):
    event = make_event(local_start(weekday=1, hour=12), category="social", tags=["trivia"])
    with db.connect() as conn:
        event_id = db.insert_event_returning_id(conn, event)
    try:
        c = card(client, auth, event_id)
        assert c["category"] == "social" and c["categories"] == [] and c["subcategories"] == []
        with db.connect() as conn:
            assert tagging.backfill(conn, db.tag_index(conn)) >= 1
        c = card(client, auth, event_id)
        assert c["categories"] == ["social"] and c["subcategories"] == ["games-trivia"]
        with db.connect() as conn:
            assert tagging.backfill(conn, db.tag_index(conn)) == 0, "a second pass finds nothing untagged"
    finally:
        with db.connect() as conn:
            conn.execute("DELETE FROM events WHERE id = %s", (event_id,))


def test_rules_leave_classifier_topics_alone_but_refresh_logistics(client, auth, ingest):
    event = make_event(local_start(weekday=1, hour=12), category="career", tags=["free"])
    (event_id,) = ingest(event)
    with db.connect() as conn:
        # Pretend the classifier ran and decided this is an arts event.
        conn.execute("DELETE FROM event_tags WHERE event_id = %s", (event_id,))
        conn.execute("INSERT INTO event_tags (event_id, tag_slug, set_by, is_primary) VALUES (%s, 'arts', 'llm', true)",
                     (event_id,))
    # The source re-publishes the event as ticketed instead of free.
    ingest({**event, "tags": ["ticketed"]})
    c = card(client, auth, event_id)
    assert c["category"] == "arts" and c["categories"] == ["arts"]
    assert "ticketed" in c["general_tags"] and "free" not in c["general_tags"]


# --- feed filters ---------------------------------------------------------------

def test_feed_filters_or_within_a_kind_and_and_across_kinds(client, auth, ingest):
    t = local_start(weekday=1, hour=12)
    career_free, arts_free, arts_paid = ingest(
        make_event(t, category="career", tags=["free", "networking"]),
        make_event(t, category="other", tags=["exhibitions", "free"]),
        make_event(t, category="other", tags=["exhibitions", "ticketed"]),
    )
    assert feed_ids(client, auth, category="career") & {career_free, arts_free, arts_paid} == {career_free}
    assert feed_ids(client, auth, category=["career", "arts"]) >= {career_free, arts_free, arts_paid}
    assert feed_ids(client, auth, subcategory="exhibition") & {career_free, arts_free, arts_paid} == {arts_free, arts_paid}
    assert feed_ids(client, auth, category="arts", tag="free") & {career_free, arts_free, arts_paid} == {arts_free}
    assert feed_ids(client, auth, tag="free") >= {career_free, arts_free}
    assert feed_ids(client, auth, category="no-such-category") == set()


def test_tag_counts_cover_upcoming_visible_events_only(client, auth, admin, ingest):
    def count():
        body = client.get("/tags", headers=auth).json()
        return next(s for c in body["categories"] for s in c["subcategories"] if s["slug"] == "thesis-defense")["count"]

    before = count()
    shown, hidden = ingest(make_event(local_start(weekday=1, hour=12), tags=["thesis-defense"]),
                           make_event(local_start(weekday=1, hour=12), tags=["thesis-defense"]))
    assert count() == before + 2
    client.patch(f"/admin/events/{hidden}", json={"hidden": True}, headers=admin)
    assert count() == before + 1


# --- admin overrides ------------------------------------------------------------

def test_admin_tag_overrides_apply_on_top_and_survive_reingest(client, auth, admin, ingest):
    event = make_event(local_start(weekday=1, hour=18), category="career", tags=["free", "info-session"])
    (event_id,) = ingest(event)

    response = client.put(f"/admin/events/{event_id}/tags", json={
        "categories": ["social", "career"],
        "subcategories": ["networking"],
        "general_tags": ["food-provided", "evening"],
    }, headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["category"] == "social" and body["categories"] == ["social", "career"]
    assert body["subcategories"] == ["networking"] and set(body["general_tags"]) == {"food-provided", "evening"}
    assert set(body["tag_overrides"]["add"]) == {"social", "networking", "food-provided"}
    assert set(body["tag_overrides"]["remove"]) == {"free", "info-session"}

    c = card(client, auth, event_id)
    assert c["category"] == "social" and c["subcategories"] == ["networking"]
    assert feed_ids(client, auth, category="social") >= {event_id}
    assert event_id not in feed_ids(client, auth, tag="free")

    # The source re-publishes; the rules run again; the admin's decisions hold.
    ingest(event)
    c = card(client, auth, event_id)
    assert c["category"] == "social" and "free" not in c["general_tags"] and "food-provided" in c["general_tags"]

    # Back to automatic.
    body = client.delete(f"/admin/events/{event_id}/tags", headers=admin).json()
    assert body["tag_overrides"] == {"add": [], "remove": []}
    c = card(client, auth, event_id)
    assert c["category"] == "career" and c["subcategories"] == ["info-session"] and "free" in c["general_tags"]


def test_admin_can_change_only_the_primary_category(client, auth, admin, ingest):
    (event_id,) = ingest(make_event(local_start(weekday=1, hour=12), category="academic", tags=["music"]))
    assert card(client, auth, event_id)["categories"] == ["academic", "arts"]
    assert card(client, auth, event_id)["general_tags"] == ["afternoon"]   # noon, on a weekday
    body = client.put(f"/admin/events/{event_id}/tags", json={
        "categories": ["arts", "academic"], "subcategories": ["music-concert"], "general_tags": ["afternoon"],
    }, headers=admin).json()
    assert body["category"] == "arts" and body["categories"] == ["arts", "academic"]
    assert body["tag_overrides"] == {"add": ["arts"], "remove": []}


def test_admin_tag_overrides_are_validated(client, admin, ingest):
    (event_id,) = ingest(make_event(local_start(weekday=1, hour=12)))
    bad = [
        {"categories": ["career"], "subcategories": ["no-such-tag"]},
        {"categories": ["career"], "subcategories": ["exhibition"]},            # belongs to arts
        {"categories": ["networking"]},                                        # a subcategory, not a category
        {"categories": ["career", "arts", "social"]},                          # at most two
        {"categories": []},                                                    # at least one
        {"categories": ["career"], "general_tags": ["free", "free"]},          # listed twice
        {"categories": ["career"], "keywords": ["x"]},                         # not part of this body
    ]
    for body in bad:
        response = client.put(f"/admin/events/{event_id}/tags", json=body, headers=admin)
        assert response.status_code == 422, (body, response.text)
    assert client.put("/admin/events/999999999/tags", json={"categories": ["career"]}, headers=admin).status_code == 404
    # Our own checks answer like the profile's: {path, message}, naming the field and place.
    detail = client.put(f"/admin/events/{event_id}/tags", headers=admin, json={
        "categories": ["career"], "subcategories": ["no-such-tag", "exhibition"], "general_tags": ["free", "free"],
    }).json()["detail"]
    assert detail == [
        {"path": ["subcategories", 0], "message": "unknown tag 'no-such-tag'"},
        {"path": ["subcategories", 1],
         "message": "subcategory 'exhibition' belongs to 'arts', which is not one of the chosen categories"},
        {"path": ["general_tags", 1], "message": "'free' is listed twice"},
    ]


def test_field_override_of_category_feeds_the_rules(client, auth, admin, ingest):
    (event_id,) = ingest(make_event(local_start(weekday=1, hour=12), category="academic"))
    assert card(client, auth, event_id)["category"] == "academic"
    client.put(f"/admin/events/{event_id}/overrides", json={"category": "social"}, headers=admin)
    assert card(client, auth, event_id)["categories"] == ["social"]
    client.delete(f"/admin/events/{event_id}/overrides", headers=admin)
    assert card(client, auth, event_id)["categories"] == ["academic"]
