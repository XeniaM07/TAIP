FROM node:22-alpine AS web
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm test && npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PATH="/app/.venv/bin:${PATH}"
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY --from=web /build/dist /app/web
RUN pip install --no-cache-dir uv==0.13.7 && uv sync --frozen --no-dev
USER 10001:10001
CMD ["sh", "-c", "exec uvicorn taip.deployment.cloud_run:create_cloud_run_app --factory --host 0.0.0.0 --port \"${PORT:-8080}\" --workers 1 --no-proxy-headers"]
