"""geocode.py: coordinates for event places, with no network.

httpx.MockTransport plays Google's Geocoding API, OpenStreetMap's Nominatim and
the gateway (for the model's reading of a venue).
"""
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import config
from geocode import HARVARD_YARD, Geocoder, building_names, is_online, km, names_match

NOW = datetime(2026, 11, 11, 12, tzinfo=timezone.utc)
SCIENCE_CENTER = (42.37641, -71.11660)
SEVER = (42.3744, -71.1155)


def google_result(lat, lng, *, kind="ROOFTOP", types=("premise",), partial=False):
    return {"geometry": {"location": {"lat": lat, "lng": lng}, "location_type": kind},
            "types": list(types), "formatted_address": "1 Oxford St, Cambridge, MA 02138, USA",
            **({"partial_match": True} if partial else {})}


def osm(name, lat, lng, addresstype="building", type_="university", category="building"):
    return {"name": name, "lat": str(lat), "lon": str(lng), "addresstype": addresstype, "type": type_,
            "category": category, "display_name": f"{name}, Cambridge, MA"}


class FakeGeo:
    """google: query -> results (or a status string); osm: query -> results; model: the venue reading."""

    def __init__(self, *, google=None, osm=None, model=None, mode="proxy"):
        self.google, self.osm, self.model, self.mode = google or {}, osm or {}, model, mode
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        if url.startswith("https://maps.googleapis.com"):
            self.calls.append(f"google:{q['address']}")
            answer = self.google.get(q["address"], [])
            if isinstance(answer, str):
                return httpx.Response(200, json={"status": answer, "error_message": "API keys with referer "
                                                 "restrictions cannot be used with this API."})
            return httpx.Response(200, json={"status": "OK" if answer else "ZERO_RESULTS", "results": answer})
        if url.startswith("https://nominatim.openstreetmap.org"):
            self.calls.append(f"osm:{q['q']}")
            assert request.headers["User-Agent"].startswith("YardbirdBot")
            return httpx.Response(200, json=self.osm.get(q["q"], []))
        if url.endswith("/v1/chat/completions"):
            body = json.loads(request.content)
            self.calls.append("model:" + body["response_format"]["json_schema"]["name"])
            content = json.dumps(self.model or {"buildings": []})
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {}})
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(config, "NOMINATIM_INTERVAL_S", 0)


def geocoder(tmp_path, fake, key="test-key"):
    return Geocoder(tmp_path, httpx.Client(transport=httpx.MockTransport(fake)), mode=fake.mode,
                    api_key=key, now=NOW)


def event(name=None, address=None, tags=(), title="A talk"):
    return {"title": title, "source_url": "https://x.harvard.edu/events", "tags": list(tags),
            "location": {"name": name, "address": address, "lat": None, "lng": None}}


# -- reading venue strings ------------------------------------------------------------

@pytest.mark.parametrize("name, buildings", [
    ("Sever Hall 102", ["Sever Hall"]),
    ("Wexner 434A", ["Wexner"]),
    ("Science Center Hall C", ["Science Center"]),
    ("4th floor, Pierce Hall", ["Pierce Hall"]),
    ("CGIS Knafel K050", ["CGIS Knafel"]),
    ("SEC 1.321", ["SEC"]),
    ("Littauer L-332 Deland", ["Littauer", "Deland"]),
    ("Taubman building - T-G50 Harvard Kennedy School", ["Taubman building", "Harvard Kennedy School"]),
    ("Lamont Library - Media Lab Annex (room #310), Lamont Library", ["Lamont Library", "Media Lab Annex"]),
    ("Room 105", []),
    ("L-166", []),
])
def test_rooms_and_floors_are_removed(name, buildings):
    assert building_names(name) == buildings


def test_names_match_as_a_phrase():
    assert names_match("Wexner Building", "Leslie H. Wexner Building")
    assert names_match("Science Center", "Harvard Science Center")
    assert not names_match("Science Center", "Plasma Science and Fusion Center")   # MIT
    assert not names_match("Gutman Library", "Lamont Library")


# -- the lookup order -------------------------------------------------------------------

def test_an_address_is_geocoded_with_the_city_added(tmp_path):
    fake = FakeGeo(google={"124 Mount Auburn Street, Cambridge, MA": [google_result(42.3735, -71.1236)]})
    records = [event("HUIT", "124 Mount Auburn Street")]           # not Watertown's
    stats = geocoder(tmp_path, fake).fill(records)
    assert records[0]["location"]["lat"] == 42.3735 and stats.located == 1
    assert fake.calls == ["google:124 Mount Auburn Street, Cambridge, MA"]


