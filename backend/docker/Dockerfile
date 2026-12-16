# Enterprise Multi-Modal Transit Aggregator Dockerfile
FROM python:3.11-slim

# Prevent Python from writing .pyc and buffer output
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend/src \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

WORKDIR /app

# Install minimal Chromium runtime shared libraries only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libpango-1.0-0 \
    libcairo2 \
    libasound2 \
    && rm -rf /var/lib/apt/lists/*

# Install pinned Python requirements first for layer caching
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy only required runtime application, frontend, and migration artifacts
COPY backend/src/ /app/backend/src/
COPY backend/scripts/ /app/backend/scripts/
COPY backend/data/ /app/backend/data/
COPY frontend/ /app/frontend/
COPY database/ /app/database/
COPY left-panels/ /app/left-panels/
COPY railway-timetable/ /app/railway-timetable/

# Create unprivileged user and ensure log & Playwright paths exist with strict ownership
RUN addgroup --system appgroup && \
    adduser --system --ingroup appgroup --disabled-password --gecos "" appuser && \
    mkdir -p /app/logs/pending_cache_clears /opt/ms-playwright && \
    chown -R appuser:appgroup /app /opt/ms-playwright

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read()"]

# Launch FastAPI production server
CMD ["uvicorn", "flight_aggregator.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
