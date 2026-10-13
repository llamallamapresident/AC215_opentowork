# Build context is the repo root (see docker-compose.yml) so the image can
# include contracts/, which the backend validates against at runtime.
FROM python:3.12-slim

WORKDIR /app/backend

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY contracts /app/contracts
COPY backend /app/backend

EXPOSE 8000
# Apply any pending migrations, then serve. Running this at container start
# (rather than at image build) means the database is reachable and a redeploy
# of the same image onto a fresh database still sets the schema up.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
