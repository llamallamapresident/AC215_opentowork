"""Structured sources, against saved real responses (tests/data, fetched 2026-10-12..15).

hbs.html is the page llm-service/eval labelled from HBS's own JSON-LD
(llm-service/eval/labels/hbs.json); the expectations below are those labels.
"""
import pytest

from conftest import TZ, check_all, doc, load, utc
from normalize import Candidate, make_external_id, parse_time, to_event
from parsers import ics, jsonld, localist, tribe, trumba


# -- JSON-LD: hand-checked against the publisher's markup ---------------------

HBS_EXPECTED = {
    "Harvard Business School Campus Tours": ("2026-10-15T10:00:00-04:00", "2026-10-15T11:00:00-04:00"),
    "Energy and Climate Conference 2026: Powering a Resilient Future":
        ("2026-11-08T08:00:00-05:00", "2026-11-08T17:00:00-05:00"),
    "Entrepreneurship Conference 2026 at Harvard Business School":
        ("2026-11-22T08:00:00-05:00", "2026-11-22T19:00:00-05:00"),
    # A bare date in the markup: an all-day event, no invented time of day.
    "Worldwide Week at Harvard: October 11–17, 2026": ("2026-10-12T00:00:00-04:00", None),
    "MBA Program Open House": ("2026-10-16T15:00:00-04:00", "2026-10-16T17:00:00-04:00"),
}


def test_hbs_jsonld_matches_labels(event_schema):
    candidates = jsonld.parse(load("hbs.html"), "https://events.hbs.edu/")
    verdicts = check_all(candidates, event_schema, utc(2026, 10, 12, 12), source_id="harvard_hbs")
    assert all(v.accepted for v in verdicts), [v.reasons for v in verdicts if not v.accepted]

    got = {v.record["title"]: (v.record["start_time"], v.record.get("end_time")) for v in verdicts}
    assert got == HBS_EXPECTED

    tours = next(v.record for v in verdicts if v.record["title"].startswith("Harvard Business School Campus"))
    assert tours["location"]["name"] == "Baker Library | Bloomberg Center"
    assert tours["location"]["lat"] == 42.3678
    assert tours["source_url"] == "https://events.hbs.edu/event/harvard_business_school_campus_tours"
    assert tours["external_id"] == "https://events.hbs.edu/event/harvard_business_school_campus_tours@2026-10-15"
    week = next(v.record for v in verdicts if v.record["title"].startswith("Worldwide Week"))
    assert "all-day" in week["tags"]


# -- Localist API -----------------------------------------------------------

def test_localist_api(event_schema):
    now = utc(2026, 10, 14, 12)
    candidates = localist.parse([doc("localist_seas.json", "https://events.seas.harvard.edu/api/2/events", "json")], now)
    assert candidates
    verdicts = check_all(candidates, event_schema, now, source_id="harvard_seas")
    accepted = [v.record for v in verdicts if v.accepted]
    assert accepted, [v.reasons for v in verdicts]

    mlk = next(r for r in accepted if "Martin Luther King" in r["title"])
    assert mlk["external_id"] == "localist-54106960407374"
    assert mlk["start_time"] == "2026-10-15T17:30:00-04:00"
    assert mlk["category"] == "academic"          # event type "Colloquia / Seminar / Lecture"
    assert mlk["location"]["lat"] == 42.37439
    assert mlk["source_url"].startswith("https://events.seas.harvard.edu/event/")
    assert mlk["confidence"] >= 0.9


def test_localist_api_url_keeps_filters():
    url = localist.api_url("https://calendar.mit.edu/api/2/events?type=123", page=2, days=30)
    assert url.startswith("https://calendar.mit.edu/api/2/events?")
    assert "type=123" in url and "page=2" in url and "pp=100" in url
    assert localist.api_url("https://events.seas.harvard.edu/", 1, 90).startswith(
        "https://events.seas.harvard.edu/api/2/events?days=90")


# -- Trumba (Harvard Gazette) -----------------------------------------------

def test_trumba_joins_offsets_and_reads_custom_fields(event_schema):
    now = utc(2026, 10, 15, 4)
    candidates = trumba.parse(doc("trumba_gazette.json", "https://www.trumba.com/calendars/gazette.json", "json"))
    verdicts = check_all(candidates, event_schema, now, source_id="harvard_gazette")
    accepted = [v.record for v in verdicts if v.accepted]
    assert len(accepted) >= 10, [v.reasons for v in verdicts if not v.accepted]

    iran = next(r for r in accepted if r["title"] == "From Iran: A Visual Testimony")
    assert iran["external_id"] == "trumba-202072429"
    assert iran["start_time"] == "2026-05-15T09:00:00-04:00"   # ongoing exhibition: kept, it ends in 2027
    assert iran["source_url"] == "https://peabody.harvard.edu/iran-visual-testimony"
    assert iran["location"]["name"].startswith("Peabody Museum")
    assert "exhibition" in iran["tags"] and "in-person" in iran["tags"]   # Gazette "Exhibitions", mapped
    assert iran["image_url"].startswith("https://www.trumba.com/i/")


