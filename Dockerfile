# =============================================================================
# CardLyze V2 - Enriched PostgreSQL TMS-ATM Platform
# =============================================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CARDLYZE_HOST=0.0.0.0 \
    CARDLYZE_PORT=8000 \
ALLOW_NON_LOOPBACK=1

WORKDIR /app

# Install minimal system tools (curl for Docker healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy CardLyze V2 application and SQL schema
COPY app/ /app/app/
COPY sql/ /app/sql/

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
CMD curl -f http://localhost:8000/api/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
