# The image every step of the Vertex AI pipeline runs (pipelines/recommender_pipeline.py):
# simulate, evaluate and publish are `python -m synth ...` in here.
#
# Build context is the repo root, like the backend's, because the recommender
# package is a path dependency (../recommender in pyproject.toml):
#   docker build -f synthetic/Dockerfile -t synthetic --build-arg GIT_COMMIT=$(git rev-parse --short HEAD) .
FROM python:3.12-slim

# Same pinned uv and settings as the other images.
COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app/synthetic

# Dependencies first. The tracking extra brings wandb; it logs only when a key is
# present (WANDB_API_KEY, or WANDB_API_KEY_SECRET naming a Secret Manager version).
COPY synthetic/pyproject.toml synthetic/uv.lock ./
COPY recommender /app/recommender
RUN uv sync --frozen --no-dev --extra tracking --no-install-project

COPY synthetic /app/synthetic
RUN uv sync --frozen --no-dev --extra tracking

ENV PATH="/app/synthetic/.venv/bin:$PATH"

# Which commit built this image; recorded in each W&B run's config
# (synth/tracking.py, docs/data-versioning.md).
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "-m", "synth", "simulate", "--quick", "--out", "/tmp/results"]
