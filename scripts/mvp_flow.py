"""MVP flow: real candles -> the owner's three candidates -> forward shadow agents, in one root.

Runs, idempotently and through the same Research API the console uses:

1. `bootstrap_first_launch.bootstrap`: real `lab-data-*` partitions registered as datasets,
   built-in strategies and one technical pipeline per strategy and pair;
2. per owner candidate (Risk Policy v1 §5: BTC-C07, ETH-C02, SOL-C02): compile the plan, run the
   experiment on the real 1h dataset, package the candidate from the server's own experiment
   record (review ref says it is not independently reviewed), admit it to shadow;
3. register and start one forward shadow agent per candidate (virtual IDR 500,000 each, the
   Risk Policy pool size) and one tournament cohort per pair;
4. replay the three candidates together through one shared-capital Portfolio Shadow (H3:
   IDR 500,000 pool, Production allocation policy v1.2) over the same history;
5. write `<root>/mvp_report.json`: dataset, plan, result and candidate digests, BUY/SELL counts,
   gross performance of each experiment and the Portfolio Shadow reconciliation.

No tournament or forward evidence is written: that only comes from the live feed and time
(G3: >= 90 days AND >= 100 closed trades). Nothing touches Production state, credentials or the
network; the live part is the bounded shadow feed, run separately:

    python scripts/mvp_flow.py --state-root .local-app/mvp-research
    python -m indodax_lab.cli.shadow --research-root .local-app/mvp-research run \
        --pairs btc_idr,eth_idr,sol_idr --interval 1h --max-cycles 1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from scripts.bootstrap_first_launch import WINDOWS, bootstrap  # noqa: E402
from scripts.dev_research_server import create_local_research_app  # noqa: E402

#: Owner-selected seeds (PRODUCTION-RISK-POLICY-V1 §5): pair -> strategy component.
OWNER_CANDIDATES = (("btc_idr", "c07"), ("eth_idr", "c02"), ("sol_idr", "c02"))
INTERVAL = "1h"
VIRTUAL_CASH = "500000"
#: Comparability bound of a cohort; a fixed number, not tuned to any result.
COHORT_MAX_DRAWDOWN = "0.20"
REVIEW_REF = "mvp-flow:UNREVIEWED (owner/independent review pending)"
SEED = 42
#: Two years of 1h bars: the daily regime C07 reads needs EMA200 over CLOSED daily bars computed
#: from the replay's own bars, so about the first 200 days are warmup (C07 abstains there).
MVP_WINDOWS = {
    "1h": (datetime(2024, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)),
    "5m": WINDOWS["5m"],
}


def _ok(response: Any, step: str) -> dict[str, Any]:
    if response.status_code != 200:
        raise RuntimeError(f"{step}: HTTP {response.status_code} {response.text}")
    return response.json()["data"]


def _items(client: TestClient, collection: str) -> list[dict[str, Any]]:
    return _ok(client.get(f"/research/{collection}?limit=500"), collection)["items"]


def _dataset_for(client: TestClient, pair: str) -> dict[str, Any]:
    for item in _items(client, "datasets"):
        manifest = item.get("manifest", item)
        request = manifest.get("request", manifest)
        if request.get("pair") == pair and request.get("timeframe") == INTERVAL:
            return item
    raise RuntimeError(f"DATASET_NOT_REGISTERED:{pair}:{INTERVAL}")


def _pipeline_ref(client: TestClient, pipeline_id: str) -> dict[str, Any]:
    for item in _items(client, "pipelines"):
        if item["manifest"]["pipeline_id"] == pipeline_id and item.get("artifact_ref"):
            return item["artifact_ref"]
    raise RuntimeError(f"PIPELINE_NOT_PUBLISHED:{pipeline_id}")


def _experiment(
    client: TestClient, name: str, dataset: dict, pipeline_ref: dict, pair: str
) -> dict:
    for item in _items(client, "experiments"):
        if item["manifest"]["name"] == name and item["status"] in ("SUCCESS", "RUNNING"):
            # idempotent: an earlier run is reused (an orphaned one is resumed by the server)
            return _settled(client, name, item)
    created = _ok(
        client.post(
            "/research/experiments",
            json={
                "manifest": {
                    "name": name,
                    "dataset_ref": dataset["artifact_ref"],
                    "pipeline_ref": pipeline_ref,
                    "policy_version": "1.0.0",
                    "seed": SEED,
                    "pairs": [pair],
                    "capital": VIRTUAL_CASH,
                }
            },
        ),
        f"create {name}",
    )
    experiment_id = created["experiment_id"]
    validated = _ok(client.post(f"/research/experiments/{experiment_id}/validate"), "validate")
    if not validated["validation"]["valid"]:
        raise RuntimeError(f"EXPERIMENT_INVALID:{name}:{validated['validation']}")
    ran = _settled(
        client, name, _ok(client.post(f"/research/experiments/{experiment_id}/run"), f"run {name}")
    )
    if ran["status"] != "SUCCESS":
        raise RuntimeError(f"EXPERIMENT_FAILED:{name}:{ran.get('error_message')}")
    return ran


def _settled(client: TestClient, name: str, item: dict, timeout_s: float = 3600) -> dict:
    """Wait out a run the server's own recovery worker claimed (a synchronous run then returns
    RUNNING); its result is the same immutable record."""
    deadline = time.monotonic() + timeout_s
    while item["status"] == "RUNNING":
        if time.monotonic() > deadline:
            raise RuntimeError(f"EXPERIMENT_STILL_RUNNING:{name}:{item['experiment_id']}")
        time.sleep(10)
        item = _ok(client.get(f"/research/experiments/{item['experiment_id']}"), f"poll {name}")
    if item["status"] != "SUCCESS":
        raise RuntimeError(f"EXPERIMENT_FAILED:{name}:{item.get('error_message')}")
    return item


def _candidate(client: TestClient, experiment_id: str) -> dict[str, Any]:
    packaged = _ok(
        client.post(
            "/research/candidates/package",
            json={"experiment_id": experiment_id, "review_ref": REVIEW_REF},
        ),
        "package",
    )
    if packaged["status"] != "SHADOW_REGISTER":
        _ok(
            client.post(
                f"/research/candidates/{packaged['candidate_id']}/transition",
                json={"event": "SHADOW_REGISTER", "note": "MVP forward shadow"},
            ),
            "admit to shadow",
        )
    return packaged


def _agent(
    client: TestClient, agent_id: str, candidate: dict, pair: str, cohort_id: str | None = None
) -> dict[str, Any]:
    existing = {item["agent_id"]: item for item in _items(client, "agents")}
    if agent_id not in existing:
        _ok(
            client.post(
                "/research/agents",
                json={
                    "agent_id": agent_id,
                    "candidate_id": candidate["candidate_id"],
                    "candidate_version": candidate["version"],
                    "pair": pair,
                    "interval": INTERVAL,
                    "initial_virtual_cash": VIRTUAL_CASH,
                    "cohort_id": cohort_id or f"cohort-mvp-{pair}",
                },
            ),
            f"register {agent_id}",
        )
    return _ok(client.post(f"/research/agents/{agent_id}/start"), f"start {agent_id}")


def _cohort(
    client: TestClient, pair: str, agent_id: str, cohort_id: str | None = None,
    agent_ids: list[str] | None = None,
) -> str:
    cohort_id = cohort_id or f"cohort-mvp-{pair}"
    response = client.post(
        "/research/tournament/cohorts",
        json={
            "cohort_id": cohort_id,
            "agent_ids": agent_ids or [agent_id],
            "pair": pair,
            "universe": [pair],
            "initial_virtual_cash": VIRTUAL_CASH,
            "feed_id": f"indodax:public:{pair.upper().replace('_', '/')}:{INTERVAL}",
            "max_drawdown_limit": COHORT_MAX_DRAWDOWN,
        },
    )
    if response.status_code not in (200, 409):  # 409: this cohort already exists
        raise RuntimeError(f"cohort {cohort_id}: HTTP {response.status_code} {response.text}")
    return cohort_id


def _order_sides(root: Path, experiment_id: str) -> dict[str, int]:
    """BUY / SELL counts from the experiment's own evidence file (the kernel's orders)."""
    counts = {"buy": 0, "sell": 0}
    for path in sorted((root / "experiments" / experiment_id).glob("attempt_*/*.evidence.json")):
        orders = json.loads(path.read_text(encoding="utf-8"))["orders"]
        counts = {"buy": 0, "sell": 0}  # the newest attempt wins
        for order in orders.values():
            counts[str(order["side"]).lower()] += 1
    return counts


def _portfolio_history(root: Path, report: dict[str, Any]) -> dict[str, Any]:
    """H3: the exact candidate set on one IDR 500,000 pool, replayed over the experiments' data."""
    from indodax_lab.contracts.identity import ArtifactRef
    from indodax_lab.data.dataset_candles import read_dataset_events
    from indodax_lab.data.dataset_registry import DatasetRegistry
    from indodax_lab.paper.portfolio_history import (
        ExitArmedEvaluator,
        owner_policy,
        replay_portfolio,
    )
    from indodax_lab.paper.portfolio_shadow import PortfolioShadowManifest, PortfolioShadowService
    from indodax_lab.paper.research_composition import research_resolver
    from indodax_lab.runtime.live_context import replay_context

    resolver = research_resolver(root)
    datasets = DatasetRegistry(root / "datasets")
    owners, refs, evaluators, events = {}, [], {}, []
    for item in report["candidates"]:
        ref = ArtifactRef(
            kind="candidate",
            id=item["candidate_id"],
            version=item["candidate_version"],
            sha256=item["candidate_digest"],
        )
        dataset_ref = next(r for r in datasets.list_datasets() if r.id == item["dataset_id"])
        pair_events = list(read_dataset_events(datasets, dataset_ref, item["pair"]))
        bars = [e.observation for e in pair_events]
        context = replay_context(resolver.plan_of(ref).plan.ordered_feature_names, bars)
        runtime = resolver.runtime_for(ref, **context)
        owners[item["pair"]] = item["name"]
        refs.append(ref.model_copy(update={"id": item["name"]}))
        evaluators[item["name"]] = ExitArmedEvaluator(
            runtime, pair=item["pair"], owner_id=item["name"]
        )
        events.extend(pair_events)
    service = PortfolioShadowService(
        root=root / "portfolio_shadow", candidate_evaluators=evaluators
    )
    run = service.create(
        PortfolioShadowManifest(
            manifest_id="mvp-portfolio-history",
            candidate_refs=tuple(refs),
            initial_shared_cash=Decimal(VIRTUAL_CASH),
            allocation_policy=owner_policy(owners),
            namespace_id="ns-mvp-portfolio-history",
            # Hourly bars: a mark is current for one bar interval, never longer.
            max_mark_age_seconds=3600,
        )
    )
    summary = replay_portfolio(service, run.run_id, events)
    reconciliation = service.reconcile(run.run_id).model_dump(mode="json")
    return {"run_id": run.run_id, **summary, "reconciliation": reconciliation}


