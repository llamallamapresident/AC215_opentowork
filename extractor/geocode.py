"""Coordinates for event places, so the frontend can put them on a map.

Runs after validation and dedupe, before posting: each accepted record whose
place has no lat/lng gets one, when it can be found with confidence. In order,
stopping at the first hit:

    1. the address, if the page gave one ("124 Mount Auburn St" gets the
       target's city added, or it lands in Watertown)
    2. the place's name, cleaned of rooms and floors ("Sever Hall 102" ->
       "Sever Hall"), looked up as a named building
    3. the building names the model reads in it ("Taubman building - T-G50
       Harvard Kennedy School" -> "Taubman Building", "Harvard Kennedy School"),
       looked up the same way

Online places, and records that already have coordinates, are left alone.

Why the model only names buildings and never gives an address: OpenStreetMap
knows campus buildings by name (Sever Hall, Widener, Lamont, the Wexner
Building), and a name lookup can be checked against the result's name. A model
asked for a street address sometimes invents a plausible one (it put Littauer
on "180 Cambridge Street"), which nothing can check.

A result is kept only when it is:

    precise   a building, an amenity or a street address, not a road, a
              plaza, a city or a postcode
    named     for a name lookup, the result's name contains the name asked
              for, as a phrase ("Science Center" does not match MIT's "Plasma
              Science and Fusion Center")
    near      within GEOCODE_MAX_KM of the target's geo_hint, or of Harvard
              Yard by default

A wrong pin is worse than no pin: the frontend keeps its Google Maps search
link for places without coordinates.

Providers: Google's Geocoding API when GEOCODING_API_KEY is set and Google
accepts it; otherwise (or once Google refuses the key, e.g. one restricted to
browser referrers) OpenStreetMap's Nominatim, which needs no key and allows one
request a second. Both are biased toward the target's area.

The model's text is never written into the record, only coordinates a geocoder
confirmed. Every answer, "not found" included, is cached by place in
CACHE_DIR/geocode/places.json; misses are retried after GEOCODE_RETRY_DAYS. At
most GEOCODE_MAX_LOOKUPS new places are looked up per run.
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

import config
from parsers import llm

log = logging.getLogger("extractor")

HARVARD_YARD = (42.3744, -71.1169)
_ONLINE = re.compile(r"\b(online|virtual|zoom|webinar|livestream|remote|teams)\b", re.I)

GOOGLE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

# Google: location types precise enough to pin, and result types that are only an area.
_GOOGLE_PRECISE = {"ROOFTOP", "RANGE_INTERPOLATED", "GEOMETRIC_CENTER"}
_GOOGLE_AREA = {"locality", "political", "postal_code", "administrative_area_level_1",
                "administrative_area_level_2", "country", "neighborhood", "sublocality", "route"}
_GOOGLE_PLACE = {"premise", "subpremise", "establishment", "point_of_interest", "university",
                 "library", "school", "museum"}
# OpenStreetMap: result kinds too vague to pin an event on, and street furniture that
# merely shares a building's name ("Bluebikes - Harvard Kennedy School").
_OSM_AREA = {"city", "town", "village", "suburb", "postcode", "county", "state", "country",
             "municipality", "neighbourhood", "quarter", "city_district", "region", "road",
             "pedestrian", "footway", "highway", "square", "residential", "hamlet"}
_OSM_FURNITURE = {"bicycle_rental", "parking", "parking_entrance", "bus_stop", "atm",
                  "vending_machine", "post_box", "charging_station", "bench", "waste_basket",
                  "bicycle_parking", "taxi", "platform", "stop_position"}

# Rooms, floors and hall letters, which no map knows: "Room 105", "Rm. 2-130",
# "(room #310)", "4th floor", "Hall C", and a trailing "102" or "434A" or "T-G50".
_ROOM = re.compile(
    r"\([^)]*\)"
    r"|\b(?:room|rm\.?|suite|ste\.?|floor|fl\.?|level)\s*#?\s*[\w.-]*\d[\w.-]*"
    r"|\b\d+(?:st|nd|rd|th)\s+floor\b"
    r"|\bhall\s+[A-Z]\b(?=\s*(?:,|$))"
    r"|(?:(?<=\s)|^)#?[A-Z]{0,2}-?[A-Z]?\d[\w.-]*(?=\s|,|$)",
    re.I)
# A street address: a house number, then a street ("1 Oxford St", "79 JFK St.", "77 Avenue
# Louis Pasteur"). Not "1st floor".
_STREET = re.compile(r"^(?:one|\d+[A-Z]?(?:-\d+)?)\s+(?!(?:st|nd|rd|th)\b)(?!floor\b)[A-Z]", re.I)
_STREET_SUFFIX = re.compile(r"\b(?:st|street|ave|avenue|rd|road|way|blvd|boulevard|pl|place|sq|square|dr|"
                            r"drive|ln|lane|ct|court|pkwy|parkway|terrace|ter)\.?$", re.I)
_ABBREVIATIONS = [(re.compile(r"\bJFK\b", re.I), "John F. Kennedy"),
                  (re.compile(r"\bMass\.?\s+Ave\b", re.I), "Massachusetts Ave")]
# Parts of a venue that are a city or region, never a building to look up.
_PLACE_WORDS = {"cambridge", "boston", "allston", "somerville", "brighton", "watertown", "longwood",
                "ma", "massachusetts", "usa", "united states", "harvard university", "harvard", "campus",
                "online", "tba", "tbd"}
_STATE = re.compile(r"\b(MA|Massachusetts|NY|CT|RI|NH|ME|VT|\d{5})\b")
_FILLER = {"the", "of", "and", "at", "a", "harvard", "university", "in"}

EXPAND_PROMPT = """An event's venue is written on its page as: "{name}"
Event: "{title}"
Organizer's page: {url}
The organizer is near {area}.

