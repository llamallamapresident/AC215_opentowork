"""Settings, all from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

HERE = Path(__file__).resolve().parent

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", HERE.parent / "contracts"))
TARGETS_FILE = Path(os.environ.get("TARGETS_FILE", CONTRACTS_DIR / "fixtures" / "targets.json"))
EVENT_SCHEMA_FILE = CONTRACTS_DIR / "event.schema.json"
TARGET_SCHEMA_FILE = CONTRACTS_DIR / "target.schema.json"

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
INGEST_BATCH_SIZE = int(os.environ.get("INGEST_BATCH_SIZE", "100"))

# OpenAI-compatible root including /v1, like the OpenAI SDK's base_url.
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8001/v1").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
# Empty: let the gateway use its pinned model.
LLM_MODEL = os.environ.get("LLM_MODEL", "")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "180"))
# Cleaned page text sent to the model is cut at this many characters.
LLM_MAX_CHARS = int(os.environ.get("LLM_MAX_CHARS", "120000"))
# Minimum seconds between model calls. 4 keeps under Gemini's free tier (about 15 requests
# a minute per model); 0 with a paid key.
LLM_MIN_INTERVAL_S = float(os.environ.get("LLM_MIN_INTERVAL_S", "4"))
# In stub mode the gateway invents values, so LLM targets are skipped unless this is on.
LLM_ALLOW_STUB = os.environ.get("LLM_ALLOW_STUB", "false").lower() in {"1", "true", "yes"}

# Raw snapshots, change fingerprints, and per-run reports.
CACHE_DIR = Path(os.environ.get("CACHE_DIR", HERE / ".cache"))
SNAPSHOTS_KEPT = int(os.environ.get("SNAPSHOTS_KEPT", "5"))

USER_AGENT = os.environ.get(
    "USER_AGENT",
    "YardbirdBot/0.1 (Harvard AC215 class project; +https://github.com/llamallamapresident/opentowork)",
)
FETCH_TIMEOUT_S = float(os.environ.get("FETCH_TIMEOUT_S", "30"))
# The extraction prompt (parsers/llm.PROMPTS). Part of the cache key of every model
# answer, so changing it re-reads each page once. extractor/eval compares versions.
PROMPT_VERSION = os.environ.get("PROMPT_VERSION", "v2")
# fetch: playwright (render.py): how many times to scroll for more, and to press a
# "Load more" button, before reading the page.
PLAYWRIGHT_MAX_MORE = int(os.environ.get("PLAYWRIGHT_MAX_MORE", "3"))
# --discover renders a page in a browser when the plain page shows fewer than this many
# dates, and proposes fetch: playwright when rendering adds at least this many.
RENDER_MIN_DATES = int(os.environ.get("RENDER_MIN_DATES", "4"))
# Minimum gap between requests to one host. robots.txt Crawl-Delay wins if larger.
MIN_HOST_DELAY_S = float(os.environ.get("MIN_HOST_DELAY_S", "1.0"))

# Events are kept if they end no earlier than this many days ago...
PAST_DAYS = int(os.environ.get("PAST_DAYS", "1"))
# ...and start no later than this many days ahead. Structured APIs are asked for this window.
LOOKAHEAD_DAYS = int(os.environ.get("LOOKAHEAD_DAYS", "90"))
# Localist pages of 100; a cap so a misconfigured target cannot page forever.
MAX_API_PAGES = int(os.environ.get("MAX_API_PAGES", "10"))
# Listing pages read for an LLM target (Career Services has about 17, HKS about 13).
# Each new page is one model call; unchanged pages reuse the cached answer.
MAX_LISTING_PAGES = int(os.environ.get("MAX_LISTING_PAGES", "25"))
# Each event's own page, read for the description and place a listing or feed left out
# (details.py). What a page gave is reused for this long without fetching it again, and
# at most this many pages are read per target and run.
DETAIL_MAX_AGE_HOURS = float(os.environ.get("DETAIL_MAX_AGE_HOURS", "72"))
MAX_DETAIL_PAGES = int(os.environ.get("MAX_DETAIL_PAGES", "300"))

DEFAULT_TIMEZONE = "America/New_York"

# -- coordinates for event places (geocode.py) -------------------------------------
# Off with GEOCODE=false. Google is used when GEOCODING_API_KEY is set and accepted
# (a key restricted to browser referrers is refused); otherwise OpenStreetMap.
GEOCODE = os.environ.get("GEOCODE", "true").lower() in {"1", "true", "yes"}
GEOCODING_API_KEY = os.environ.get("GEOCODING_API_KEY", "")
# A result farther than this from the target's geo_hint (Harvard Yard by default) is
# dropped as a wrong match. 25 km covers Cambridge, Allston, Longwood and Boston.
GEOCODE_MAX_KM = float(os.environ.get("GEOCODE_MAX_KM", "25"))
# New places looked up per run (cached ones are free); misses are retried after this long.
GEOCODE_MAX_LOOKUPS = int(os.environ.get("GEOCODE_MAX_LOOKUPS", "200"))
GEOCODE_RETRY_DAYS = float(os.environ.get("GEOCODE_RETRY_DAYS", "30"))
# OpenStreetMap's Nominatim allows one request a second.
NOMINATIM_INTERVAL_S = float(os.environ.get("NOMINATIM_INTERVAL_S", "1.1"))

# -- discovering and healing targets (discover.py, history.py) ---------------------
# Targets proposed by --discover and --heal are written here for a person to review;
# they never go into targets.json on their own. Git-tracked, so review is a PR diff.
PENDING_DIR = Path(os.environ.get("PENDING_DIR", HERE / "pending"))
# Proposals a person rejected, with why (review.py). --discover-from and the crawler
# skip these sites. Git-tracked; delete an entry to allow the site again.
REJECTED_FILE = Path(os.environ.get("REJECTED_FILE", HERE / "rejected.json"))
# Characters of cleaned page text the model reads to profile a new site. The profile
# needs the page's gist, not every event, so this is far below LLM_MAX_CHARS.
DISCOVER_MAX_CHARS = int(os.environ.get("DISCOVER_MAX_CHARS", "15000"))
# The trial extraction run on a proposed target: listing pages and event pages read.
# Small, so a proposal costs a few model calls rather than a full first run.
TRIAL_LISTING_PAGES = int(os.environ.get("TRIAL_LISTING_PAGES", "1"))
TRIAL_DETAIL_PAGES = int(os.environ.get("TRIAL_DETAIL_PAGES", "0"))

# Anomaly check after every run (history.py). A source's latest run is compared with
# the median of its previous HISTORY_WINDOW usable runs, once it has HISTORY_MIN_RUNS.
HISTORY_WINDOW = int(os.environ.get("HISTORY_WINDOW", "5"))
HISTORY_MIN_RUNS = int(os.environ.get("HISTORY_MIN_RUNS", "3"))
# Flag a drop in accepted events below (1 - this) of the baseline: 0.5 = lost half.
ANOMALY_DROP = float(os.environ.get("ANOMALY_DROP", "0.5"))
# ...but only when the baseline is at least this many events (3 -> 1 is noise).
ANOMALY_MIN_BASELINE = int(os.environ.get("ANOMALY_MIN_BASELINE", "5"))
# Flag a rejection rate this many points above the baseline rate (0.3 = 30 points).
ANOMALY_REJECT_SPIKE = float(os.environ.get("ANOMALY_REJECT_SPIKE", "0.3"))
