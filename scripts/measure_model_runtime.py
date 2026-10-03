"""Measure what running the registered models costs on THIS host: latency and memory (ADR-015).

Reads a Research root's model registry, loads every runnable model, and times inference both in
process and in the sandbox worker (`runtime/model_sandbox.py`). Feature values are random normal rows of
the right shape: this measures cost, not accuracy. Nothing is written except the JSON report you name;
no network, no Production state.

    python scripts/measure_model_runtime.py --state-root .local-app/research --calls 300 \
        --deadline-ms 250 --memory-mb 512 --out measure.json
    python scripts/measure_model_runtime.py --bundle dist/models-2026-10-03 --state-root /tmp/m --init-research-root ...

With ``--bundle`` the package is installed into ``--state-root`` first (a Research root; same refusals
as `scripts/install_models.py`). The verdict per model compares the sandboxed p95 and the worker's
peak resident memory with the budget given on the command line.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def host_facts() -> dict:
    facts = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
    }
    try:
        import psutil

        memory = psutil.virtual_memory()
        facts["memory_total_mb"] = round(memory.total / 2**20)
        facts["memory_available_mb"] = round(memory.available / 2**20)
    except Exception:  # noqa: BLE001
        try:
            with open("/proc/meminfo", encoding="ascii") as handle:
                info = {line.split(":")[0]: int(line.split()[1]) for line in handle if ":" in line}
            facts["memory_total_mb"] = info["MemTotal"] // 1024
            facts["memory_available_mb"] = info.get("MemAvailable", 0) // 1024
        except Exception:  # noqa: BLE001
            facts["memory_total_mb"] = None
    try:
        facts["load_average"] = os.getloadavg()
    except (AttributeError, OSError):
        pass
    return facts


def _percentiles(values: list[float]) -> dict:
    ordered = sorted(values)

    def pick(q: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3)

    return {"p50": pick(0.5), "p95": pick(0.95), "max": pick(1.0), "n": len(ordered)}


def measure(state_root: Path, calls: int, deadline_ms: float, memory_mb: int) -> list[dict]:
    import numpy as np

    from indodax_lab.models.registry import FeatureFrame, ModelRegistry
    from indodax_lab.runtime.model_sandbox import IsolationPolicy, isolate

    registry = ModelRegistry(state_root / "models")
    policy = IsolationPolicy(deadline_ms=deadline_ms, memory_mb=memory_mb)
    rng = np.random.default_rng(0)
    results = []
    for entry in registry.list_models():
        if not (entry.registered and entry.manifest_ref is not None):
            continue
        row: dict = {"model": f"{entry.model_id}:{entry.version}", "runnable": bool(entry.runtime_eligible)}
        if not entry.runtime_eligible:
            row["verdict"] = "SKIPPED_NOT_RUNNABLE_HERE"
            results.append(row)
            continue
        try:
            started = time.perf_counter()
            predictor = registry.load_verified(entry.manifest_ref)
            row["load_ms"] = round((time.perf_counter() - started) * 1000, 1)
            names = tuple(predictor.manifest.ordered_feature_schema)
            frames = [
                FeatureFrame(feature_names=names, rows=tuple(tuple(map(float, r)) for r in rng.normal(size=(predictor.sequence_length, len(names)))))
                for _ in range(calls)
            ]
            timings = []
            for frame in frames:
                t = time.perf_counter()
                predictor.predict_proba(frame)
                timings.append((time.perf_counter() - t) * 1000)
            row["in_process_ms"] = _percentiles(timings)
            row["measured_at_load_ms"] = predictor.latency_ms
            del predictor
            started = time.perf_counter()
            sandboxed = isolate(registry, entry.manifest_ref, policy)
            row["sandbox_start_ms"] = round((time.perf_counter() - started) * 1000, 1)
            try:
                for frame in frames:
                    sandboxed.predict_proba(frame)
                report = sandboxed.describe()
            finally:
                sandboxed.close()
            row["sandbox_round_trip_ms"] = report["round_trip_ms"]
            row["worker_peak_rss_mb"] = report["peak_worker_rss_mb"]
            row["memory_enforced"] = report["memory_enforced"]
            within = (
                report["round_trip_ms"]["p95"] <= deadline_ms
                and (report["peak_worker_rss_mb"] is None or report["peak_worker_rss_mb"] <= memory_mb)
                and report["deadline_kills"] == 0
                and report["memory_kills"] == 0
            )
            row["verdict"] = "WITHIN_BUDGET" if within else "OVER_BUDGET"
        except Exception as exc:  # noqa: BLE001 - report the reason and keep measuring the others
            row["verdict"] = "FAILED"
            row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        results.append(row)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, help="install this model package into --state-root first")
    parser.add_argument("--init-research-root", action="store_true")
    parser.add_argument("--calls", type=int, default=300)
    parser.add_argument("--deadline-ms", type=float, default=250.0)
    parser.add_argument("--memory-mb", type=int, default=512)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.bundle is not None:
        from indodax_lab.operations.model_packages import install_model_package

        install_model_package(
            args.bundle, args.state_root, repo_root=ROOT, host=platform.node() or "host",
            init_research_root=args.init_research_root,
        )
    report = {
        "host": host_facts(),
        "budget": {"deadline_ms": args.deadline_ms, "memory_mb": args.memory_mb, "calls": args.calls},
        "models": measure(args.state_root, args.calls, args.deadline_ms, args.memory_mb),
    }
    text = json.dumps(report, indent=1, default=str)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)
    return 0 if all(m["verdict"] in {"WITHIN_BUDGET", "SKIPPED_NOT_RUNNABLE_HERE"} for m in report["models"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
