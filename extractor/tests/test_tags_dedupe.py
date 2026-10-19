"""Tags and dedupe, on cases taken from the live feeds on 2026-10-15."""
from dedupe import CrossSourceIndex, collapse_series
from tags import MAX_TAGS, tag_event


def tags(title, description=None, labels=(), existing=()):
    return tag_event(title=title, description=description, labels=list(labels), existing=list(existing))


# -- tags ---------------------------------------------------------------------

def test_format_topic_audience_and_logistics():
    got = tags("Founder Clinic: Customer Discovery Workshop",
               "Hands-on session for undergraduates. Lunch will be provided. Registration required.",
               existing=["in-person"])
    assert got[:2] == ["workshop", "entrepreneurship"]
    for tag in ("undergraduates", "free-food", "registration-required", "in-person"):
        assert tag in got


def test_source_labels_map_into_the_vocabulary_not_through_it():
    # Gazette classifications: matched against the vocabulary, never kept as raw chips.
    got = tags("Canada Seminar", labels=["Humanities", "Social Sciences", "Special Events", "OSRDS"],
               existing=["Humanities", "Social Sciences", "Special Events", "OSRDS", "in-person"])
    assert "seminar" in got and "humanities" in got and "social-sciences" in got
    assert not {"special-events", "osrds", "social"} & set(got)


def test_model_keywords_are_kept_as_flavor():
    got = tags("Growth and Structural Transformation in Morocco", existing=["growth", "morocco", "economics"])
    assert "economics" in got and "global" in got
    assert "morocco" in got or "growth" in got


def test_description_needs_two_mentions_to_add_a_topic():
    bio = "Professor of mechanical design. She received her PhD from MIT."
    got = tags("Mechanics for Plastics Circularity", bio)
    assert "design" not in got           # one passing mention
    assert "phd-students" not in got     # a bio is not an audience
    assert "climate" not in got


def test_contradictions_resolved_and_capped():
    got = tags("Concert", "Tickets required, $15. Free and open to the public. Walk-ins welcome. "
               "Registration required.", existing=["free"])
    assert "ticketed" in got and "free" not in got
    assert "registration-required" in got and "walk-in" not in got
    assert len(tags("AI ML data science policy law medicine climate economics history music film "
                    "lecture workshop panel networking", existing=["virtual", "free", "all-day"])) == MAX_TAGS


def test_free_food_in_its_many_phrasings():
    # Missed before 2026-10-15; each one is a live event.
    for title, description in [
        ("ESE Ice Cream Social", "Mingle with fellow Environmental Science and Engineering students."),
        ("Harvard Football Fall Fest", "Harvard Athletics is teaming up with Food Truck Festivals of America."),
        ("Election Night in the Forum", "Food and beverages will be available throughout the evening."),
        ("Teach for America: Lunch & Learn", None),
        ("Data Donuts: How Can We Measure Housing Affordability?", None),
        ("Debate, Debrief, and Dessert", "A conversation on foreign policy."),
        ("Lime Connect: Networking Reception for Business Careers", None),
        ("Winship Lecture", "Afterwards, join us for the opening reception in the Houghton lobby."),
        ("Jodidi Lecture", "There will be a public viewing of the exhibition and reception before the lecture."
                           " The talk is followed by a short reception."),
    ]:
        assert "free-food" in tags(title, description), title


def test_free_food_at_the_end_of_a_long_abstract():
    abstract = "We present Cedar, a policy language. " * 60 + "There will be refreshments before the talk."
    assert "free-food" in tags("Cedar: A Language for Expressive, Fast, Safe, and Analyzable Authorization", abstract)


def test_not_free_food():
    for title, description in [
        ("KKR 2026 Harvard College Coffee Chats", None),
        ("Lunchtime Recital", "Organist Alessandro Bianchi."),
        ("Cooking Up Change", "The exhibition highlights the intersection of foodways and community advocacy."),
        ("Darwin in America", "On the reception of evolutionary theory in nineteenth-century America."),
        ("Privacy Seminar", "How third-party cookies track you across the web."),
    ]:
        assert "free-food" not in tags(title, description), title


def test_feel_free_is_not_free():
    assert "free" not in tags("Office Hours", "Feel free to drop by with questions.")


# -- dedupe -------------------------------------------------------------------

def record(title, start, source="harvard_gazette", location="Peabody Museum", ext=None, tags=("tour",), end=None):
    return {"source_id": source, "external_id": ext or f"{title}-{start}", "title": title,
            "start_time": start, "end_time": end, "location": {"name": location}, "tags": list(tags),
            "description": "A museum event."}


def test_daily_series_collapses_to_next_occurrence_with_stable_id():
    days = [record("Morning Prayers", f"2026-10-{d}T09:00:00-04:00") for d in range(15, 25)]
    kept, dropped = collapse_series(list(reversed(days)))
    assert len(kept) == 1 and len(dropped) == 9
    first = kept[0]
    assert first["start_time"] == "2026-10-15T09:00:00-04:00"
    assert "recurring" in first["tags"]
    assert first["external_id"].startswith("series-")
    assert "Also on Fri Oct 16" in first["description"] and "3 more dates through Sat Oct 24" in first["description"]

    # A week later the first days have passed: same series, same row.
    later, _ = collapse_series([record("Morning Prayers", f"2026-10-{d}T09:00:00-04:00")
                                for d in range(20, 25)])
    assert later[0]["external_id"] == first["external_id"]


