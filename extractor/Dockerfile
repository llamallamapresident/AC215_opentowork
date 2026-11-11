# Build context is the repo root (see docker-compose.yml) so the image can
# include contracts/: the event and target schemas, and the default targets.
FROM python:3.12-slim

# uv installs the locked dependency set (pyproject.toml + uv.lock) into a
# virtualenv inside the image. One pinned uv version, same as the other images.
COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

# Playwright adds ~500 MB. It is on by default since a target needs it
# (harvard_art_museums, "fetch": "playwright"); a build for structured sources only can skip it:
#   docker compose build --build-arg INSTALL_PLAYWRIGHT=false extractor
ARG INSTALL_PLAYWRIGHT=true

WORKDIR /app/extractor

COPY extractor/pyproject.toml extractor/uv.lock ./
RUN if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
      uv sync --frozen --no-dev --extra playwright; \
    else \
      uv sync --frozen --no-dev; \
    fi

ENV PATH="/app/extractor/.venv/bin:$PATH"
RUN if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then playwright install --with-deps chromium; fi

COPY contracts /app/contracts
COPY extractor /app/extractor

# Which commit built this image; written into every run's summary.json
# (docs/data-versioning.md). docker-compose.yml passes it from GIT_COMMIT.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "main.py"]
