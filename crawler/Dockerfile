# Build context is the repo root (see docker-compose.yml), so the image can include
# contracts/: the target schema the crawler validates its output against, and the
# current targets it must not propose again.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app/crawler

COPY crawler/pyproject.toml crawler/uv.lock ./
RUN uv sync --frozen --no-dev
ENV PATH="/app/crawler/.venv/bin:$PATH"

COPY contracts /app/contracts
COPY crawler /app/crawler

ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "main.py"]
