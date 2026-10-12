"""Gateway configuration, all from environment variables.

Chat and embeddings each resolve their upstream independently, falling back to
a shared default. That split exists so Phase 2 can point chat at a self-hosted
vLLM instance while embeddings stay on Gemini, without touching any code --
see docs/decisions/0001-llm-serving.md.

With no upstream configured the gateway runs in stub mode, which is what keeps
`docker compose up` working from a fresh clone with no API key and lets CI run
without a secret.
"""
import os

GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _get(name: str, fallback: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else fallback


GOOGLE_HOSTS = ("generativelanguage.googleapis.com", "aiplatform.googleapis.com")


def _infer_kind(base_url: str | None) -> str:
    """Guess the upstream's protocol from its hostname.

    Google's own endpoints speak the native Gemini API; anything else -- vLLM,
    Ollama, OpenAI -- speaks the OpenAI-compatible one.
    """
    if base_url and any(host in base_url for host in GOOGLE_HOSTS):
        return "gemini"
    return "openai" if base_url else "gemini"


class Config:
    def __init__(self) -> None:
        shared_url = _get("UPSTREAM_BASE_URL")
        shared_key = _get("UPSTREAM_API_KEY")

        self.chat_base_url = _get("CHAT_UPSTREAM_BASE_URL", shared_url)
        self.chat_api_key = _get("CHAT_UPSTREAM_API_KEY", shared_key)
        self.embedding_base_url = _get("EMBEDDING_UPSTREAM_BASE_URL", shared_url)
        self.embedding_api_key = _get("EMBEDDING_UPSTREAM_API_KEY", shared_key)

        # Which wire protocol each upstream speaks. Inferred from the URL so
        # that moving chat to a self-hosted vLLM server stays a URL change,
        # as the project requires; override only if the guess is wrong.
        self.chat_upstream_kind = _get(
            "CHAT_UPSTREAM_KIND", _infer_kind(self.chat_base_url))
        self.embedding_upstream_kind = _get(
            "EMBEDDING_UPSTREAM_KIND", _infer_kind(self.embedding_base_url))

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

        self.request_timeout = float(_get("UPSTREAM_TIMEOUT_SECONDS", "60"))
        self.max_backoff_attempts = int(_get("MAX_BACKOFF_ATTEMPTS", "3"))

    @property
    def chat_is_live(self) -> bool:
        return bool(self.chat_base_url)

    @property
    def embeddings_are_live(self) -> bool:
        return bool(self.embedding_base_url)

    @property
    def mode(self) -> str:
        if self.chat_is_live and self.embeddings_are_live:
            return "proxy"
        if self.chat_is_live or self.embeddings_are_live:
            return "mixed"
        return "stub"


config = Config()
