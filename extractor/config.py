"""Settings, all from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ----------------------------------------------------------------------------
# In plain words: every setting in one place
#
# All knobs come from environment variables (with a sensible default), so
# docker-compose and Kubernetes can change behaviour without touching code.
# The ones worth knowing:
#     BACKEND_URL / LLM_BASE_URL   where our two services live
#     LOOKAHEAD_DAYS, PAST_DAYS    the time window of events we keep (90 days ahead, 1 back)
#     LLM_MIN_INTERVAL_S           4 s between model calls, to stay inside Gemini's free tier
#     MIN_HOST_DELAY_S             1 s between requests to the same website (politeness)
#     CACHE_DIR                    where snapshots, cached answers and run reports go
# ----------------------------------------------------------------------------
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
