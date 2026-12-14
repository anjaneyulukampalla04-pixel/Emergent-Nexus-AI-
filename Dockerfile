# Stage 1: Build React 19 + TypeScript + Vite 6 + Tailwind v4 SPA on Linux x64
FROM node:22-slim AS frontend-builder
WORKDIR /frontend

# Ensure devDependencies (vite, typescript, react, tailwindcss) are always installed
ENV NODE_ENV=development

COPY frontend/package.json ./package.json
RUN npm install --include=dev --no-audit --no-fund

COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI Backend + Compiled SPA Static Assets
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST_DIR=/app/frontend_dist \
    CHROMA_DIR=/tmp/chroma_store \
    PORT=10000

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /app/deliverables /tmp/chroma_store

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend-builder /frontend/dist /app/frontend_dist

EXPOSE 10000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
