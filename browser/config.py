"""Settings, all from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

# The gateway. Includes the /v1 suffix, like the OpenAI SDK's base_url.
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:8001/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "gemini-3.5-flash-lite")
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "120"))

# Where the buffer and what has been learned are kept.
STATE_FILE = Path(os.environ.get("BROWSER_STATE_FILE", HERE / "state.json"))

# Hosts never to propose: what is already read, awaiting review, or refused.
TARGETS_FILE = Path(os.environ.get("TARGETS_FILE", REPO / "contracts" / "fixtures" / "targets.json"))
SEEDS_FILE = Path(os.environ.get("SEEDS_FILE", REPO / "crawler" / "seeds.json"))
PENDING_DIR = Path(os.environ.get("PENDING_DIR", REPO / "extractor" / "pending"))
REJECTED_FILE = Path(os.environ.get("REJECTED_FILE", REPO / "extractor" / "rejected.json"))

# How many candidates the buffer holds. A round tops it back up to this.
BUFFER_SIZE = int(os.environ.get("BROWSER_BUFFER_SIZE", "100"))
# Of each round, the share asked for without preference hints, so a region or
# kind the scores know nothing about still gets looked at (see pecking.spread).
EXPLORE_SHARE = float(os.environ.get("BROWSER_EXPLORE_SHARE", "0.2"))
# Candidates asked for in one model call. Several calls fill a large round.
BATCH_SIZE = int(os.environ.get("BROWSER_BATCH_SIZE", "25"))

# Verification: a candidate is fetched before it enters the buffer.
USER_AGENT = os.environ.get(
    "USER_AGENT",
    "YardbirdBot/0.1 (Harvard AC215 class project; +https://github.com/llamallamapresident/AC215_opentowork)",
)
FETCH_TIMEOUT_S = float(os.environ.get("FETCH_TIMEOUT_S", "20"))
MAX_PAGE_BYTES = int(os.environ.get("MAX_PAGE_BYTES", "2000000"))
VERIFY = os.environ.get("BROWSER_VERIFY", "true").lower() not in {"false", "0", "no"}