def test_same_title_at_different_venues_is_not_a_series():
    kept, dropped = collapse_series([record("Peabody Museum Tours", "2026-10-16T10:00:00-04:00", location="Peabody"),
                                     record("Peabody Museum Tours", "2026-10-16T10:00:00-04:00", location="Online")])
    assert len(kept) == 2 and not dropped


def test_one_venue_written_two_ways_is_still_one_event_or_series():
    # SEAS listed Venturing@Harvard twice at the same time; the Gazette wrote the
    # Peabody's address two ways across one series of tours.
    kept, dropped = collapse_series([
        record("Venturing@Harvard", "2026-10-28T16:30:00-04:00", location="Gordon Hall"),
        record("Venturing@Harvard", "2026-10-28T16:30:00-04:00", location="Gordon Hall, 106 Waterhouse"),
        record("Peabody Museum Tours", "2026-10-16T14:00:00-04:00", location="Peabody Museum of Archaeology"),
        record("Peabody Museum Tours", "2026-10-18T11:00:00-04:00", location="Peabody Museum, 11 Divinity Ave"),
    ])
    assert [r["title"] for r in kept] == ["Peabody Museum Tours", "Venturing@Harvard"]
    assert "Also on Sun Oct 18." in kept[0]["description"]
    assert "Also on" not in kept[1]["description"]
    assert any("listed twice" in reason for _, reason in dropped)


def test_two_sessions_on_one_day_list_their_times():
    kept, _ = collapse_series([record("Lab-2-Market Office Hours", "2026-11-05T12:00:00-05:00"),
                               record("Lab-2-Market Office Hours", "2026-11-05T16:00:00-05:00"),
                               record("Lab-2-Market Office Hours", "2026-12-03T12:00:00-05:00")])
    assert "Also on Thu Nov 5 4:00 PM, Thu Dec 3." in kept[0]["description"]


def test_cross_source_copy_dropped_from_the_later_source():
    index = CrossSourceIndex()
    seas = record("Weaving Wonder: Human Flourishing", "2026-10-21T12:00:00-04:00", source="harvard_seas")
    kept, dropped = index.filter([seas])
    assert kept == [seas] and not dropped
    gazette = record("Weaving Wonder:  human flourishing", "2026-10-21T16:00:00+00:00", source="harvard_gazette")
    other = record("Something Else", "2026-10-21T16:00:00+00:00", source="harvard_gazette")
    kept, dropped = index.filter([gazette, other])
    assert kept == [other]
    assert dropped[0][1] == "same event already posted from harvard_seas"


def test_all_day_occurrences_merge_into_one_multi_day_span():
    # Worldwide Week: the Gazette publishes one all-day record per day.
    days = [record("Worldwide Week at Harvard 2026", f"2026-10-{d}T00:00:00-04:00",
                   tags=["global", "all-day"], end=f"2026-10-{d + 1}T00:00:00-04:00") for d in range(13, 18)]
    kept, dropped = collapse_series(days)
    assert len(kept) == 1 and len(dropped) == 4
    span = kept[0]
    assert (span["start_time"], span["end_time"]) == ("2026-10-13T00:00:00-04:00", "2026-10-18T00:00:00-04:00")
    assert span["tags"][0] == "multi-day" and "recurring" not in span["tags"]
    assert "Open on" not in span["description"]          # unbroken run: the range says it all


def test_span_keeps_the_latest_end_not_the_last_occurrences():
    whole = record("From Iran: A Visual Testimony", "2026-05-15T09:00:00-04:00",
                   tags=["exhibition"], end="2027-03-21T17:00:00-04:00")
    daily = [record("From Iran: A Visual Testimony", f"2026-10-{d}T09:00:00-04:00",
                    tags=["exhibition"], end=f"2026-10-{d}T17:00:00-04:00") for d in (15, 16)]
    span = collapse_series([whole] + daily)[0][0]
    assert (span["start_time"], span["end_time"]) == ("2026-05-15T09:00:00-04:00", "2027-03-21T17:00:00-04:00")
    assert "Open on" not in span["description"]   # the long record says nothing about closed days


def test_exhibition_with_closed_days_says_so():
    days = [record("Bruce Armitage - A Maker's Journey", f"2026-10-{d}T10:00:00-04:00",
                   tags=["exhibition"], end=f"2026-10-{d}T17:00:00-04:00") for d in (15, 16, 17, 20, 21)]
    span = collapse_series(days)[0][0]
    assert span["end_time"] == "2026-10-21T17:00:00-04:00"
    assert "Open on 5 days between Thu Oct 15 and Wed Oct 21." in span["description"]
