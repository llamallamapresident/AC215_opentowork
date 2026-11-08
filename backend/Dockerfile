# Build context is the repo root (see docker-compose.yml) so the image can
# include contracts/, which the backend validates against at runtime.
FROM python:3.12-slim

# uv installs the locked dependency set (pyproject.toml + uv.lock) into a
# virtualenv inside the image; the same lock pins CI and laptops. One pinned
# uv version, so the lockfile format never surprises a build.
COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app/backend

# Dependencies first, so editing app code does not reinstall them.
# --frozen: fail if uv.lock is out of date rather than silently re-resolving.
COPY backend/pyproject.toml backend/uv.lock ./
# The ranking package is a path dependency (../recommender in pyproject.toml),
# so it has to be in place before the sync that installs it.
COPY recommender /app/recommender
RUN uv sync --frozen --no-dev

COPY contracts /app/contracts
COPY backend /app/backend

# The venv's tools (alembic, uvicorn, python) come first on PATH, so every
# command here, in docker-compose.yml and in k8s/ runs inside it.
ENV PATH="/app/backend/.venv/bin:$PATH"

# Which commit built this image. The classifier and the embedder record it in
# their run summaries, and the backend logs it at startup (docs/data-versioning.md).
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

EXPOSE 8000
# Apply any pending migrations, then serve. Running this at container start
# (rather than at image build) means the database is reachable and a redeploy
# of the same image onto a fresh database still sets the schema up.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
