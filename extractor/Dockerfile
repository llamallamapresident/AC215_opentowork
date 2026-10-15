# Build context is the repo root (see docker-compose.yml) so the image can
# include contracts/: the event and target schemas, and the default targets.
FROM python:3.12-slim

# Playwright adds ~500 MB, so it is opt-in: only targets with "fetch": "playwright" need it.
#   docker compose build --build-arg INSTALL_PLAYWRIGHT=true extractor
ARG INSTALL_PLAYWRIGHT=false

WORKDIR /app/extractor

COPY extractor/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
         pip install --no-cache-dir playwright && playwright install --with-deps chromium; \
       fi

COPY contracts /app/contracts
COPY extractor /app/extractor

CMD ["python", "main.py"]
