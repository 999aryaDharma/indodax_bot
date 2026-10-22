"""Ingest an owner-provided factor CSV into the point-in-time store (CR-20261022 §5).

    python -m indodax_lab.cli.ingest_factors --registry configs/factors \
        --store .local-app/research/factors --csv hashrate.csv

CSV columns: factor_id, asset, observed_at (ISO-8601 with offset), value[, available_at].
Without available_at a row becomes visible at observed_at + the factor's publication lag. The
whole file is refused on the first invalid row; partitions already written are never changed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from indodax_lab.features.external_factors import FactorStore, load_factor_registries


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        store = FactorStore(args.store, load_factor_registries(args.registry))
        written = store.ingest_csv(args.csv.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        return 1
    stdout.write(json.dumps({"ok": True, "partitions_written": written}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
