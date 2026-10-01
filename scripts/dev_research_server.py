"""Local Research catalog/draft process with its own durable sandbox root."""

import argparse
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Request
from fastapi.responses import JSONResponse

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.data.dataset_registry import DatasetRegistry  # noqa: E402
from indodax_lab.models.registry import ModelRegistry  # noqa: E402
from indodax_lab.pipelines.registry import PipelineService  # noqa: E402
from indodax_lab.strategies.store import StrategyService, StrategyStore  # noqa: E402
from indodax_lab.web.research_api import (  # noqa: E402
    VALID_COLLECTIONS,
    PipelineDraftRepository,
    ResearchReadRepository,
    create_research_app,
)


def create_local_research_app(state_root: Path):
    root = state_root.resolve()
    strategies = StrategyService(StrategyStore(root / "strategies.sqlite"))
    pipelines = None
    try:
        models = ModelRegistry(root / "models")
        pipelines = PipelineService(root / "pipelines.sqlite", strategies, models)
        repository = ResearchReadRepository(
            dataset_registry=DatasetRegistry(root / "datasets"),
            strategy_service=strategies,
            model_registry=models,
            pipeline_service=pipelines,
            service_backed=True,
        )
        app = create_research_app(repository, draft_repo=PipelineDraftRepository(service=pipelines))
    except Exception:
        if pipelines is not None:
            pipelines.store.close()
        strategies.store.close()
        raise

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            pipelines.store.close()
            strategies.store.close()

    app.router.lifespan_context = lifespan

    @app.middleware("http")
    async def require_owned_source(request: Request, call_next):
        parts = request.url.path.strip("/").split("/")
        if (
            len(parts) >= 2
            and parts[0] == "research"
            and parts[1] in VALID_COLLECTIONS - repository.catalog.collections
        ):
            # Legacy memory-backed endpoints are not durable execution or financial evidence.
            return JSONResponse(status_code=503, content={"detail": "RESEARCH_SOURCE_UNAVAILABLE"})
        return await call_next(request)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("RESEARCH_API_PORT", "8101"))
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=Path(tempfile.gettempdir()) / "indodax-local-app" / "research",
    )
    args = parser.parse_args()
    uvicorn.run(
        create_local_research_app(args.state_root),
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
    )
