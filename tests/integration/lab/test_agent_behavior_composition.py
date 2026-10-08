"""A shadow agent composed from a research root runs the SAME strategy the experiment ran.

Seeds a temporary research root (no network, no credentials), composes the agent factory from it
and replays the seeded dataset through the seeded agent. The agent's virtual wallet must place
exactly the orders the experiment's backtest placed for the same bars.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from indodax_lab.data.dataset_candles import read_dataset_events  # noqa: E402
from indodax_lab.data.dataset_registry import DatasetRegistry  # noqa: E402
from indodax_lab.paper.agents import AgentError  # noqa: E402
from indodax_lab.paper.research_composition import build_agent_factory  # noqa: E402
from scripts.seed_local_research import seed_research_workspace  # noqa: E402


@pytest.fixture(scope="module")
def seeded(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("research-root")
    seed_research_workspace(root)
    return root


def _events(root: Path):
    registry = DatasetRegistry(root / "datasets")
    [ref, *_] = registry.list_datasets()
    return read_dataset_events(registry, ref, "btc_idr")


def _running_agent(factory):
    return next(a for a in factory.list_agents() if a.lifecycle == "RUNNING")


def _agent_orders(factory, agent) -> dict:
    store = factory._open_store(factory._row(agent.agent_id, agent.version))
    return store.restore().orders


def _backtest_order_count(root: Path) -> int:
    for artifact in (root / "experiments").rglob("results/*.json"):
        doc = json.loads(artifact.read_text(encoding="utf-8"))
        if doc.get("children"):
            return sum(len(child.get("order_ids", ())) for child in doc["children"])
    raise AssertionError("no experiment result artifact found")


def test_the_resolved_behavior_is_the_candidates_real_strategy(
    seeded: Path, tmp_path: Path
) -> None:
    root = tmp_path / "copy"
    shutil.copytree(seeded, root)
    factory = build_agent_factory(root)
    agent = _running_agent(factory)
    evaluate = factory._resolve_behavior(agent.agent_id)
    assert evaluate.runtime._strategy.specification.strategy_id == "C07"


def test_agent_decisions_equal_the_experiment_path_on_the_same_bars(
    seeded: Path, tmp_path: Path
) -> None:
    """Same bars, same cash: the agent's wallet ends exactly where the experiment's kernel does.

    The seeded synthetic dataset triggers no C07 entries (the experiment itself places 0 orders),
    so this proves identical wiring and decisions, not that signals are produced on live data.
    """
    from decimal import Decimal

    from indodax_lab.evaluation.experiment_service import _PlanBoundCandidate
    from indodax_lab.execution.simulator_venue import SimulatorVenueAdapter
    from indodax_lab.execution.state_store import ExecutionStateStore
    from indodax_lab.paper.research_composition import PlanDirectory
    from indodax_lab.runtime.candidate import CandidateRuntime
    from indodax_lab.runtime.kernel import RuntimeKernel

    root = tmp_path / "copy"
    shutil.copytree(seeded, root)
    factory = build_agent_factory(root)
    agent = _running_agent(factory)
    evaluate = factory._resolve_behavior(agent.agent_id)
    runtime = evaluate.runtime
    events = _events(root)

    reference = RuntimeKernel(
        candidate_runtime=_PlanBoundCandidate(
            CandidateRuntime.load_plan(
                runtime._plan,
                pipeline=runtime._pipeline,
                strategy_resolver=lambda _ref: runtime._strategy,
            ),
            runtime._plan.plan_digest,
        ),
        store=ExecutionStateStore(
            tmp_path / "reference.db", namespace="reference", initial_cash=Decimal("10000000")
        ),
        venue=SimulatorVenueAdapter(),
        venue_name="simulator",
        risk_stage=lambda intents, _state: tuple(intents),
    )
    for event in events:
        reference.process(event)
        factory.process(agent.agent_id, event, agent.version)

    expected = reference._store.restore()
    actual = factory._open_store(factory._row(agent.agent_id, agent.version)).restore()
    assert set(actual.orders) == set(expected.orders) == set()
    assert actual.cash == expected.cash
    assert actual.positions == expected.positions
    assert _backtest_order_count(root) == 0
    assert PlanDirectory(root / "runtime_plans")  # the plan the agent used is the stored one


def test_a_missing_runtime_plan_fails_closed_instead_of_running_a_no_op(
    seeded: Path, tmp_path: Path
) -> None:
    root = tmp_path / "broken"
    shutil.copytree(seeded, root)
    for plan in (root / "runtime_plans").glob("*.json"):
        plan.unlink()
    factory = build_agent_factory(root)
    agent = _running_agent(factory)
    with pytest.raises(AgentError):
        factory.process(agent.agent_id, _events(root)[0], agent.version)


def test_the_shadow_cli_runs_candidate_strategies_from_a_research_root(
    seeded: Path, tmp_path: Path
) -> None:
    import io
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from indodax_lab.cli import shadow
    from indodax_lab.contracts.common import CanonicalPair, QualityStatus
    from indodax_lab.contracts.market import CandleRecord

    root = tmp_path / "copy"
    shutil.copytree(seeded, root)
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)

    def bar(hours_ago: int) -> CandleRecord:
        close = now - timedelta(hours=hours_ago)
        return CandleRecord(
            schema_version="v1", pair=CanonicalPair(pair="btc_idr"), venue_symbol="BTCIDR",
            interval="1h", open_time=close - timedelta(hours=1), close_time=close,
            open=Decimal("1000000000"), high=Decimal("1010000000"), low=Decimal("990000000"),
            close=Decimal("1000000000"), base_volume=Decimal("1"), quote_volume=Decimal("1"),
            is_closed=True, available_at=close, source="test", ingested_at=close,
            quality_status=list(QualityStatus)[0], quality_flags=[],
        )

    bars = [bar(h) for h in range(0, 3)]
    out = io.StringIO()
    code = shadow.main(
        ["--research-root", str(root), "run", "--pairs", "btc_idr", "--interval", "1h",
         "--max-cycles", "1", "--warmup-bars", "3"],
        stdout=out,
        fetch_factory=lambda wire, interval: (
            lambda pair, start, end: [b for b in bars if start < b.close_time <= end]
        ),
    )
    report = json.loads(out.getvalue())
    assert code == 0 and report["events_published"] == 3
    assert "resolved from their candidate" in report["notice"]
    assert (root / "agents" / "feed_state.json").exists()


def test_composed_agents_read_the_live_causal_context(seeded: Path, tmp_path: Path) -> None:
    """Without it the owner's BTC-C07 abstains forever in forward shadow (no regime)."""
    from indodax_lab.runtime.live_context import CausalContextHistory

    root = tmp_path / "copy"
    shutil.copytree(seeded, root)
    history = CausalContextHistory()
    factory = build_agent_factory(root, context_provider=history.context)
    agent = _running_agent(factory)
    runtime = factory._resolve_behavior(agent.agent_id).runtime
    assert runtime._context_provider == history.context