def test_a_name_that_is_an_address_is_treated_as_one(tmp_path):
    fake = FakeGeo(google={"1 Oxford Street, Cambridge, MA": [google_result(*SCIENCE_CENTER)]})
    records = [event("1 Oxford Street")]
    geocoder(tmp_path, fake).fill(records)
    assert records[0]["location"]["lat"] == SCIENCE_CENTER[0]


def test_a_building_name_is_found_without_the_model(tmp_path):
    fake = FakeGeo(osm={"Sever Hall, Cambridge, MA": [osm("Sever Hall", *SEVER)]})
    records = [event("Sever Hall 102")]
    geocoder(tmp_path, fake, key="").fill(records)
    assert (records[0]["location"]["lat"], records[0]["location"]["lng"]) == SEVER
    assert fake.calls == ["osm:Sever Hall, Cambridge, MA"]


def test_the_model_names_the_building_when_the_text_alone_finds_nothing(tmp_path):
    hks = (42.3713, -71.1224)
    fake = FakeGeo(model={"buildings": ["Wexner Building", "Harvard Kennedy School"]},
                   osm={"Wexner Building, Cambridge, MA": [osm("Leslie H. Wexner Building", *hks)]})
    records = [event("Wexner 434A")]
    stats = geocoder(tmp_path, fake, key="").fill(records)
    assert records[0]["location"]["lat"] == hks[0] and stats.expanded == 1
    assert fake.calls == ["osm:Wexner, Cambridge, MA", "osm:Harvard Wexner",
                          "model:VenueReading", "osm:Wexner Building, Cambridge, MA"]
    assert records[0]["location"]["name"] == "Wexner 434A"         # the model's words are not written


def test_a_result_with_another_name_is_not_taken(tmp_path):
    fake = FakeGeo(osm={"Science Center, Cambridge, MA": [
        osm("Science Center Plaza", 42.3758, -71.1169, addresstype="pedestrian", category="highway"),
        osm("Plasma Science and Fusion Center", 42.3597, -71.0989, addresstype="office", type_="research")]})
    records = [event("Science Center")]
    stats = geocoder(tmp_path, fake, key="").fill(records)
    assert records[0]["location"]["lat"] is None and stats.missed == 1


def test_the_model_never_supplies_an_address(tmp_path):
    # Even if a model volunteered one, only building names are read from its answer.
    fake = FakeGeo(model={"buildings": ["Littauer Center"]},
                   google={"180 Cambridge Street, Cambridge, MA": [google_result(42.37, -71.08)]})
    records = [event("Littauer L-332 Deland")]
    geocoder(tmp_path, fake).fill(records)
    assert records[0]["location"]["lat"] is None
    assert not any("180 Cambridge" in c for c in fake.calls)
    assert "google:Littauer Center, Cambridge, MA" in fake.calls


def test_vague_hits_are_dropped(tmp_path):
    city = google_result(42.3736, -71.1097, kind="APPROXIMATE", types=("locality", "political"))
    street = google_result(42.3740, -71.1200, kind="GEOMETRIC_CENTER", types=("route",))
    fake = FakeGeo(google={"Cambridge": [city], "Brattle Street, Cambridge, MA": [street]})
    records = [event(address="Cambridge"), event(address="Brattle Street")]
    assert geocoder(tmp_path, fake).fill(records).missed == 2


def test_street_furniture_is_not_a_building(tmp_path):
    fake = FakeGeo(osm={"Harvard Kennedy School, Cambridge, MA": [
        osm("Bluebikes - Harvard Kennedy School at Bennett St", 42.372, -71.1218, addresstype="amenity",
            type_="bicycle_rental", category="amenity")]})
    records = [event("Harvard Kennedy School")]
    assert geocoder(tmp_path, fake, key="").fill(records).missed == 1


# -- providers ----------------------------------------------------------------------------

