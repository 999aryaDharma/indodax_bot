"""Install a model package into a Research root (run on the Research host, ASUS).

    python scripts/install_models.py --bundle /srv/transfer/models-2026-10-03 --state-root /var/lib/indodax/research

Research only: a root marked or named Production is refused and nothing is written. Every file hash
is verified before the root is touched, each model's parity vectors are replayed on THIS host before
it is registered, and a model whose runtime library is missing is registered as REGISTERED_NOT_RUNNABLE
with the reason. A deployment evidence record is written under <state-root>/deployments/.
Exit code 0 only if every model is installed (runnable or explicitly not runnable); 1 on a refusal.
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from indodax_lab.operations.model_packages import ModelPackageError, install_model_package  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--host", default=socket.gethostname())
    parser.add_argument(
        "--init-research-root",
        action="store_true",
        help="mark a root with no research marker as a Research root (only for a root you know is one)",
    )
    args = parser.parse_args(argv)
    try:
        report = install_model_package(
            args.bundle,
            args.state_root,
            repo_root=args.repo_root,
            host=args.host,
            init_research_root=args.init_research_root,
        )
    except ModelPackageError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(f"installed bundle {report.bundle_id} ({report.manifest_hash[:12]}) on {report.host}")
    if not report.cost_schedule_matches:
        print("  note: the cost schedule here differs from the one the package was built with")
    for model in report.models:
        extra = f" {model.reason}" if model.reason else ""
        latency = f" {model.latency_ms:.1f} ms" if model.latency_ms else ""
        print(f"  {model.model_id} {model.version} {model.status} parity={model.parity}{latency}{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
