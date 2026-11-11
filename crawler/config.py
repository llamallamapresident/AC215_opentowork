"""Settings, all from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

HERE = Path(__file__).resolve().parent

CONTRACTS_DIR = Path(os.environ.get("CONTRACTS_DIR", HERE.parent / "contracts"))
TARGET_SCHEMA_FILE = CONTRACTS_DIR / "target.schema.json"
# Targets we already read: their hosts are not proposed again.
TARGETS_FILE = Path(os.environ.get("TARGETS_FILE", CONTRACTS_DIR / "fixtures" / "targets.json"))
# Proposals waiting for review: their hosts are not proposed again either.
PENDING_DIR = Path(os.environ.get("PENDING_DIR", HERE.parent / "extractor" / "pending"))
# Sites a person rejected (extractor --reject): never proposed again.
REJECTED_FILE = Path(os.environ.get("REJECTED_FILE", HERE.parent / "extractor" / "rejected.json"))
SEEDS_FILE = Path(os.environ.get("SEEDS_FILE", HERE / "seeds.json"))
OUT_DIR = Path(os.environ.get("OUT_DIR", HERE / "out"))

# Same bot identity as the extractor: honest, with a contact URL.
USER_AGENT = os.environ.get(
    "USER_AGENT",
    "YardbirdBot/0.1 (Harvard AC215 class project; +https://github.com/llamallamapresident/opentowork)",
)
FETCH_TIMEOUT_S = float(os.environ.get("FETCH_TIMEOUT_S", "20"))
# Minimum gap between requests to one host; robots.txt Crawl-delay wins if larger.
MIN_HOST_DELAY_S = float(os.environ.get("MIN_HOST_DELAY_S", "1.0"))
# Pages larger than this are cut before parsing (a calendar export can be huge).
MAX_PAGE_BYTES = int(os.environ.get("MAX_PAGE_BYTES", "2000000"))

# Crawl budget. The crawl is best-first: the most event-like links are read first,
# so the budget is spent where listings are likely.
MAX_PAGES = int(os.environ.get("MAX_PAGES", "400"))
MAX_PAGES_PER_HOST = int(os.environ.get("MAX_PAGES_PER_HOST", "12"))
MAX_DEPTH = int(os.environ.get("MAX_DEPTH", "3"))
# Wall-clock cap for one crawl, so a scheduled run always ends.
MAX_SECONDS = float(os.environ.get("MAX_SECONDS", "1800"))

# A page is a listing when it shows at least this many distinct dates and this many
# event words ("seminar", "workshop", ...). See classify.py.
MIN_DATES = int(os.environ.get("MIN_DATES", "4"))
MIN_EVENT_WORDS = int(os.environ.get("MIN_EVENT_WORDS", "5"))
# Proposed pages per host: the best-scoring one. Most hosts have one events page.
MAX_CANDIDATES_PER_HOST = int(os.environ.get("MAX_CANDIDATES_PER_HOST", "1"))
