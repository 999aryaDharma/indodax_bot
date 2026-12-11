"""Back up a state root into a verified, timestamped bundle (L3/L4: scheduled backup).

    python -m indodax_lab.cli.backup_state --source /state --out-root /backups --host asus

Every top-level entry of ``--source`` goes into one new bundle under ``--out-root``; SQLite
databases are copied with the online backup API and checksummed (OPS-02
``create_backup_bundle``), so a running Production process is never paused or written to. The
source is only read. Old bundles are never deleted here: retention is OPS-03, dry-run first.
With ``--min-free-gib N`` it refuses (``INSUFFICIENT_FREE_SPACE``) unless the destination keeps
max(N GiB, 3x the newest bundle) free, so a daily job on a shared volume fails visibly before it
can fill the disk the live stores write to.
Exit codes: 0 bundle written, 2 refused (missing or unsafe source, output inside the source, or
not enough free space).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from indodax_lab.operations.backup import create_backup_bundle

SIDECARS = ("-wal", "-shm", "-journal")
GIB = 2**30


def _free_space_refusal(out_root: Path, min_free_gib: float) -> str | None:
    """None when the destination keeps max(min_free, 3x newest bundle) free, else the reason."""
    bundles = [p for p in out_root.iterdir() if p.is_dir()] if out_root.is_dir() else []
    newest = max(bundles, key=lambda p: p.stat().st_mtime, default=None)
    last = sum(f.stat().st_size for f in newest.rglob("*") if f.is_file()) if newest else 0
    need = max(int(min_free_gib * GIB), 3 * last)
    probe = out_root
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free >= need:
        return None
    return f"INSUFFICIENT_FREE_SPACE:free={free / GIB:.1f}GiB:need={need / GIB:.1f}GiB"


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out-root", type=Path, required=True)
    parser.add_argument("--host", default="asus")
    parser.add_argument("--min-free-gib", type=float, default=0.0)
    args = parser.parse_args(argv)
    if args.min_free_gib > 0:
        refusal = _free_space_refusal(args.out_root, args.min_free_gib)
        if refusal:
            stdout.write(json.dumps({"ok": False, "error": refusal}) + "\n")
            return 2
    try:
        members = sorted(
            entry.name
            for entry in args.source.iterdir()
            if not entry.name.endswith(SIDECARS) and not entry.name.startswith(".")
            # a restored version keeps the manifest it came from; the new bundle writes its own
            and entry.name != "transfer_manifest.json"
        )
        if not members:
            raise ValueError("SOURCE_EMPTY")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        bundle = create_backup_bundle(
            args.source, members, args.out_root / f"{args.host}-{stamp}", source_host=args.host
        )
    except (OSError, ValueError) as exc:
        stdout.write(json.dumps({"ok": False, "error": f"{type(exc).__name__}:{exc}"}) + "\n")
        return 2
    stdout.write(json.dumps({"ok": True, "bundle": str(bundle), "members": members}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
