# Build context is the repo root (see docker-compose.yml) so the image can
# include contracts/fixtures, which the stub posts to the backend.
FROM python:3.12-slim

WORKDIR /app/extractor

COPY extractor/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY contracts /app/contracts
COPY extractor /app/extractor

CMD ["python", "main.py"]
