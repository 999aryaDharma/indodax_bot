"""Integration tests for RW6-01: Separate shared-capital Portfolio Shadow.

Actor: opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)

Acceptance Criteria:
- RW6-01-AC0: Simultaneous intents cannot overspend shared cash.
  Evidence: test_rw6_01_0
- RW6-01-AC1: Same-pair conflicts resolve by declared stable policy (reject overlapping
  pair owners at manifest validation, resolve contention by stable policy).
  Evidence: test_rw6_01_1
- RW6-01-AC2: Reordered callback delivery yields identical allocation.
  Evidence: test_rw6_01_2
- RW6-01-AC3: Shared run cannot mutate any isolated agent.
  Evidence: test_rw6_01_3
- RW6-01-AC4: Attributed totals reconcile once to shared ledger.
  Evidence: test_rw6_01_4
- RW6-01-AC5: Replay exact Production candidate set (BTC-C07, ETH-C02, SOL-C02)
  and allocation policy through shared-capital arbitration.
  Evidence: test_rw6_01_program_5
- RW6-01-AC6: Independent tournament outcomes cannot qualify aggregate Production
  capital contention.
  Evidence: test_rw6_01_program_6
- RW6-01-AC7: Shared capital qualification records candidate set feature triggers
  and persistence workload fingerprint.
  Evidence: test_rw6_01_capacity_7

Constraints:
- Tests must use tmp_path, fake clocks, in-memory/tmp DBs only.
- Never connect to real venues, real network, or live credentials.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.paper.agents import AgentFactory
from indodax_lab.paper.portfolio_shadow import (
    PortfolioShadowManifest,
    PortfolioShadowService,
    TournamentCannotQualifyError,
)
from indodax_lab.paper.tournament_service import (
    ComparisonReport,
)
from indodax_lab.portfolio.allocation import AllocationPolicy
from indodax_lab.runtime.candidate import CanonicalMarketEvent

BASE_TS = datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC)
SHA_BTC = "1" * 64
SHA_ETH = "2" * 64
SHA_SOL = "3" * 64


def _cand_ref(cand_id: str, sha: str) -> ArtifactRef:
    return ArtifactRef(kind="candidate", id=cand_id, version="v1", sha256=sha)


def _make_canonical_event(
    event_id: str,
    pair: str = "btc_idr",
    close_price: Decimal = Decimal("1000000000"),
    sequence: int = 1,
    event_time: datetime | None = None,
) -> CanonicalMarketEvent:
    ts = event_time or BASE_TS
    return CanonicalMarketEvent(
        event_id=event_id,
        feed_id="feed-indodax",
        sequence=sequence,
        pair=pair,
        event_time=ts,
        available_at=ts,
        observation=SimpleNamespace(
            close=close_price, high=close_price, low=close_price, open=close_price
        ),
    )


def _make_policy_v1(
    initial_cash: Decimal = Decimal("500000"),
    pair_owners: tuple[tuple[str, str], ...] = (
        ("btc_idr", "BTC-C07"),
        ("eth_idr", "ETH-C02"),
        ("sol_idr", "SOL-C02"),
    ),
    priorities: tuple[tuple[str, int], ...] = (
        ("BTC-C07", 10),
        ("ETH-C02", 5),
        ("SOL-C02", 1),
    ),
    max_pair_slots: int = 2,
) -> AllocationPolicy:
    return AllocationPolicy(
        policy_id="policy-v1-prod",
        version="1",
        is_qualified=True,
        cash_flow_rule_reviewed=True,
        strategy_priorities=priorities,
        pair_owners=pair_owners,
        max_risk_per_trade=Decimal("4000"),
        max_global_risk=Decimal("10000"),
        max_cluster_risk=Decimal("8000"),
        cluster_pairs=("btc_idr", "eth_idr", "sol_idr"),
        max_daily_loss=Decimal("15000"),
        max_pair_slots=max_pair_slots,
        max_pair_exposure_fraction=Decimal("0.25"),
        max_total_exposure_fraction=Decimal("0.50"),
        absolute_drawdown_allowance=Decimal("100000"),
        min_order_notional=Decimal("10000"),
    )


# ---------------------------------------------------------------------------
# RW6-01-AC0: Simultaneous intents cannot overspend shared cash
# ---------------------------------------------------------------------------


def test_rw6_01_0(tmp_path: Path) -> None:
    """RW6-01-AC0: Simultaneous intents cannot overspend shared cash.

    Even if multiple candidates submit buy intents whose total requested
    capital exceeds available shared cash (Rp 500,000), atomic reservations
    and central arbitration enforce that total allocated cash never exceeds
    the shared cash limit.
    """
    service = PortfolioShadowService(root=tmp_path / "shadow")
    policy = _make_policy_v1()
    manifest = PortfolioShadowManifest(
        manifest_id="psm_ac0",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
            _cand_ref("SOL-C02", SHA_SOL),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_shadow_ac0",
    )
    run = service.create(manifest)
    assert run.available_cash == Decimal("500000.00")

    # Candidate 1 requests notional that consumes cash; Candidate 2 also requests large notional
    # Total combined would exceed Rp 500,000
    intents = [
        SignalIntent(
            intent_id="intent_btc_01",
            decision_ts=BASE_TS,
            pair="btc_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.0003"),  # at 1,000,000,000 = 300,000 IDR
            limit_price=Decimal("1000000000"),
            stop_loss=Decimal("990000000"),  # 1% stop
            strategy_id="BTC-C07",
        ),
        SignalIntent(
            intent_id="intent_eth_01",
            decision_ts=BASE_TS,
            pair="eth_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.006"),  # at 50,000,000 = 300,000 IDR
            limit_price=Decimal("50000000"),
            stop_loss=Decimal("49500000"),  # 1% stop
            strategy_id="ETH-C02",
        ),
    ]

    event = _make_canonical_event("evt_simultaneous_01", pair="btc_idr")
    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }

    assessments, step_result = service.process_intents(
        intents, event=event, mark_prices=marks, run_id=run.run_id
    )

    # First intent (BTC-C07) has higher priority (10 vs 5) -> approved within limits
    assert assessments[0].strategy_id == "BTC-C07"
    assert assessments[0].approved is True

    # Total reserved/allocated cash must never exceed available shared cash (Rp 500,000)
    # Furthermore, exposure limits (25% per pair = 125,000) or total exposure (50% = 250,000)
    # cap allocations, and total cash committed never exceeds initial 500,000
    updated_run = service.get_run(run.run_id)
    assert updated_run.available_cash >= Decimal("0")
    total_committed = sum(
        (a.approved_notional + a.reserved_fee for a in assessments if a.approved), Decimal("0")
    )
    assert total_committed <= Decimal("500000.00")


# ---------------------------------------------------------------------------
# RW6-01-AC1: Same-pair conflicts resolve by declared stable policy
# ---------------------------------------------------------------------------


def test_rw6_01_1(tmp_path: Path) -> None:
    """RW6-01-AC1: Same-pair conflicts resolve by declared stable policy.

    1. Production qualification rejects overlapping pair owners at manifest validation.
    2. Same-pair contention in arbitration resolves deterministically by declared stable policy.
    """
    service = PortfolioShadowService(root=tmp_path / "shadow")

    # 1a. The policy contract itself rejects an overlapping owner table (PM-08-AC1).
    with pytest.raises(ValueError, match="OVERLAPPING_PAIR_OWNERS"):
        AllocationPolicy(
            policy_id="invalid-pair-owners",
            version="1",
            is_qualified=True,
            cash_flow_rule_reviewed=True,
            pair_owners=(
                ("btc_idr", "BTC-C07"),
                ("btc_idr", "BTC-Challenger"),  # Overlapping pair owner!
            ),
        )

    # 1b. Defense in depth: a policy object that bypassed its own validation
    # still cannot enter a Portfolio Shadow manifest.
    invalid_policy = AllocationPolicy.model_construct(
        policy_id="invalid-pair-owners",
        version="1",
        is_qualified=True,
        cash_flow_rule_reviewed=True,
        pair_owners=(
            ("btc_idr", "BTC-C07"),
            ("btc_idr", "BTC-Challenger"),  # Overlapping pair owner!
        ),
    )
    with pytest.raises(ValueError, match="OVERLAPPING_PAIR_OWNERS"):
        PortfolioShadowManifest(
            manifest_id="psm_invalid",
            candidate_refs=(
                _cand_ref("BTC-C07", SHA_BTC),
                _cand_ref("BTC-Challenger", SHA_ETH),
            ),
            initial_shared_cash=Decimal("500000.00"),
            allocation_policy=invalid_policy,
            namespace_id="ns_invalid",
        )

    # 2. Runtime contention on same pair resolves by declared stable policy
    # Policy with 2 candidates where Candidate A has priority 10 and Candidate B has priority 5
    policy = _make_policy_v1(
        pair_owners=(("btc_idr", "BTC-C07"),),
        priorities=(("BTC-C07", 10), ("BTC-Alt", 5)),
    )
    manifest = PortfolioShadowManifest(
        manifest_id="psm_ac1",
        candidate_refs=(_cand_ref("BTC-C07", SHA_BTC), _cand_ref("BTC-Alt", SHA_ETH)),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_shadow_ac1",
    )
    run = service.create(manifest)

    # Both candidates signal BUY on btc_idr at the same time
    intents = [
        SignalIntent(
            intent_id="intent_alt_01",
            decision_ts=BASE_TS,
            pair="btc_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.0001"),
            limit_price=Decimal("1000000000"),
            stop_loss=Decimal("990000000"),
            strategy_id="BTC-Alt",
        ),
        SignalIntent(
            intent_id="intent_c07_01",
            decision_ts=BASE_TS,
            pair="btc_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.0001"),
            limit_price=Decimal("1000000000"),
            stop_loss=Decimal("990000000"),
            strategy_id="BTC-C07",
        ),
    ]

    event = _make_canonical_event("evt_same_pair_01", pair="btc_idr")
    marks = {"btc_idr": Decimal("1000000000")}

    assessments, _ = service.process_intents(
        intents, event=event, mark_prices=marks, run_id=run.run_id
    )

    # Winning candidate MUST be BTC-C07 due to higher policy priority (10 > 5)
    # The conflicting intent is not allocated
    assert len(assessments) >= 1
    winner = next(a for a in assessments if a.approved)
    assert winner.strategy_id == "BTC-C07"


# ---------------------------------------------------------------------------
# RW6-01-AC2: Reordered callback delivery yields identical allocation
# ---------------------------------------------------------------------------


def test_rw6_01_2(tmp_path: Path) -> None:
    """RW6-01-AC2: Reordered callback delivery yields identical allocation.

    Permuting the order in which candidate callbacks/intents arrive for a
    given event produces 100% identical arbitration and cash reservations.
    """
    service1 = PortfolioShadowService(root=tmp_path / "shadow1")
    service2 = PortfolioShadowService(root=tmp_path / "shadow2")
    policy = _make_policy_v1()

    m1 = PortfolioShadowManifest(
        manifest_id="psm_order1",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
            _cand_ref("SOL-C02", SHA_SOL),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_order1",
    )
    m2 = PortfolioShadowManifest(
        manifest_id="psm_order2",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
            _cand_ref("SOL-C02", SHA_SOL),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_order2",
    )

    run1 = service1.create(m1)
    run2 = service2.create(m2)

    intent_btc = SignalIntent(
        intent_id="intent_btc",
        decision_ts=BASE_TS,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.0001"),
        limit_price=Decimal("1000000000"),
        stop_loss=Decimal("990000000"),
        strategy_id="BTC-C07",
    )
    intent_eth = SignalIntent(
        intent_id="intent_eth",
        decision_ts=BASE_TS,
        pair="eth_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.002"),
        limit_price=Decimal("50000000"),
        stop_loss=Decimal("49500000"),
        strategy_id="ETH-C02",
    )
    intent_sol = SignalIntent(
        intent_id="intent_sol",
        decision_ts=BASE_TS,
        pair="sol_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.05"),
        limit_price=Decimal("2000000"),
        stop_loss=Decimal("1950000"),
        strategy_id="SOL-C02",
    )

    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }
    event = _make_canonical_event("evt_reorder", pair="btc_idr")

    # Delivery Order 1: [BTC, ETH, SOL]
    assessments1, _ = service1.process_intents(
        [intent_btc, intent_eth, intent_sol], event=event, mark_prices=marks, run_id=run1.run_id
    )

    # Delivery Order 2: [SOL, BTC, ETH] (reordered callback delivery)
    assessments2, _ = service2.process_intents(
        [intent_sol, intent_btc, intent_eth], event=event, mark_prices=marks, run_id=run2.run_id
    )

    # Compare results across runs: exactly identical decisions and quantities
    by_id1 = {
        a.intent_id: (a.approved, a.approved_qty, a.approved_notional, a.reserved_risk)
        for a in assessments1
    }
    by_id2 = {
        a.intent_id: (a.approved, a.approved_qty, a.approved_notional, a.reserved_risk)
        for a in assessments2
    }
    assert by_id1 == by_id2

    # Available cash and reserved amounts match exactly
    u1 = service1.get_run(run1.run_id)
    u2 = service2.get_run(run2.run_id)
    assert u1.available_cash == u2.available_cash


# ---------------------------------------------------------------------------
# RW6-01-AC3: Shared run cannot mutate any isolated agent
# ---------------------------------------------------------------------------


def test_rw6_01_3(tmp_path: Path) -> None:
    """RW6-01-AC3: Shared run cannot mutate any isolated agent.

    Processing events, making allocations, and executing fills in the
    shared portfolio leaves isolated agent stores completely unchanged.
    """
    # 1. Set up isolated agents via AgentFactory
    agents_root = tmp_path / "agents"
    factory = AgentFactory(
        root=agents_root,
        candidate_resolver=lambda ref: SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest=f"plan_{ref.id}"
        ),
    )
    agent_manifest_a = AgentManifest(
        agent_id="agent_isolated_a",
        version="v1",
        candidate_ref=_cand_ref("cand_a", SHA_BTC),
        cohort_id="cohort_test",
        initial_virtual_cash=Decimal("1000000"),
        currency="IDR",
        runtime_policy_refs=(),
        namespace_id="ns_isolated_a",
        canonical_feed_identity="feed-btc",
    )
    factory.register(agent_manifest_a)
    factory.start("agent_isolated_a")

    agent_record_before = factory.get("agent_isolated_a")
    assert agent_record_before.lifecycle == "RUNNING"

    # Inspect isolated store snapshot before shared run
    store_a = factory.get_store("agent_isolated_a")
    snap_before = store_a.restore()
    initial_cash_before = snap_before.cash
    revision_before = snap_before.revision

    # 2. Set up and run PortfolioShadowService
    shadow_root = tmp_path / "shadow"
    service = PortfolioShadowService(root=shadow_root, agent_factory=factory)
    policy = _make_policy_v1()
    manifest = PortfolioShadowManifest(
        manifest_id="psm_isolated_check",
        candidate_refs=(_cand_ref("BTC-C07", SHA_BTC), _cand_ref("ETH-C02", SHA_ETH)),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_shared_portfolio",
    )
    run = service.create(manifest)

    # Process events and execute fills in shared run
    intent = SignalIntent(
        intent_id="intent_shared_01",
        decision_ts=BASE_TS,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.0001"),
        limit_price=Decimal("1000000000"),
        stop_loss=Decimal("990000000"),
        strategy_id="BTC-C07",
    )
    event = _make_canonical_event("evt_shared_01", pair="btc_idr")
    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }

    service.process_intents([intent], event=event, mark_prices=marks, run_id=run.run_id)

    # 3. Verify isolated agent store is 100% UNTOUCHED
    snap_after = store_a.restore()
    assert snap_after.cash == initial_cash_before
    assert snap_after.revision == revision_before
    assert snap_after.positions == snap_before.positions
    assert snap_after.feed_cursor == snap_before.feed_cursor

    agent_record_after = factory.get("agent_isolated_a")
    assert agent_record_after.lifecycle == agent_record_before.lifecycle
    assert agent_record_after.initial_cash == agent_record_before.initial_cash


# ---------------------------------------------------------------------------
# RW6-01-AC4: Attributed totals reconcile once to shared ledger
# ---------------------------------------------------------------------------


def test_rw6_01_4(tmp_path: Path) -> None:
    """RW6-01-AC4: Attributed totals reconcile once to shared ledger.

    Positions and cash attributed across candidates sum exactly to the
    shared portfolio ledger without duplication of shared equity.
    """
    service = PortfolioShadowService(root=tmp_path / "shadow")
    policy = _make_policy_v1()
    manifest = PortfolioShadowManifest(
        manifest_id="psm_reconcile",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_reconcile",
    )
    run = service.create(manifest)

    # Process and fill intent for BTC-C07
    intent_btc = SignalIntent(
        intent_id="intent_btc_rec",
        decision_ts=BASE_TS,
        pair="btc_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.0001"),
        limit_price=Decimal("1000000000"),
        stop_loss=Decimal("990000000"),
        strategy_id="BTC-C07",
    )
    intent_eth = SignalIntent(
        intent_id="intent_eth_rec",
        decision_ts=BASE_TS,
        pair="eth_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("0.002"),
        limit_price=Decimal("50000000"),
        stop_loss=Decimal("49500000"),
        strategy_id="ETH-C02",
    )

    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }
    event = _make_canonical_event("evt_rec_01", pair="btc_idr")

    service.process_intents(
        [intent_btc, intent_eth], event=event, mark_prices=marks, run_id=run.run_id
    )

    # Perform reconciliation
    report = service.reconcile(run.run_id)
    assert report.reconciled is True
    assert len(report.findings) == 0

    # Attributed positions sum exactly to total shared positions
    total_positions_count = len(report.positions)
    attributed_count = sum(
        len(cand_data["positions"]) for cand_data in report.candidate_attributions.values()
    )
    assert total_positions_count == attributed_count

    # Total cash reconciles cleanly without phantom equity
    assert report.total_cash + report.total_positions_cost_basis == Decimal("500000.00")


# ---------------------------------------------------------------------------
# RW6-01-AC5: Replay exact Production candidate set & allocation policy
# ---------------------------------------------------------------------------


def test_rw6_01_program_5(tmp_path: Path) -> None:
    """RW6-01-AC5: Replay exact Production candidate set and allocation policy.

    Replays BTC-C07 (btc_idr), ETH-C02 (eth_idr), SOL-C02 (sol_idr) through
    shared-capital arbitration under PM-08 policy v1 defaults:
    - IDR 500,000 capital, 2 max occupied pair slots, IDR 8,000 cluster ceiling.
    - 3 simultaneous signals arrive: first 2 are approved, 3rd is rejected by slot limit.
    """
    service = PortfolioShadowService(root=tmp_path / "shadow")
    policy = _make_policy_v1(max_pair_slots=2)
    manifest = PortfolioShadowManifest(
        manifest_id="psm_prod_replay",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
            _cand_ref("SOL-C02", SHA_SOL),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_prod_replay",
    )
    run = service.create(manifest)

    # All three candidates signal BUY simultaneously
    intents = [
        SignalIntent(
            intent_id="intent_btc_p5",
            decision_ts=BASE_TS,
            pair="btc_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.0001"),  # 100,000 IDR
            limit_price=Decimal("1000000000"),
            stop_loss=Decimal("990000000"),
            strategy_id="BTC-C07",
        ),
        SignalIntent(
            intent_id="intent_eth_p5",
            decision_ts=BASE_TS,
            pair="eth_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.002"),  # 100,000 IDR
            limit_price=Decimal("50000000"),
            stop_loss=Decimal("49500000"),
            strategy_id="ETH-C02",
        ),
        SignalIntent(
            intent_id="intent_sol_p5",
            decision_ts=BASE_TS,
            pair="sol_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.05"),  # 100,000 IDR
            limit_price=Decimal("2000000"),
            stop_loss=Decimal("1950000"),
            strategy_id="SOL-C02",
        ),
    ]

    event = _make_canonical_event("evt_p5", pair="btc_idr")
    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }

    assessments, _ = service.process_intents(
        intents, event=event, mark_prices=marks, run_id=run.run_id
    )

    # Priorities: BTC-C07 (10) > ETH-C02 (5) > SOL-C02 (1)
    # With max_pair_slots = 2:
    # BTC-C07: APPROVED
    # ETH-C02: APPROVED
    # SOL-C02: REJECTED with MAX_POSITIONS_REACHED
    by_strat = {a.strategy_id: a for a in assessments}
    assert by_strat["BTC-C07"].approved is True
    assert by_strat["ETH-C02"].approved is True
    assert by_strat["SOL-C02"].approved is False
    assert by_strat["SOL-C02"].reason_code == "MAX_POSITIONS_REACHED"


# ---------------------------------------------------------------------------
# RW6-01-AC6: Independent tournament outcomes cannot qualify aggregate contention
# ---------------------------------------------------------------------------


def test_rw6_01_program_6(tmp_path: Path) -> None:
    """RW6-01-AC6: Independent tournament outcomes cannot qualify Production contention.

    Independent per-pair or tournament results do not prove shared-capital
    behavior. Attempting to qualify candidates without shared-capital arbitration
    flags incompatibility in comparison and rejects release qualification.
    """
    agents_root = tmp_path / "agents"
    factory = AgentFactory(
        root=agents_root,
        candidate_resolver=lambda ref: SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest=f"plan_{ref.id}"
        ),
    )
    for aid, sha, cand_id in [("agent_btc", SHA_BTC, "BTC-C07"), ("agent_eth", SHA_ETH, "ETH-C02")]:
        m = AgentManifest(
            agent_id=aid,
            version="v1",
            candidate_ref=_cand_ref(cand_id, sha),
            cohort_id="cohort_tournament",
            initial_virtual_cash=Decimal("1000000"),
            currency="IDR",
            runtime_policy_refs=(),
            namespace_id=f"ns_{aid}",
            canonical_feed_identity="feed-btc",
        )
        factory.register(m)

    service = PortfolioShadowService(root=tmp_path / "shadow", agent_factory=factory)
    policy = _make_policy_v1()
    manifest = PortfolioShadowManifest(
        manifest_id="psm_ac6",
        candidate_refs=(_cand_ref("BTC-C07", SHA_BTC), _cand_ref("ETH-C02", SHA_ETH)),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_ac6",
    )
    run = service.create(manifest)

    # 1. Comparison report flags capital & contention incompatibility
    comparison = service.compare_with_agents(run.run_id, ["agent_btc", "agent_eth"])
    assert isinstance(comparison, ComparisonReport)
    assert comparison.comparable is False
    assert any(
        "SHARED_CAPITAL_CONTENTION_REQUIRED" in r for r in comparison.incompatibility_reasons
    )

    # 2. Gate verification rejects tournament-only evidence for shared-capital qualification
    with pytest.raises(
        TournamentCannotQualifyError, match="TOURNAMENT_CANNOT_QUALIFY_SHARED_CONTENTION"
    ):
        service.verify_qualification_eligibility(run.run_id, tournament_report=comparison)


# ---------------------------------------------------------------------------
# RW6-01-AC7: Workload fingerprint for feature triggers & persistence
# ---------------------------------------------------------------------------


def test_rw6_01_capacity_7(tmp_path: Path) -> None:
    """RW6-01-AC7: Workload fingerprint records feature triggers and persistence ops.

    Under ASUS capacity requirements (ASUS-BOT-CAPACITY-CROSSCHECK.md), shared
    capital qualification records candidate set, feature trigger counts,
    and a deterministic persistence workload fingerprint.
    """
    service = PortfolioShadowService(root=tmp_path / "shadow")
    policy = _make_policy_v1()
    manifest = PortfolioShadowManifest(
        manifest_id="psm_cap7",
        candidate_refs=(
            _cand_ref("BTC-C07", SHA_BTC),
            _cand_ref("ETH-C02", SHA_ETH),
            _cand_ref("SOL-C02", SHA_SOL),
        ),
        initial_shared_cash=Decimal("500000.00"),
        allocation_policy=policy,
        namespace_id="ns_cap7",
    )
    run = service.create(manifest)

    # Replay 3 market events
    marks = {
        "btc_idr": Decimal("1000000000"),
        "eth_idr": Decimal("50000000"),
        "sol_idr": Decimal("2000000"),
    }
    for i in range(1, 4):
        event = _make_canonical_event(f"evt_cap7_{i}", pair="btc_idr", sequence=i)
        intent = SignalIntent(
            intent_id=f"intent_cap7_{i}",
            decision_ts=BASE_TS,
            pair="btc_idr",
            side=OrderSide.BUY,
            desired_qty=Decimal("0.0001"),
            limit_price=Decimal("1000000000"),
            stop_loss=Decimal("990000000"),
            strategy_id="BTC-C07",
        )
        service.process_intents([intent], event=event, mark_prices=marks, run_id=run.run_id)

    fingerprint = service.get_workload_fingerprint(run.run_id)

    assert fingerprint.candidate_set == ("BTC-C07", "ETH-C02", "SOL-C02")
    assert fingerprint.feature_trigger_count == 3
    assert fingerprint.persistence_event_count >= 3
    assert len(fingerprint.fingerprint_sha256) == 64
    assert fingerprint.measured_host_artifact is not None
