# Unified single-container build for Render, Railway, Fly.io, and cloud PaaS
FROM node:22-alpine AS web-builder
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml /app/backend/pyproject.toml
WORKDIR /app/backend
RUN uv sync --no-dev

COPY backend /app/backend
COPY vendor_sim /app/vendor_sim
COPY consumer_demo /app/consumer_demo
COPY docs /app/docs
COPY scripts /app/scripts
COPY --from=web-builder /web/dist /app/web_dist

RUN sed -i 's/\r$//' /app/scripts/start_cloud.sh && chmod +x /app/scripts/start_cloud.sh

ENV PYTHONPATH=/app/backend:/app \
    DRIFTGATE_CLOUD_INPROCESS=1 \
    DRIFTGATE_SERVE_WEB=1 \
    DRIFTGATE_STATIC_DIR=/app/web_dist \
    DEMO_MODE=true

EXPOSE 8000
CMD ["/bin/bash", "/app/scripts/start_cloud.sh"]
