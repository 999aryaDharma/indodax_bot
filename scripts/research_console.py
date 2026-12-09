"""Research Workbench API for the homelab console: compose, run experiments, package candidates.

    python scripts/research_console.py --research-root /research --port 8121

Serves `/research/...` (nginx rewrites `/api/v1/research`, behind the trader's identity check) on
the console stack's private network. No credentials and no Production state are mounted. This
process is the only writer of the experiment, pipeline, candidate, tournament and promotion
stores. The shadow feed stays the only writer of the agent stores: agent register / start /
pause / retire become request files that the feed applies (`paper/agent_requests.py`).
Orphaned experiments are not resumed.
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


def build_app(research_root: Path):
    return create_local_research_app(
        # This process is the only one that runs Workbench backtests, so it must resume the ones a
        # restart orphaned (a deploy left one RUNNING with no worker on 2026-12-09).
        research_root, enable_experiments=True, enable_lifecycle=True, recover_experiments=True,
        queue_agent_writes=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--host", default="0.0.0.0")  # private compose network only, no host port
    parser.add_argument("--port", type=int, default=8121)
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(build_app(args.research_root), host=args.host, port=args.port, proxy_headers=False)
