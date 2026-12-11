# Phase 1: read-only Production console API. UNVERIFIED: written without a local Docker engine.
FROM python:3.11-slim

RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY requirements.txt requirements-production-api.txt ./
RUN pip install --no-cache-dir -r requirements-production-api.txt
COPY src ./src
# Strategy/feature/cost configs resolve from configs/ under WORKDIR (L2 shadow agents need them).
COPY configs ./configs
# L2 console backend (research_console.py) reuses the Research app wiring of the dev server.
COPY scripts/dev_research_server.py scripts/research_console.py scripts/dev_system_server.py ./scripts/

# The commit this image was built from (compose-up.sh passes it): shadow agents record it with
# their evidence, so a forward segment is tied to the code that produced it.
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$GIT_SHA

# onnxruntime starts Microsoft 1DS telemetry on import (seen calling events.data.microsoft.com
# from the shadow container on 2026-12-08); only this variable stops it before it starts.
ENV PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ORT_DISABLE_TELEMETRY=1 \
    GIT_SHA=$GIT_SHA
USER 10001
# Binds 127.0.0.1 only (the nginx container shares this network namespace).
CMD ["python", "-m", "indodax_lab.runtimes.production.control_plane"]