def test_trumba_keeps_earliest_occurrence_per_event():
    a = {"eventID": 1, "title": "Exhibit", "startDateTime": "2026-10-20T10:00:00", "startTimeZoneOffset": "-0400"}
    b = dict(a, startDateTime="2026-10-16T10:00:00")
    import json
    from fetch import Document
    parsed = trumba.parse(Document("u", json.dumps([a, b]), "json"))
    assert [c.start for c in parsed] == ["2026-10-16T10:00:00-04:00"]


# -- Tribe (WordPress The Events Calendar) -----------------------------------

def test_tribe_uses_utc_times_in_event_zone(event_schema):
    now = utc(2026, 10, 13, 12)
    candidates = tribe.parse([doc("tribe_hsph.json", "https://hsph.harvard.edu/wp-json/tribe/events/v1/events", "json")])
    verdicts = check_all(candidates, event_schema, now, source_id="harvard_hsph")
    accepted = [v.record for v in verdicts if v.accepted]
    assert len(accepted) == 3, [v.reasons for v in verdicts]
    first = next(r for r in accepted if r["title"].startswith("Research Updates"))
    assert first["title"] == "Research Updates – McNamara Lab/Neafsey Lab"   # &#8211; decoded
    assert first["start_time"] == "2026-10-14T12:00:00-04:00"
    assert first["external_id"] == "tribe-111350099999"
    assert first["location"]["name"] == "FXB 301"


# -- ICS (Harvard Library LibCal) ----------------------------------------------

def test_ics_feed(event_schema):
    now = utc(2026, 9, 10, 12)
    candidates = ics.parse(doc("libcal.ics", "https://libcal.library.harvard.edu/ical_subscribe.php", "ics"))
    assert len(candidates) == 6
    verdicts = check_all(candidates, event_schema, now, source_id="harvard_library")
    accepted = [v.record for v in verdicts if v.accepted]
    assert len(accepted) == 6, [v.reasons for v in verdicts]
    carpentry = next(r for r in accepted if r["title"] == "Data Carpentry")
    assert carpentry["start_time"] == "2026-09-11T09:00:00-04:00"    # 13:00Z shown in Boston time
    assert carpentry["external_id"] == "ics-LibCal-15049-17204614"


# -- normalization ------------------------------------------------------------

def test_wall_clock_time_gets_correct_dst_offset():
    # The eval's one real model error: 4 Nov 2026 is after DST ends, so -05:00, not -04:00.
    dt, _ = parse_time("2026-11-04T18:00", TZ, trust_offset=False)
    assert dt.isoformat() == "2026-11-04T18:00:00-05:00"
    dt, _ = parse_time("2026-10-28T18:00", TZ, trust_offset=False)
    assert dt.isoformat() == "2026-10-28T18:00:00-04:00"
    # A model that adds an offset anyway is ignored; a publisher's offset is kept.
    dt, _ = parse_time("2026-11-04T18:00:00-04:00", TZ, trust_offset=False)
    assert dt.isoformat() == "2026-11-04T18:00:00-05:00"
    dt, _ = parse_time("2026-11-04T23:00:00Z", TZ, trust_offset=True)
    assert dt.isoformat() == "2026-11-04T18:00:00-05:00"


def test_multi_day_rule():
    from datetime import datetime
    from normalize import is_multi_day

    def md(start, end):
        return is_multi_day(datetime.fromisoformat(start), datetime.fromisoformat(end) if end else None)

    assert md("2026-10-13T00:00:00-04:00", "2026-10-17T00:00:00-04:00")       # World Mental Health Week
    assert not md("2026-10-15T00:00:00-04:00", "2026-10-16T00:00:00-04:00")   # one all-day: midnight is exclusive
    assert md("2026-10-29T09:00:00-04:00", "2026-10-30T17:00:00-04:00")       # two-day conference
    assert not md("2026-10-29T21:00:00-04:00", "2026-10-30T01:00:00-04:00")   # overnight party
    assert not md("2026-10-29T09:00:00-04:00", None)


def test_external_id_without_url_is_a_stable_hash():
    c = Candidate(method="llm", title="Resume Review", start="2026-10-20T12:00")
    start, _ = parse_time(c.start, TZ, trust_offset=False)
    first = make_external_id(c, start, TZ)
    assert first.startswith("h-") and first == make_external_id(c, start, TZ)
    other = Candidate(method="llm", title="Cover Letter Review", start="2026-10-20T12:00")
    assert make_external_id(other, start, TZ) != first


