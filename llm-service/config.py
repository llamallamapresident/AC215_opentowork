"""Gateway configuration, all from environment variables.

Chat and embeddings each resolve their upstream independently, falling back to
a shared default. That split exists so Phase 2 can point chat at a self-hosted
vLLM instance while embeddings stay on Gemini, without touching any code --
see docs/decisions/0001-llm-serving.md.

With no upstream configured the gateway runs in stub mode, which is what keeps
`docker compose up` working from a fresh clone with no API key and lets CI run
without a secret.
"""
import logging
import os

import upstream

log = logging.getLogger("llm-service.config")

GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _get(name: str, fallback: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else fallback


# Hosts that reject unauthenticated calls. A self-hosted vLLM server behind a
# firewall legitimately needs no key, so "no key" is only a misconfiguration
# when the upstream is one of these. Vertex is the exception among Google's:
# it authenticates with Google credentials, never a key.
_KEYED_HOSTS = ("googleapis.com", "openai.com", "anthropic.com")


def _needs_key(base_url: str | None) -> bool:
    return (
        bool(base_url)
        and any(h in base_url for h in _KEYED_HOSTS)
        and not upstream.is_vertex(base_url)
    )


def _auth_kind(base_url: str | None, api_key: str | None) -> str | None:
    if not base_url:
        return None
    if upstream.is_vertex(base_url):
        return "google_credentials"
    return "api_key" if api_key else "none"


class Config:
    def __init__(self) -> None:
        shared_url = _get("UPSTREAM_BASE_URL")
        shared_key = _get("UPSTREAM_API_KEY")

        self.chat_base_url = _get("CHAT_UPSTREAM_BASE_URL", shared_url)
        self.chat_api_key = _get("CHAT_UPSTREAM_API_KEY", shared_key)
        self.embedding_base_url = _get("EMBEDDING_UPSTREAM_BASE_URL", shared_url)
        self.embedding_api_key = _get("EMBEDDING_UPSTREAM_API_KEY", shared_key)

        self.chat_model = _get("CHAT_MODEL", "gemini-3.5-flash-lite")
        self.embedding_model = _get("EMBEDDING_MODEL", "gemini-embedding-2")
        self.embedding_dim = int(_get("EMBEDDING_DIM", "768"))

        # Thinking cannot be disabled on Gemini 3.x: a budget of 0 is rejected
        # with 400 INVALID_ARGUMENT. MINIMAL is the documented closest option.
        self.thinking_level = (_get("THINKING_LEVEL", "minimal") or "").upper()

        # When unset there is no incoming auth, which is what local compose and
        # CI rely on. It must be set before the gateway is exposed publicly.
        self.gateway_api_key = _get("GATEWAY_API_KEY")
        self.rate_limit_per_min = int(_get("RATE_LIMIT_PER_MIN", "60"))

        # Off by default, so local compose and CI keep working with no
        # credentials at all. Turned on where stub mode would be a mistake
        # rather than a convenience -- a deployed cluster, for instance, where
        # a missing or misnamed Secret otherwise produces a pod that reports
        # healthy and quietly invents every answer.
        self.require_upstream = (_get("REQUIRE_UPSTREAM", "false") or "").lower() in {
            "1", "true", "yes"
        }

        self.request_timeout = float(_get("UPSTREAM_TIMEOUT_SECONDS", "60"))
        self.max_backoff_attempts = int(_get("MAX_BACKOFF_ATTEMPTS", "3"))

        # A folder for the on-disk response cache (cache.py): unset, the
        # default and what the cluster does, means every request asks the model.
        # Compose sets it, so local re-runs replay answers instead of paying again.
        self.cache_dir = _get("LLM_CACHE_DIR")
        # Vertex embeds one input per call; this many run at once. 1 is sequential.
        self.embed_concurrency = max(1, int(_get("EMBED_CONCURRENCY", "8")))

        # Compose points everyone at Vertex, but a fresh clone or a teammate
        # without a gcloud login has no Google credentials. Locally that means
        # stub mode, exactly as a missing key always has; where the upstream
        # is required, it is kept so /health reports the problem instead.
        # Checked once here: looking for credentials can probe the GCE
        # metadata server, which is slow anywhere but on Google Cloud.
        self.google_credentials_problem = None
        if upstream.is_vertex(self.chat_base_url) or upstream.is_vertex(
            self.embedding_base_url
        ):
            self.google_credentials_problem = upstream.google_credentials_problem()
        if self.google_credentials_problem and not self.require_upstream:
            log.warning(
                "%s -- Vertex routes run in stub mode. "
                "Run `gcloud auth application-default login` and restart.",
                self.google_credentials_problem,
            )
            if upstream.is_vertex(self.chat_base_url):
                self.chat_base_url = None
            if upstream.is_vertex(self.embedding_base_url):
                self.embedding_base_url = None

    @property
    def chat_is_live(self) -> bool:
        return bool(self.chat_base_url)

    @property
    def embeddings_are_live(self) -> bool:
        return bool(self.embedding_base_url)

    @property
    def chat_key_set(self) -> bool:
        return bool(self.chat_api_key)

    @property
    def embedding_key_set(self) -> bool:
        return bool(self.embedding_api_key)

    @property
    def chat_auth(self) -> str | None:
        return _auth_kind(self.chat_base_url, self.chat_api_key)

    @property
    def embedding_auth(self) -> str | None:
        return _auth_kind(self.embedding_base_url, self.embedding_api_key)

    @property
    def misconfigured(self) -> str | None:
        """Why this instance cannot serve real traffic, or None if it can.

        Only meaningful when REQUIRE_UPSTREAM is on. A self-hosted model needs
        no key, so a missing key is only an error when the upstream is one
        that demands one -- which is why this checks the hostname rather than
        simply insisting on a key.
        """
        if not self.require_upstream:
            return None
        if not self.chat_is_live:
            return "REQUIRE_UPSTREAM is set but no chat upstream is configured"
        if _needs_key(self.chat_base_url) and not self.chat_key_set:
            return "chat upstream needs an API key and none is set"
        if self.embeddings_are_live and _needs_key(self.embedding_base_url) \
                and not self.embedding_key_set:
            return "embedding upstream needs an API key and none is set"
        if self.google_credentials_problem:
            return self.google_credentials_problem
        return None

    @property
    def mode(self) -> str:
        if self.chat_is_live and self.embeddings_are_live:
            return "proxy"
        if self.chat_is_live or self.embeddings_are_live:
            return "mixed"
        return "stub"


config = Config()
