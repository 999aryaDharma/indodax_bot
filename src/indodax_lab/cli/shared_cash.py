"""Run a cross-pair strategy on one shared pool over registered datasets (ADR-016 slices 2-4).

    python -m indodax_lab.cli.shared_cash --research-root .local-app/mvp-research \\
        --strategy c04 --pairs btc_idr,eth_idr,sol_idr [--interval 1h] [--capital 500000]

Each pair's registered ``--interval`` dataset reaching furthest is read (hash-verified);
the result is written to ``<root>/shared_cash/<run_id>/result.json`` and printed. Research only.
Exit codes: 0 written, 2 refused (unknown strategy, non-IDR pair, missing dataset).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from indodax_lab.data.dataset_candles import read_dataset_events
from indodax_lab.data.dataset_registry import DatasetRegistry
from indodax_lab.evaluation.shared_cash import SharedCashManifest, run_shared_cash


def main(argv: Sequence[str] | None = None, *, stdout: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--strategy", required=True)
    parser.add_argument("--pairs", required=True)
    parser.add_argument("--interval", default="1h")
    parser.add_argument("--capital", default="500000")
    args = parser.parse_args(argv)
    registry = DatasetRegistry(args.research_root / "datasets")
    try:
        datasets = []
        for pair in [p.strip() for p in args.pairs.split(",") if p.strip()]:
            manifests = [(ref, registry.get(ref)) for ref in registry.list_datasets()]
            matches = [
                (m.actual_end, ref)
                for ref, m in manifests
                if m.pair == pair and m.timeframe == args.interval
            ]
            if not matches:
                raise ValueError(f"DATASET_NOT_REGISTERED:{pair}:{args.interval}")
            datasets.append((pair, max(matches)[1]))  # the one reaching furthest
        manifest = SharedCashManifest(
            name=f"shared-cash-{args.strategy}",
            strategy=args.strategy,
            datasets=tuple(datasets),
            capital=Decimal(args.capital),
        )
    except ValueError as exc:
        stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        return 2
    bars = {
        pair: [event.observation for event in read_dataset_events(registry, ref, pair)]
        for pair, ref in manifest.datasets
    }
    out_root = args.research_root / "shared_cash"
    result = run_shared_cash(manifest, bars, root=out_root)
    path = out_root / manifest.run_id / "result.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    stdout.write(json.dumps({"ok": True, "result": str(path), **result}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