def test_a_refused_key_falls_back_to_openstreetmap_for_the_rest_of_the_run(tmp_path):
    fake = FakeGeo(google={"1 Oxford St, Cambridge, MA": "REQUEST_DENIED"},
                   osm={"1 Oxford St, Cambridge, MA": [osm("Science Center", *SCIENCE_CENTER)],
                        "45 Quincy St, Cambridge, MA": [osm("", 42.3735, -71.1144, addresstype="house")]})
    records = [event(address="1 Oxford St"), event(address="45 Quincy St")]
    stats = geocoder(tmp_path, fake).fill(records)
    assert stats.located == 2
    assert fake.calls == ["google:1 Oxford St, Cambridge, MA", "osm:1 Oxford St, Cambridge, MA",
                          "osm:45 Quincy St, Cambridge, MA"]


def test_a_far_away_match_is_dropped(tmp_path):
    fake = FakeGeo(google={"1 Oxford St, Cambridge, MA": [google_result(51.75, -1.25)]})   # Oxford, England
    records = [event(address="1 Oxford St")]
    assert geocoder(tmp_path, fake).fill(records).missed == 1


# -- what is left alone, cached and budgeted ---------------------------------------------

def test_online_events_and_existing_coordinates_are_left_alone(tmp_path):
    fake = FakeGeo()
    pinned = event(address="1 Oxford St")
    pinned["location"].update(lat=1.0, lng=2.0)
    records = [event("Online"), event("Zoom webinar"), event("Lamont", tags=["virtual"]), pinned]
    stats = geocoder(tmp_path, fake).fill(records)
    assert stats.skipped == 4 and fake.calls == []
    assert is_online(event("Online")) and not is_online(event("Online", address="1 Oxford St"))


def test_stub_mode_never_asks_the_model(tmp_path):
    fake = FakeGeo(mode="stub")
    geocoder(tmp_path, fake).fill([event("Some Hall")])
    assert fake.calls and not any(c.startswith("model") for c in fake.calls)


def test_answers_and_misses_are_cached(tmp_path):
    fake = FakeGeo(google={"1 Oxford St, Cambridge, MA": [google_result(*SCIENCE_CENTER)]})
    geocoder(tmp_path, fake).fill([event(address="1 Oxford St"), event(address="Nowhere")])
    calls = len(fake.calls)
    again = [event(address="1 Oxford St"), event(address="nowhere")]
    stats = geocoder(tmp_path, fake).fill(again)
    assert len(fake.calls) == calls                            # no new requests
    assert again[0]["location"]["lat"] == SCIENCE_CENTER[0] and stats.cached == 2


def test_lookup_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GEOCODE_MAX_LOOKUPS", 1)
    fake = FakeGeo()
    geocoder(tmp_path, fake).fill([event(address="1 Main St"), event(address="2 Main St")])
    assert fake.calls == ["google:1 Main St, Cambridge, MA"]


@pytest.mark.parametrize("text, query", [
    ("Hall A, 1 Oxford St., Cambridge", "1 Oxford St., Cambridge"),
    ("Harvard Kennedy School, 79 JFK St., Cambridge", "79 John F. Kennedy St., Cambridge"),
    ("Smith Campus Center, 1350 Mass Ave", "1350 Massachusetts Ave, Cambridge, MA"),
    ("124 Mount Auburn Street", "124 Mount Auburn Street, Cambridge, MA"),
    ("Boylston Hall, 1st floor, Harvard Yard, Cambridge", None),
    ("Boston", None),
])
def test_the_street_address_in_a_venue(text, query):
    from geocode import street_address
    assert street_address(text, "Cambridge, MA") == query


def test_a_city_alone_is_not_pinned(tmp_path):
    # "Boston" once matched a building named Boston in North Cambridge.
    fake = FakeGeo(osm={"Boston, Cambridge, MA": [osm("Boston", 42.39, -71.14)]})
    records = [event(address="Boston")]
    geocoder(tmp_path, fake, key="").fill(records)
    assert records[0]["location"]["lat"] is None
    assert not any(c.startswith("osm:") for c in fake.calls)


def test_a_geo_hint_moves_the_anchor_and_the_city(tmp_path):
    longwood = (42.3378, -71.1033)
    fake = FakeGeo(google={"77 Ave Louis Pasteur, Boston, MA": [google_result(*longwood)]})
    records = [event(address="77 Ave Louis Pasteur")]
    geocoder(tmp_path, fake).fill(records, geo_hint={"lat": 42.336, "lng": -71.105})
    assert records[0]["location"]["lat"] == longwood[0]
    assert 3 < km(HARVARD_YARD, longwood) < 6
