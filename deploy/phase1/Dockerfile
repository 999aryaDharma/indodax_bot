# Phase 1: read-only Production console API. UNVERIFIED: written without a local Docker engine.
FROM python:3.11-slim

RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY requirements.txt requirements-production-api.txt ./
RUN pip install --no-cache-dir -r requirements-production-api.txt
COPY src ./src
# Strategy/feature/cost configs resolve from configs/ under WORKDIR (L2 shadow agents need them).
COPY configs ./configs

ENV PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001
# Binds 127.0.0.1 only (the nginx container shares this network namespace).
CMD ["python", "-m", "indodax_lab.runtimes.production.control_plane"]
