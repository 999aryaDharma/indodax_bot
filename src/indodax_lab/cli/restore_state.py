"""Restore a verified backup bundle into a new immutable version (OPS-02 restore).

    python -m indodax_lab.cli.restore_state --bundle /bundle --target /out

Every file is checked against the bundle's ``transfer_manifest.json`` before anything is written,
copied into ``<target>/versions/<manifest hash>/``, checked again there, and only then named in
``<target>/active.json``. ``--target`` must be missing, empty, or a restore store that holds
nothing but ``versions/`` and ``active.json``: it is never a live state root, so a restore cannot
overwrite a running writer's files. Point the service at the printed ``restored_root`` yourself;
this command starts nothing.
Exit codes: 0 restored, 2 refused (target holds other files, bad or tampered bundle).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from indodax_lab.operations.restore import restore_snapshot_bundle

RESTORE_STORE_ENTRIES = {"versions", "active.json"}


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.target.exists():
            other = sorted(p.name for p in args.target.iterdir()) if args.target.is_dir() else []
            other = [name for name in other if name not in RESTORE_STORE_ENTRIES]
            if other or not args.target.is_dir():
                raise ValueError(f"TARGET_NOT_EMPTY:{','.join(other[:5]) or args.target}")
        result = restore_snapshot_bundle(args.bundle, args.target)
    except (OSError, ValueError) as exc:
        stdout.write(json.dumps({"ok": False, "error": f"{type(exc).__name__}:{exc}"}) + "\n")
        return 2
    stdout.write(
        json.dumps(
            {
                "ok": True,
                "restored_root": str(result.target_root),
                "manifest_hash": result.manifest_hash,
                "files": result.restored_files,
            }
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
