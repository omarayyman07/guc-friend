# GUC Friend -- single-service image: FastAPI serves both the API and
# the built React frontend, so one container (and one free host) runs
# the whole product and there are no cross-origin requests.

# --- Stage 1: build the frontend ------------------------------------
FROM node:20-slim AS frontend

WORKDIR /build

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# Empty VITE_API_URL => the bundle calls the same origin it was served
# from, which is exactly what the single-service layout needs.
ENV VITE_API_URL=""
RUN npm run build


# --- Stage 2: python runtime ----------------------------------------
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/data/.cache/huggingface \
    FASTEMBED_CACHE_PATH=/data/.cache/fastembed

WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./

# The knowledge base ships inside the image: it only changes when you
# ingest documents, so baking it in means a restart never loses it,
# even on a host with no persistent disk.
COPY chroma_db/ /app/chroma_db/
COPY knowledge_index.db /app/knowledge_index.db
ENV VECTOR_DB_DIR=/app/chroma_db \
    KNOWLEDGE_INDEX_PATH=/app/knowledge_index.db

COPY --from=frontend /build/dist /app/frontend_dist
ENV FRONTEND_DIST=/app/frontend_dist

# /data holds the mutable state (users, chats, memory). Mount a volume
# here if the host offers one -- see docs/DEPLOY.md for what happens
# when it doesn't.
RUN mkdir -p /data && chmod 777 /data
ENV DATABASE_PATH=/data/guc_friend.db

EXPOSE 7860

# Hosts inject $PORT; 7860 is the Hugging Face Spaces default.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
