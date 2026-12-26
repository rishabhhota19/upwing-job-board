# Multi-stage Dockerfile for live showcase deployment (Render / Railway / Hugging Face Spaces / Docker)
# Stage 1: Build React + Vite + Tailwind SPA
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI + LangGraph + DeepAgents + Gemini backend
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8765 \
    SHOWCASE_MODE=true \
    UPWING_DATA_DIR=/tmp/upwing_data

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps --only-shell chromium

COPY backend/ ./
COPY --from=frontend-builder /app/backend/static ./static

EXPOSE 8765
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8765}"]