def run_mvp_flow(state_root: Path, *, repo_root: Path = ROOT) -> dict[str, Any]:
    root = Path(state_root).resolve()
    boot = bootstrap(root, repo_root=repo_root, windows=MVP_WINDOWS)
    report: dict[str, Any] = {
        "state_root": str(root),
        "datasets": boot["datasets"],
        "skipped_datasets": boot["skipped"],
        "candidates": [],
        "notice": (
            "Backtest evidence only. Not reviewed, not qualified: forward evidence (G3) comes "
            "only from the live shadow feed over >= 90 days AND >= 100 closed trades."
        ),
    }
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as client:
        for pair, component in OWNER_CANDIDATES:
            pipeline_id = f"pipe_{pair.split('_')[0]}_{component}"
            dataset = _dataset_for(client, pair)
            pipeline_ref = _pipeline_ref(client, pipeline_id)
            plan = _ok(
                client.post(
                    "/research/pipelines/plans",
                    json={
                        "pipeline_ref": pipeline_ref,
                        "dataset_ref": dataset["artifact_ref"],
                        "seed": SEED,
                    },
                ),
                f"plan {pipeline_id}",
            )
            name = f"mvp-{pair}-{component}"
            experiment = _experiment(client, name, dataset, pipeline_ref, pair)
            candidate = _candidate(client, experiment["experiment_id"])
            agent_id = f"agent-mvp-{pair.split('_')[0]}-{component}"
            agent = _agent(client, agent_id, candidate, pair)
            cohort_id = _cohort(client, pair, agent_id)
            children = experiment.get("children") or experiment.get("result", {}).get("children")
            report["candidates"].append(
                {
                    "name": f"{pair.split('_')[0].upper()}-{component.upper()}",
                    "pair": pair,
                    "dataset_id": dataset["artifact_ref"]["id"],
                    "dataset_sha256": dataset["artifact_ref"]["sha256"],
                    "plan_digest": plan["plan_ref"]["sha256"],
                    "experiment_id": experiment["experiment_id"],
                    "result_digest": experiment["result"]["result_digest"],
                    "orders": sum(len(c.get("order_ids", ())) for c in children or ()),
                    "order_sides": _order_sides(root, experiment["experiment_id"]),
                    "performance": _ok(
                        client.get(f"/research/backtests/{experiment['experiment_id']}"),
                        "performance",
                    ).get("performance"),
                    "candidate_id": candidate["candidate_id"],
                    "candidate_version": candidate["version"],
                    "candidate_digest": candidate["candidate_digest"],
                    "agent_id": agent_id,
                    "agent_status": agent["status"],
                    "cohort_id": cohort_id,
                }
            )
    report["portfolio_shadow"] = _portfolio_history(root, report)
    (root / "mvp_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def run_model_agents(state_root: Path) -> list[dict[str, Any]]:
    """Every runnable veto model of a pair gates that pair's C02/C07: experiment, candidate, agent.

    Needs models already installed in the root (`scripts/install_models.py`). Model-gated agents
    of one pair form their own cohort (`cohort-ml-<pair>`, DL models `cohort-dl-<pair>`): late
    entrants never join a pinned one. A pipeline whose agent exists is skipped, so a re-run after
    installing more models adds only the new agents.
    """
    from scripts.bootstrap_first_launch import register_gated_pipelines

    root = Path(state_root).resolve()
    register_gated_pipelines(root)
    rows: list[dict[str, Any]] = []
    app = create_local_research_app(root, enable_experiments=True, enable_lifecycle=True)
    with TestClient(app) as client:
        gated = sorted(
            item["manifest"]["pipeline_id"]
            for item in _items(client, "pipelines")
            if item.get("artifact_ref") and item["manifest"]["pipeline_id"].count("_") == 3
        )
        existing = {item["agent_id"] for item in _items(client, "agents")}
        cohorts: dict[str, list[str]] = {}
        for pipeline_id in gated:
            _, short, component, model = pipeline_id.split("_")
            pair = f"{short}_idr"
            agent_id = f"agent-mvp-{short}-{component}-{model}"
            if agent_id in existing:
                continue
            cohort_id = f"cohort-{'dl' if model.startswith('d') else 'ml'}-{pair}"
            dataset = _dataset_for(client, pair)
            pipeline_ref = _pipeline_ref(client, pipeline_id)
            _ok(  # the experiment resolves this compiled plan (runtime_plans/<pipeline_id>.json)
                client.post(
                    "/research/pipelines/plans",
                    json={"pipeline_ref": pipeline_ref, "dataset_ref": dataset["artifact_ref"],
                          "seed": SEED},
                ),
                f"plan {pipeline_id}",
            )
            experiment = _experiment(
                client, f"mvp-{pair}-{component}-{model}", dataset, pipeline_ref, pair
            )
            candidate = _candidate(client, experiment["experiment_id"])
            agent = _agent(client, agent_id, candidate, pair, cohort_id=cohort_id)
            cohorts.setdefault(cohort_id, []).append(agent_id)
            rows.append({
                "pipeline_id": pipeline_id,
                "experiment_id": experiment["experiment_id"],
                "order_sides": _order_sides(root, experiment["experiment_id"]),
                "performance": _ok(
                    client.get(f"/research/backtests/{experiment['experiment_id']}"), "performance"
                ).get("performance"),
                "candidate_id": candidate["candidate_id"],
                "agent_id": agent_id,
                "agent_status": agent["status"],
            })
        for cohort_id, agent_ids in cohorts.items():
            pair = cohort_id.split("-", 2)[2]
            _cohort(client, pair, agent_ids[0], cohort_id=cohort_id, agent_ids=agent_ids)
    report_path = root / "mvp_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    report["model_gated"] = [*report.get("model_gated", []), *rows]
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--state-root", type=Path, default=ROOT / ".local-app" / "mvp-research")
    parser.add_argument(
        "--models-only", action="store_true",
        help="only add the model-gated agents (models installed first with install_models.py)",
    )
    args = parser.parse_args(argv)
    if args.models_only:
        print(json.dumps(run_model_agents(args.state_root), indent=2))
        return 0
    report = run_mvp_flow(args.state_root)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
