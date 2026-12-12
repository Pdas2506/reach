# ---- Stage 1: Build React + Vite production bundle ----
FROM node:20-alpine AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ ./
ENV VITE_API_BASE_URL=""
RUN npm run build


# ---- Stage 2: Python FastAPI production runtime ----
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    REACH_MODE=public \
    REACH_SERVE_STATIC=true \
    REACH_PUBLIC_DEMO_REPO=/app/demo-repo \
    REACH_RATE_LIMIT_PER_MINUTE=60 \
    REACH_MAX_CONCURRENT_ANALYSES=4 \
    REACH_ANALYSIS_TIMEOUT_SECONDS=60 \
    REACH_CLONE_TIMEOUT_SECONDS=45 \
    REACH_MAX_REPO_SIZE_KB=150000 \
    REACH_MAX_CLONE_BYTES=157286400 \
    REACH_MAX_FILE_BYTES=1048576 \
    REACH_MAX_REPO_FILES=500 \
    REACH_GIT_TIMEOUT_SECONDS=20

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system reach && adduser --system --ingroup reach reach

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY reach/ ./reach/
COPY scripts/ ./scripts/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN python -m scripts.create_demo_repo --target /app/demo-repo \
    && chown -R reach:reach /app

USER reach

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3)"

CMD ["sh", "-c", "exec uvicorn reach.api:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers"]
