"""Back up a state root into a verified, timestamped bundle (L3/L4: scheduled backup).

    python -m indodax_lab.cli.backup_state --source /state --out-root /backups --host asus

Every top-level entry of ``--source`` goes into one new bundle under ``--out-root``; SQLite
databases are copied with the online backup API and checksummed (OPS-02
``create_backup_bundle``), so a running Production process is never paused or written to. The
source is only read. Old bundles are never deleted here: retention is OPS-03, dry-run first.
Exit codes: 0 bundle written, 2 refused (missing or unsafe source, output inside the source).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from indodax_lab.operations.backup import create_backup_bundle

SIDECARS = ("-wal", "-shm", "-journal")


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out-root", type=Path, required=True)
    parser.add_argument("--host", default="asus")
    args = parser.parse_args(argv)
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
