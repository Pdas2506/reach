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
    REACH_MODE=public \
    REACH_SERVE_STATIC=true \
    REACH_RATE_LIMIT_PER_MINUTE=60 \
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
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN chown -R reach:reach /app
USER reach

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "reach.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
