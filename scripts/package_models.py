"""Package registered models into one verified transfer bundle (run on the training host, Lenovo).

    python scripts/package_models.py --state-root .local-app/research --out dist/models-2026-10-03
    python scripts/package_models.py --state-root .local-app/research --out dist/m --models M06_btc_idr:1.0.0

Every model is loaded and its parity vectors replayed on this host first; a model that does not
verify is refused and nothing is written. Without --models, every registered model that verifies is
packaged. Copy the output directory to the Research host and run `scripts/install_models.py`.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from indodax_lab.models.registry import ModelRegistry  # noqa: E402
from indodax_lab.operations.model_packages import ModelPackageError, build_model_package  # noqa: E402


def _git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return "UNKNOWN"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-root", type=Path, required=True, help="Research root holding models/")
    parser.add_argument("--out", type=Path, required=True, help="new, empty bundle directory")
    parser.add_argument("--models", nargs="*", help="model_id:version pairs (default: all registered)")
    args = parser.parse_args(argv)

    registry = ModelRegistry(args.state_root / "models")
    entries = [e for e in registry.list_models() if e.registered and e.manifest_ref is not None]
    if args.models:
        wanted = {tuple(item.split(":", 1)) for item in args.models}
        entries = [e for e in entries if (e.model_id, e.version) in wanted]
        missing = wanted - {(e.model_id, e.version) for e in entries}
        if missing:
            print(f"not registered: {sorted(missing)}", file=sys.stderr)
            return 2
    if not entries:
        print("no registered models to package", file=sys.stderr)
        return 2
    try:
        bundle = build_model_package(
            registry, [e.manifest_ref for e in entries], args.out, repo_root=ROOT, git_sha=_git_sha()
        )
    except ModelPackageError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(f"packaged {len(entries)} model(s) -> {bundle}")
    for entry in entries:
        print(f"  {entry.model_id} {entry.version} {entry.object_sha256[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