def test_end_before_start_is_dropped_with_warning():
    c = Candidate(method="jsonld", title="Talk", start="2026-10-20T12:00:00-04:00", end="2026-10-20T11:00:00-04:00")
    record = to_event(c, source_id="s", listing_url="https://x.edu", tz=TZ, default_category=None,
                      extracted_at="2026-10-15T00:00:00+00:00")
    assert "end_time" not in record and c.warnings
    assert record["confidence"] < 0.95


def test_all_day_event_counts_until_the_end_of_its_day(event_schema):
    # Found end to end: at 01:00 on 15 Oct, a date-only event on 14 Oct was rejected as
    # "already over" because its 00:00 start was more than PAST_DAYS (1) ago.
    now = utc(2026, 10, 15, 5)
    candidates = [
        Candidate(method="llm", title="Coffee chats", start="2026-10-14"),
        Candidate(method="llm", title="Older chats", start="2026-10-12"),
    ]
    verdicts = check_all(candidates, event_schema, now)
    assert [v.accepted for v in verdicts] == [True, False]


def test_cancelled_and_past_events_are_rejected(event_schema):
    now = utc(2026, 10, 15)
    candidates = [
        Candidate(method="jsonld", title="Cancelled talk", start="2026-10-20T12:00:00-04:00", cancelled=True),
        Candidate(method="jsonld", title="Old talk", start="2026-09-01T12:00:00-04:00"),
        Candidate(method="jsonld", title="Far talk", start="2028-09-01T12:00:00-04:00"),
        Candidate(method="jsonld", title="Good talk", start="2026-10-20T12:00:00-04:00"),
        Candidate(method="jsonld", title="Good talk", start="2026-10-20T12:00:00-04:00"),
    ]
    verdicts = check_all(candidates, event_schema, now)
    assert [v.accepted for v in verdicts] == [False, False, False, True, False]
    assert "cancelled" in verdicts[0].reasons[0]
    assert "already over" in verdicts[1].reasons[0]
    assert "far ahead" in verdicts[2].reasons[0]
    assert "duplicate" in verdicts[4].reasons[0]


def test_one_page_under_two_spellings_is_one_event():
    """HKS links some events as /index%2Ephp/events/x and as /events/x, the same Drupal
    page; the model copies whichever the listing had. Both must make the same id."""
    from normalize import canonical_url

    plain = "https://www.hks.harvard.edu/events/stone-inequality-seminar"
    for spelling in ("https://www.hks.harvard.edu/index%2Ephp/events/stone-inequality-seminar",
                     "https://www.hks.harvard.edu/index.php/events/stone-inequality-seminar/",
                     "https://www.hks.harvard.edu/events/stone%2Dinequality%2Dseminar"):
        assert canonical_url(spelling) == plain
    # Escapes that change the meaning stay, and a bare /index.php is a page of its own.
    assert canonical_url("https://example.edu/a%2Fb") == "https://example.edu/a%2Fb"
    assert canonical_url("https://example.edu/index.php") == "https://example.edu/index.php"


def test_an_all_day_event_over_several_days_keeps_its_last_day():
    # Found by extractor/eval: "Exhibition, November 16 – December 18" came back from the
    # model as two bare dates, and the end was dropped, leaving a one-day event.
    from zoneinfo import ZoneInfo
    from normalize import Candidate, to_event
    tz = ZoneInfo("America/New_York")
    record = to_event(Candidate(method="llm", title="Exhibition: Maps", start="2026-11-16", end="2026-12-18"),
                      source_id="x", listing_url="https://x.edu/", tz=tz, default_category=None,
                      extracted_at="2026-11-11T00:00:00-05:00")
    assert record["start_time"] == "2026-11-16T00:00:00-05:00"
    assert record["end_time"] == "2026-12-19T00:00:00-05:00"          # exclusive: through Dec 18
    assert {"all-day", "multi-day"} <= set(record["tags"])
    one_day = to_event(Candidate(method="llm", title="Open House", start="2026-11-16", end="2026-11-16"),
                       source_id="x", listing_url="https://x.edu/", tz=tz, default_category=None,
                       extracted_at="2026-11-11T00:00:00-05:00")
    assert one_day.get("end_time") is None and "multi-day" not in one_day["tags"]


@pytest.mark.parametrize("title, rejected", [
    ("Museums Closed", True),                                   # Harvard Art Museums, Veterans Day
    ("Department Closed for Thanksgiving", True),
    ("Libraries closed (Veterans Day)", True),
    ("Fashion Scholarship Fund Competition [Submission Deadline]", True),
    ("Fellowship Applications Due", True),
    ("No classes – Thanksgiving", True),
    ("Closed Loop Recycling Talk", False),
    ("Workshop on closed captioning", False),
    ("Beat the Deadline: Thesis Bootcamp", False),
    ("Applications of AI in Medicine", False),
])
def test_closures_and_deadlines_are_not_events(title, rejected):
    from validate import NOT_AN_EVENT
    assert bool(NOT_AN_EVENT.search(title)) is rejected
