"""The research kernel keeps positions: sized entries, fills in the ledger, exits from fills.

Before this, the experiment and shadow kernels submitted every raw intent (0.1 BTC on IDR 500,000),
never applied a fill to cash or positions and never opened exit state, so no run had a single
SELL. These tests pin the minimum a backtest or a forward shadow needs to be evidence at all.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.execution.simulator_venue import SimulatorVenueAdapter
from indodax_lab.execution.state_store import ExecutionStateStore
from indodax_lab.runtime.candidate import CanonicalMarketEvent
from indodax_lab.runtime.exits import exit_decisions
from indodax_lab.runtime.kernel import RuntimeKernel
from indodax_lab.runtime.research_risk import research_risk_stage

T0 = datetime(2025, 1, 1, tzinfo=UTC)
CASH = Decimal("500000")


def _event(seq: int, close: str, low: str | None = None) -> CanonicalMarketEvent:
    end = T0 + timedelta(hours=seq)
    price = Decimal(close)
    bar = MarketBar(
        pair="eth_idr",
        open_time=end - timedelta(hours=1),
        close_time=end,
        open=price,
        high=price + 50,
        low=Decimal(low) if low else price - 50,
        close=price,
        base_volume=Decimal("1"),
        quote_volume=price,
    )
    return CanonicalMarketEvent(
        event_id=f"feed:{seq}",
        feed_id="feed",
        sequence=seq,
        pair="eth_idr",
        event_time=end,
        available_at=end,
        observation=bar,
    )


class _Candidate:
    """Buys on the listed sequences (stop 200 below close); exits come from the exit state."""

    plan_digest = "p" * 64
    candidate_digest = None

    def __init__(self, buy_on: set[int]) -> None:
        self._buy_on = buy_on

    def evaluate(self, event, state):
        intents = []
        bar = event.observation
        if event.sequence in self._buy_on:
            intents.append(
                SignalIntent(
                    intent_id=f"buy-{event.sequence}",
                    decision_ts=event.event_time,
                    pair=bar.pair,
                    side=OrderSide.BUY,
                    desired_qty=Decimal("100"),  # IDR 1,000,000: far above the pool
                    limit_price=bar.close,
                    stop_loss=bar.close - 200,
                    strategy_id="c02",
                )
            )
        for decision in exit_decisions(state.exit_state, bar):
            intents.append(
                SignalIntent(
                    intent_id=f"exit-{event.sequence}",
                    decision_ts=event.event_time,
                    pair=decision.pair,
                    side=OrderSide.SELL,
                    desired_qty=decision.qty,
                    limit_price=decision.price,
                    strategy_id=decision.strategy_id,
                )
            )
        return tuple(intents)


def _kernel(tmp_path, buy_on: set[int]) -> tuple[RuntimeKernel, ExecutionStateStore]:
    store = ExecutionStateStore(tmp_path / "ns.db", namespace="ns", initial_cash=CASH)
    kernel = RuntimeKernel(
        candidate_runtime=_Candidate(buy_on),
        store=store,
        venue=SimulatorVenueAdapter(clock=lambda: T0),
        venue_name="simulator",
        risk_stage=research_risk_stage(CASH),
        keep_positions=True,
    )
    return kernel, store


def test_entry_is_sized_by_the_risk_policy_and_settled_in_the_ledger(tmp_path) -> None:
    kernel, store = _kernel(tmp_path, buy_on={20, 21})
    for seq in range(1, 22):
        kernel.process(_event(seq, "10000"))
    snapshot = store.restore()
    # 25% of equity per pair caps it (risk budget IDR 4,000 / 200 stop = 20 units is larger).
    assert snapshot.positions["eth_idr"]["base_qty"] == Decimal("12.5")
    assert snapshot.cash == CASH - Decimal("125000")
    assert len(snapshot.orders) == 1  # the second BUY while holding the pair is not sent
    held = kernel._exits.for_pair("eth_idr")  # noqa: SLF001
    assert held is not None and held.qty == Decimal("12.5")
    # Opened at 9800 (the intent's stop); bar 21 trails it to high 10050 - 2 x ATR(100).
    assert held.stop_loss == Decimal("9850")


def test_stop_hit_sells_the_held_quantity_and_closes_the_exit_state(tmp_path) -> None:
    kernel, store = _kernel(tmp_path, buy_on={20})
    for seq in range(1, 21):
        kernel.process(_event(seq, "10000"))
    kernel.process(_event(21, "9750", low="9700"))
    snapshot = store.restore()
    sides = sorted(order["side"] for order in snapshot.orders.values())
    assert sides == ["buy", "sell"]
    assert snapshot.positions["eth_idr"]["base_qty"] == 0
    # Sold at min(close, stop) = 9750: 12.5 * 9750 back into cash, fees not modelled here.
    assert snapshot.cash == CASH - Decimal("125000") + Decimal("121875")
    assert kernel._exits.for_pair("eth_idr") is None  # noqa: SLF001


def test_exit_state_survives_a_restart_from_the_store(tmp_path) -> None:
    kernel, store = _kernel(tmp_path, buy_on={20})
    for seq in range(1, 22):
        kernel.process(_event(seq, "10000"))
    expected = kernel._exits  # noqa: SLF001

    fresh, _ = _kernel(tmp_path, buy_on=set())
    fresh.restore_exits()
    assert fresh._exits == expected  # noqa: SLF001
    assert fresh._exits.for_pair("eth_idr").bars_held == 1  # noqa: SLF001


def test_without_a_portfolio_view_the_risk_stage_admits_nothing() -> None:
    from indodax_lab.runtime.candidate import RuntimeState

    stage = research_risk_stage(CASH)
    intent = SignalIntent(
        intent_id="x",
        decision_ts=T0,
        pair="eth_idr",
        side=OrderSide.BUY,
        desired_qty=Decimal("1"),
        limit_price=Decimal("10000"),
        stop_loss=Decimal("9800"),
        strategy_id="c02",
    )
    assert stage((intent,), RuntimeState(runtime_plan_digest="p" * 64)) == ()


def test_order_and_fill_times_are_market_time_not_collection_time(tmp_path) -> None:
    """A replayed dataset's event_time is when we collected the candle (long after its close)."""
    kernel, store = _kernel(tmp_path, buy_on={20})
    for seq in range(1, 21):
        event = _event(seq, "10000")
        collected = event.event_time + timedelta(days=600)
        late = {"event_time": collected, "available_at": collected}
        kernel.process(event.model_copy(update=late))
    (stamp,) = kernel.order_times.values()
    assert stamp == (T0 + timedelta(hours=20)).isoformat()
    assert kernel.window["end"] == stamp


def test_a_forward_shadow_pays_the_taker_fee_of_each_side(tmp_path) -> None:
    """Shadow evidence charged nothing; with the venue's rates each fill pays, rounded up."""
    store = ExecutionStateStore(tmp_path / "ns.db", namespace="ns", initial_cash=CASH)
    kernel = RuntimeKernel(
        candidate_runtime=_Candidate({20}),
        store=store,
        venue=SimulatorVenueAdapter(clock=lambda: T0),
        venue_name="simulator",
        risk_stage=research_risk_stage(CASH),
        keep_positions=True,
        fee_rates={OrderSide.BUY: Decimal("0.002111"), OrderSide.SELL: Decimal("0.004211")},
    )
    for seq in range(1, 21):
        kernel.process(_event(seq, "10000"))
    kernel.process(_event(21, "9750", low="9700"))
    buy_fee = Decimal("264")  # 125000 x 0.2111% = 263.875, up to the rupiah
    sell_fee = Decimal("514")  # 121875 x 0.4211% = 513.21
    assert store.restore().cash == CASH - Decimal("125000") - buy_fee + Decimal("121875") - sell_fee
