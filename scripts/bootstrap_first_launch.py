"""First-launch bootstrap for the Research Workbench, from what already exists on this machine.

Registers, idempotently and into one Research state root:

* every real dataset that is on disk (`lab-data-*` candle partitions), published through the real
  collector/registry path, so wire records, quality reports and hashes are genuine;
* every strategy the Research runtime can execute (components C02 and C07 on each pair);
* one published, runnable technical pipeline per registered strategy.

Nothing here touches Production state, credentials or the network. The raw partitions are only
read, never modified. Models and S08 are NOT registered here: see `catalog_reader` for the exact
reason each one cannot be (no governed weights bundle, no approved parameter model).

    python scripts/bootstrap_first_launch.py --state-root .local-app/research
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from indodax_lab.data.dataset_registry import DatasetRequest  # noqa: E402
from indodax_lab.data.indodax_candles import (  # noqa: E402
    HttpResponse,
    PAIR_TO_VENUE_SYMBOL,
)
from indodax_lab.data.selectable_collection import SelectableCollector  # noqa: E402
from indodax_lab.models.registry import ModelRegistry  # noqa: E402
from indodax_lab.pipelines.registry import PipelineService  # noqa: E402
from indodax_lab.strategies.store import StrategyService, StrategyStore  # noqa: E402
from scripts.seed_local_research import _build_ta_pipeline  # noqa: E402

# (root, interval, pair, start, end): bounded so first launch stays fast; widen with --full.
DATA_ROOTS = {
    ("btc_idr", "1h"): "lab-data-fetch2",
    ("eth_idr", "1h"): "lab-data-fetch2",
    ("btc_idr", "5m"): "lab-data-5m",
    ("eth_idr", "5m"): "lab-data-5m",
    ("sol_idr", "5m"): "lab-data-5m-sol",
    # No stored 1h candles for SOL: derived from the 5m partitions (see DERIVED_INTERVALS).
    ("sol_idr", "1h"): "lab-data-5m-sol",
}
# (pair, interval) -> the stored interval it is derived from. A managed resample, never an edit of
# the raw partitions: only complete hours are produced, the rest are left as visible gaps.
DERIVED_INTERVALS = {("sol_idr", "1h"): "5m"}
# Experiments replay every bar through the candidate runtime (about 7 ms per 1h bar), so the
# registered default is a recent window that runs in minutes. `--full` registers the whole history
# on the same dataset identity (the registry extends ranges); training reads the partitions itself.
WINDOWS = {
    "1h": (datetime(2025, 10, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
    "5m": (datetime(2025, 12, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
}
FULL_WINDOWS = {
    "1h": (datetime(2021, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
    "5m": (datetime(2021, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
}
STRATEGY_COMPONENTS = ("C07", "C02", "C01", "C03", "C05", "C06", "C09", "S02", "C13")
# Only the two original technical strategies get a pre-built pipeline per veto model (14 of them);
# any other strategy can be gated in the Composer the same way.
GATED_COMPONENTS = ("c02", "c07")
STRATEGY_PAIRS = ("btc_idr", "eth_idr", "sol_idr")
SYMBOL_TO_PAIR = {symbol: pair for pair, symbol in PAIR_TO_VENUE_SYMBOL.items()}


class LocalParquetTransport:
    """Serves candles from the on-disk partitions as the history endpoint would.

    The collector still writes its own wire record, parses and quality-checks every row, so a
    corrupt or gapped partition is rejected exactly as a live fetch would be.
    """

    def __init__(self, repo_root: Path) -> None:
        self._root = repo_root

    def get(
        self, _url: str, *, params: dict[str, Any] | None = None, timeout: Any = None
    ) -> HttpResponse:
        assert params is not None
        pair = SYMBOL_TO_PAIR[str(params["symbol"])]
        interval = {"60": "1h", "5": "5m"}[str(params["tf"])]
        start, end = int(params["from"]), int(params["to"])
        stored = DERIVED_INTERVALS.get((pair, interval), interval)
        base = (
            self._root
            / DATA_ROOTS[(pair, interval)]
            / "bronze"
            / "dataset=candles"
            / "schema=v1"
            / f"interval={stored}"
            / f"pair={pair}"
        )
        frames = []
        first, last = datetime.fromtimestamp(start, UTC), datetime.fromtimestamp(end, UTC)
        for year in range(first.year, last.year + 1):
            for month_dir in sorted((base / f"year={year}").glob("month=*")):
                frames.extend(pd.read_parquet(path) for path in sorted(month_dir.glob("*.parquet")))
        if not frames:
            return HttpResponse(404, {}, b"{}")
        frame = pd.concat(frames, ignore_index=True)
        if stored != interval:
            from indodax_lab.data.resample import resample_candles

            frame = resample_candles(frame, interval).frame
        frame["epoch"] = (
            frame["open_time"].astype("int64") // 10**9
            if str(frame["open_time"].dtype).endswith("[ns]")
            else frame["open_time"].map(lambda value: int(value.timestamp()))
        )
        frame = (
            frame[(frame["epoch"] >= start) & (frame["epoch"] < end)]
            .drop_duplicates("epoch")
            .sort_values("epoch")
        )

        def column(name: str) -> list[str]:
            return [format(Decimal(str(value)).normalize(), "f") for value in frame[name]]

        body = json.dumps(
            {
                "t": [int(value) for value in frame["epoch"]],
                "o": column("open"),
                "h": column("high"),
                "l": column("low"),
                "c": column("close"),
                "v": column("base_volume"),
            }
        ).encode()
        return HttpResponse(200, {}, body)


def bootstrap(
    state_root: Path,
    *,
    full: bool = False,
    repo_root: Path = ROOT,
    windows: dict[str, tuple[datetime, datetime]] | None = None,
) -> dict[str, Any]:
    root = Path(state_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"datasets": [], "strategies": [], "pipelines": [], "skipped": []}
    clock = lambda: datetime.now(UTC)  # noqa: E731

    strategy_service = StrategyService(StrategyStore(root / "strategies.sqlite"))
    existing = {ref.id: ref for ref in strategy_service.store.list_published()}
    for ref in strategy_service.seed_manifests():
        existing[ref.id] = ref
    for component in STRATEGY_COMPONENTS:
        for pair in STRATEGY_PAIRS:
            strategy_id = f"{pair.split('_')[0].upper()}-{component}"
            if strategy_id in existing:
                continue
            manifest = StrategyService.builtin_manifest(strategy_id, version="1.0.0", pair=pair)
            draft = strategy_service.create_draft(manifest)
            existing[strategy_id] = strategy_service.publish(draft.id, draft.revision)
    report["strategies"] = sorted(existing)

    collector = SelectableCollector(
        data_root=root / "wire",
        registry_root=root / "datasets",
        queue_path=root / "jobs.sqlite",
        transport=LocalParquetTransport(repo_root),
        clock=clock,
    )
    windows = windows or (FULL_WINDOWS if full else WINDOWS)
    for (pair, interval), source in DATA_ROOTS.items():
        start, end = windows[interval]
        request = DatasetRequest(
            venue="indodax",
            pair=pair,
            timeframe=interval,
            start=start,
            end=end,
            source_id="indodax-history-v2",
            source_version="v1",
        )
        result = collector.collect(request, f"first-launch-{pair}-{interval}")
        derived_from = DERIVED_INTERVALS.get((pair, interval))
        label = (
            f"{pair}/{interval} resampled from {source} ({derived_from})"
            if derived_from
            else f"{pair}/{interval} from {source}"
        )
        if result.dataset_ref is None:
            report["skipped"].append(f"{label}: {result.status} {result.reason}")
        else:
            report["datasets"].append(f"{label}: {result.status} {result.dataset_ref.id}")

    pipeline_service = PipelineService(
        root / "pipelines.sqlite", strategy_service, ModelRegistry(root / "models")
    )
    published = {
        item["manifest"]["pipeline_id"] for item in _published_pipeline_ids(pipeline_service)
    }
    for strategy_id, ref in sorted(existing.items()):
        pipeline_id = f"pipe_{strategy_id.lower().replace('-', '_')}"
        if pipeline_id in published:
            continue
        draft = pipeline_service.create(_build_ta_pipeline(ref, pipeline_id, "1.0.0"))
        pipeline_service.publish(draft.id, 1)
        report["pipelines"].append(pipeline_id)
    return report


# Default veto thresholds the operator can edit in the Composer: an anomaly gate scores 1 (normal)
# or 0 (anomalous); the probability models are read at the 0.40 point their reports quote.
GATE_THRESHOLDS = {"m06_anomaly_gate": 0.5, "m05_meta_label": 0.30}
# A model trained on one strategy's own trades only gates that strategy (M05 learned C02's outcomes).
MODEL_COMPONENTS = {"m05_meta_label": ("c02",)}
DEFAULT_PROBABILITY_THRESHOLD = 0.40


def register_gated_pipelines(state_root: Path) -> list[str]:
    """Publish `pipe_<pair>_<component>_<model>` for every runnable veto model of a pair.

    Each is the technical pipeline of that pair plus one model feeding the gate; idempotent.
    """
    import copy

    from indodax_lab.contracts.workbench import PipelineEdge, PipelineNode

    root = Path(state_root).resolve()
    models = ModelRegistry(root / "models")
    strategy_service = StrategyService(StrategyStore(root / "strategies.sqlite"))
    service = PipelineService(root / "pipelines.sqlite", strategy_service, models)
    published_manifests = {
        service.store.get_published(ref).pipeline_id: service.store.get_published(ref)
        for ref in service.store.list_published()
    }
    veto_models = []
    for entry in models.list_models():
        if not (entry.registered and entry.runtime_eligible and entry.manifest_ref is not None):
            continue
        try:
            predictor = models.load_verified(entry.manifest_ref)
        except Exception:
            continue
        if predictor.veto_capable:
            veto_models.append((entry.manifest_ref, predictor))

    created: list[str] = []
    for pipeline_id, base in sorted(published_manifests.items()):
        if pipeline_id.count("_") != 2:  # only the plain technical pipelines pipe_<pair>_<component>
            continue
        _, short_pair, component = pipeline_id.split("_")
        if component not in GATED_COMPONENTS:
            continue
        pair = f"{short_pair}_idr"
        for ref, predictor in veto_models:
            if pair not in predictor.manifest.universe:
                continue
            if component not in MODEL_COMPONENTS.get(predictor.manifest.architecture, GATED_COMPONENTS):
                continue
            slug = predictor.model_id.split("_")[0].lower()
            gated_id = f"{pipeline_id}_{slug}"
            if gated_id in published_manifests:
                continue
            model_node = ref.id
            nodes = [*base.nodes, PipelineNode(node_id="feats", kind="indicators_features", output_port="FeatureFrame"),
                     PipelineNode(node_id=model_node, output_port="ProbabilityVector",
                                  kind="dl" if predictor.loader_id == "onnx_v1" else "ml")]
            strategy_node = next(n.node_id for n in base.nodes if n.kind == "ta")
            edges = [*base.edges,
                     PipelineEdge(source_node="ds_1", source_port="MarketObservation", target_node="feats", target_port="MarketObservation"),
                     PipelineEdge(source_node="feats", source_port="FeatureFrame", target_node=model_node, target_port="FeatureFrame"),
                     PipelineEdge(source_node=model_node, source_port="ProbabilityVector", target_node="gate", target_port="ProbabilityVector")]
            assert strategy_node
            threshold = GATE_THRESHOLDS.get(predictor.manifest.architecture, DEFAULT_PROBABILITY_THRESHOLD)
            manifest = copy.deepcopy(base).model_copy(
                update={
                    "pipeline_id": gated_id,
                    "nodes": tuple(nodes),
                    "edges": tuple(edges),
                    "component_refs": (*base.component_refs, ref),
                    "ensemble_parameters": {"veto_threshold": threshold},
                }
            )
            draft = service.create(manifest)
            service.publish(draft.id, 1)
            created.append(gated_id)
    return created


def _published_pipeline_ids(service: PipelineService) -> list[dict[str, Any]]:
    rows = []
    for ref in service.store.list_published():
        manifest = service.store.get_published(ref)
        rows.append({"manifest": {"pipeline_id": manifest.pipeline_id}})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--state-root", type=Path, default=ROOT / ".local-app" / "research")
    parser.add_argument(
        "--full",
        action="store_true",
        help="register the full history (experiments then take far longer)",
    )
    args = parser.parse_args(argv)
    report = bootstrap(args.state_root, full=args.full)
    for key in ("strategies", "datasets", "pipelines", "skipped"):
        print(f"{key}:")
        for line in report[key]:
            print(f"  {line}")
    return 1 if report["skipped"] and not report["datasets"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