List the buildings this names, as they would be labelled on a map, with room
numbers, floors and hall letters left out. Most specific first; then, if there
is one, the larger school or complex it belongs to. Spell out abbreviations you
are sure of ("CGIS" -> "CGIS Knafel Building", "SEC" -> "Science and
Engineering Complex"). Example: for "Taubman building - T-G50 Harvard Kennedy
School" answer ["Taubman Building", "Harvard Kennedy School"]. Do not add
buildings that are not mentioned or clearly meant. Empty if it names no
building (e.g. "TBA", "Room 105")."""

EXPAND_SCHEMA = {
    "type": "object",
    "properties": {"buildings": {"type": "array", "items": {"type": "string"}}},
    "required": ["buildings"],
    "additionalProperties": False,
}


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def is_online(record: dict) -> bool:
    place = record.get("location") or {}
    return "virtual" in (record.get("tags") or []) or bool(
        _ONLINE.search(place.get("name") or "") and not place.get("address"))


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _ROOM.sub(" ", text)).strip(" ,-–—")


def street_address(text: str, city: str) -> str | None:
    """The geocodable street address in a venue or address string, or None.

    Starts at the part with the house number and adds the city when none is given:
        "Hall A, 1 Oxford St., Cambridge"  -> "1 Oxford St., Cambridge"
        "124 Mount Auburn Street"          -> "124 Mount Auburn Street, Cambridge, MA"
        "Boston", "Harvard Yard"           -> None (no street to find)
    """
    parts = [p.strip() for p in re.split(r"[,;|]", text) if p.strip()]
    for i, part in enumerate(parts):
        if _STREET.match(part):
            query = ", ".join(parts[i:])
            for pattern, full in _ABBREVIATIONS:
                query = pattern.sub(full, query)
            # The city and state come after the street ("Massachusetts Ave" is not a state).
            after = ", ".join(parts[i + 1:])
            has_city = _STATE.search(after) or any(
                re.search(rf"\b{re.escape(c)}\b", after, re.I) for c in ("cambridge", "boston", "allston",
                                                                         city.split(",")[0]))
            return query if has_city else f"{query}, {city}"
    return None


def building_names(name: str) -> list[str]:
    """The building names in a venue string, rooms removed, most specific first.

    "Sever Hall 102"                                  -> ["Sever Hall"]
    "Taubman building - T-G50 Harvard Kennedy School" -> ["Taubman building", "Harvard Kennedy School"]
    "Littauer L-332 Deland"                           -> ["Littauer", "Deland"]
    """
    # A removed room splits the name: what stood on either side were different things.
    cleaned = re.sub(r"\s+", " ", _ROOM.sub(" , ", name)).strip(" ,-–—")
    parts = [p for p in re.split(r"\s*(?:,|;|\s[-–—|]\s)\s*", cleaned) if p]
    out: list[str] = []
    for part in parts if len(parts) > 1 else [cleaned]:
        part = _clean(part)
        if (not _words(part) or part.lower() in _PLACE_WORDS or _STREET.match(part)
                or _STREET_SUFFIX.search(part) or part.lower() in {o.lower() for o in out}):
            continue
        out.append(part)
    return out


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER]


def names_match(asked: str, found: str) -> bool:
    """Whether a geocoder's result is the building asked for: one name contains the other as a phrase."""
    a, f = " ".join(_words(asked)), " ".join(_words(found))
    if not a or not f:
        return False
    return f" {a} " in f" {f} " or (len(f.split()) >= 2 and f" {f} " in f" {a} ")


@dataclass
class Hit:
    lat: float
    lng: float
    provider: str
    label: str = ""


@dataclass
class Stats:
    located: int = 0
    cached: int = 0
    missed: int = 0
    skipped: int = 0
    lookups: int = 0
    expanded: int = 0

    def summary(self) -> str:
        bits = [f"{self.located} placed on the map"]
        if self.cached:
            bits.append(f"{self.cached} from cache")
        if self.missed:
            bits.append(f"{self.missed} not found")
        if self.expanded:
            bits.append(f"{self.expanded} read by the model")
        return "geocoding: " + ", ".join(bits)


class Geocoder:
    def __init__(self, cache_root: Path, http: httpx.Client, *, mode: str | None,
                 api_key: str | None = None, now: datetime | None = None):
        self.http = http
        self.mode = mode
        self.api_key = config.GEOCODING_API_KEY if api_key is None else api_key
        self.google_ok = bool(self.api_key)
        self.now = now or datetime.now(timezone.utc)
        self.path = Path(cache_root) / "geocode" / "places.json"
        try:
            self.places: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.places = {}
        self.lookups = 0
        self._last_osm = 0.0

    # -- the pipeline's entry point ---------------------------------------------------

    def fill(self, records: list[dict], *, geo_hint=None) -> Stats:
        """Add lat/lng to the places in these records, in place."""
        stats = Stats()
        anchor, city = _anchor(geo_hint)
        for record in records:
            place = record.get("location")
            if (not place or place.get("lat") is not None or is_online(record)
                    or not (place.get("address") or place.get("name"))):
                stats.skipped += 1
                continue
            hit, from_cache = self._place(place, record, anchor, city, stats)
            stats.cached += from_cache
            if hit is None:
                stats.missed += 1
                continue
            place["lat"], place["lng"] = round(hit.lat, 6), round(hit.lng, 6)
            stats.located += 1
        self._save()
        stats.lookups = self.lookups
        return stats

    # -- one place ----------------------------------------------------------------------

    def _place(self, place: dict, record: dict, anchor, city: str, stats: Stats) -> tuple[Hit | None, bool]:
        address, name = place.get("address"), place.get("name")
        if not address and name and street_address(name, city):
            address = name.strip()
        key = _key(address or name or "", anchor)
        saved = self.places.get(key)
        if saved and (saved.get("lat") is not None or not self._stale(saved)):
            return (Hit(saved["lat"], saved["lng"], saved.get("provider", "cache"))
                    if saved.get("lat") is not None else None), True
        if self.lookups >= config.GEOCODE_MAX_LOOKUPS:
            return None, False
        self.lookups += 1

        hit, how = self._locate(address, name, record, anchor, city, stats)
        at = self.now.isoformat(timespec="seconds")
        self.places[key] = ({"lat": hit.lat, "lng": hit.lng, "provider": hit.provider, "via": how,
                             "label": hit.label, "at": at} if hit else {"lat": None, "at": at})
        return hit, False

    def _locate(self, address, name, record, anchor, city, stats) -> tuple[Hit | None, str]:
        # 1. The street address in the page's address, if it has one.
        query = street_address(address or "", city)
        if query:
            hit = self._geocode(query, anchor)
            if hit:
                return hit, "address"
        # 2. The buildings named in the venue (or in the address, when that is all there
        #    is: "Harvard Kennedy School, 79 JFK St."), looked up as named buildings.
        text = name or address
        if not text:
            return None, ""
        tried: set[str] = set()
        buildings = building_names(text)
        for building in buildings[:3]:
            hit = self._building(building, anchor, city, tried)
            if hit:
                return hit, "name"
        # 3. The buildings the model reads in it, checked the same way. The model is never
        #    asked for a street address: it invents plausible ones (Littauer -> "180
        #    Cambridge Street"), and an invented address cannot be checked; a name can.
        #    Not asked when nothing but a street, a city or a room is left ("L-166").
        answer = self._expand(text, record, city) if buildings else None
        if answer:
            stats.expanded += 1
            for building in (answer.get("buildings") or [])[:3]:
                hit = self._building(_clean(building), anchor, city, tried)
                if hit:
                    return hit, "model building"
        return None, ""

    def _building(self, building: str, anchor, city: str, tried: set[str]) -> Hit | None:
        """A named building near the anchor: "<name>, <city>", then "Harvard <name>" on campus."""
        if not _words(building):
            return None
        queries = [f"{building}, {city}"]
        if anchor == HARVARD_YARD and "harvard" not in building.lower():
            queries.append(f"Harvard {building}")
        for query in queries:
            if query.lower() in tried:
                continue
            tried.add(query.lower())
            hit = self._geocode(query, anchor, name=building)
            if hit:
                return hit
        return None

    def _stale(self, saved: dict) -> bool:
        try:
            at = datetime.fromisoformat(saved["at"])
        except (KeyError, ValueError):
            return True
        return self.now - at > timedelta(days=config.GEOCODE_RETRY_DAYS)

    def _expand(self, name: str, record: dict, area: str) -> dict | None:
        """The model's reading of a venue string: {buildings, address, sure}, or None."""
        if self.mode == "stub" and not config.LLM_ALLOW_STUB:
            return None
        try:
            content, _, _ = llm._chat([
                {"role": "system", "content": "You read event venues. You answer only with what the "
                                              "text says or what you are certain of."},
                {"role": "user", "content": EXPAND_PROMPT.format(
                    name=name, title=record.get("title", ""), url=record.get("source_url", ""), area=area)},
            ], "VenueReading", EXPAND_SCHEMA, self.http)
        except llm.LLMError as exc:
            log.info("venue reading failed for %r: %s", name, exc)
            return None
        return content if isinstance(content, dict) else None

    # -- providers ----------------------------------------------------------------------

    def _geocode(self, query: str, anchor, *, name: str | None = None) -> Hit | None:
        """One query. `name`: the building asked for, which the result must be."""
        hit = self._google(query, anchor, name) if self.google_ok else None
        if hit is None and not self.google_ok:
            hit = self._nominatim(query, anchor, name)
        if hit is not None and km(anchor, (hit.lat, hit.lng)) > config.GEOCODE_MAX_KM:
            log.info("geocoding %r gave a place %.0f km away; dropped", query, km(anchor, (hit.lat, hit.lng)))
            return None
        return hit

    def _google(self, query: str, anchor, name: str | None) -> Hit | None:
        lat, lng = anchor
        bounds = f"{lat - 0.2},{lng - 0.25}|{lat + 0.2},{lng + 0.25}"
        try:
            r = self.http.get(GOOGLE_URL, params={"address": query, "bounds": bounds, "key": self.api_key},
                              timeout=config.FETCH_TIMEOUT_S)
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("Google geocoding failed for %r: %s", query, exc)
            return None
        status = data.get("status")
        if status in ("REQUEST_DENIED", "OVER_DAILY_LIMIT"):
            log.warning("Google refused the geocoding key (%s: %s); using OpenStreetMap for the rest of "
                        "this run", status, data.get("error_message", ""))
            self.google_ok = False
            return None          # _geocode asks OpenStreetMap instead
        if status != "OK":
            return None
        for result in data.get("results") or []:
            geometry = result.get("geometry") or {}
            types = set(result.get("types") or [])
            if geometry.get("location_type") not in _GOOGLE_PRECISE or types <= _GOOGLE_AREA:
                continue
            # A name lookup must come back as the place itself, not a street or a guess.
            if name and (result.get("partial_match") or not types & _GOOGLE_PLACE):
                continue
            loc = geometry["location"]
            return Hit(loc["lat"], loc["lng"], "google", result.get("formatted_address", ""))
        return None

    def _nominatim(self, query: str, anchor, name: str | None) -> Hit | None:
        wait = self._last_osm + config.NOMINATIM_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_osm = time.monotonic()
        lat, lng = anchor
        viewbox = f"{lng - 0.25},{lat + 0.2},{lng + 0.25},{lat - 0.2}"
        try:
            r = self.http.get(NOMINATIM_URL, params={"q": query, "format": "jsonv2", "limit": 5,
                                                     "viewbox": viewbox, "countrycodes": "us"},
                              headers={"User-Agent": config.USER_AGENT}, timeout=config.FETCH_TIMEOUT_S)
            results = r.json() if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError) as exc:
            log.info("OpenStreetMap geocoding failed for %r: %s", query, exc)
            return None
        for result in results if isinstance(results, list) else []:
            if (result.get("addresstype") in _OSM_AREA or result.get("type") in _OSM_FURNITURE
                    or result.get("category") == "highway"):
                continue
            if name and not names_match(name, result.get("name") or ""):
                continue
            try:
                return Hit(float(result["lat"]), float(result["lon"]), "osm", result.get("display_name", ""))
            except (KeyError, TypeError, ValueError):
                continue
        return None

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.places, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)


def _anchor(geo_hint) -> tuple[tuple[float, float], str]:
    """Where a target's places should be, and the city to add to a query."""
    if isinstance(geo_hint, dict) and "lat" in geo_hint and "lng" in geo_hint:
        return (float(geo_hint["lat"]), float(geo_hint["lng"])), "Boston, MA"
    if isinstance(geo_hint, str) and geo_hint.strip():
        return HARVARD_YARD, geo_hint.strip()
    return HARVARD_YARD, "Cambridge, MA"


def _key(text: str, anchor) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip() + f" @{anchor[0]:.2f},{anchor[1]:.2f}"
