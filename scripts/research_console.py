"""Research Workbench read API for the homelab console (L2 visibility), GET/HEAD only.

    python scripts/research_console.py --research-root /research --port 8121

Serves `/research/...` (nginx rewrites `/api/v1/research`) on the console stack's private
network. No credentials and no Production state are mounted. The shadow feed stays the only
writer of the agent stores; this process refuses every non-read method itself, not only behind
nginx, and does not resume orphaned experiments.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
for entry in (_ROOT, _ROOT / "src"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from scripts.dev_research_server import create_local_research_app  # noqa: E402

READ_METHODS = frozenset({"GET", "HEAD"})


def build_app(research_root: Path):
    research = create_local_research_app(
        research_root, enable_experiments=True, enable_lifecycle=True, recover_experiments=False
    )

    async def app(scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in READ_METHODS:
            await send({"type": "http.response.start", "status": 405,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b'{"detail":"READ_ONLY_CONSOLE"}'})
            return
        await research(scope, receive, send)  # http + lifespan (closes the research stores)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--host", default="0.0.0.0")  # private compose network only, no host port
    parser.add_argument("--port", type=int, default=8121)
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(build_app(args.research_root), host=args.host, port=args.port, proxy_headers=False)
