"""Live trader against a simulated exchange: approval-gated entries, automatic exits (CR-20261022).

No network, no credentials. The simulated exchange keeps balances, open orders and fills the way
the Indodax read/trade clients expose them, so the real reconciliation, fill ingestion, permits,
router and pipeline run unchanged.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from indodax_lab.backtest.costs import OrderRole, OrderSide
from indodax_lab.backtest.events import MarketBar
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.control.approval import ManualApprovalStore, ProposalStatus
from indodax_lab.control.mode import DurableModeStore, ExecutionMode
from indodax_lab.execution.fake_venue import DeterministicFakeVenue
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance, VenueFill
from indodax_lab.execution.oms import OmsOrderState
from indodax_lab.market.health import MarketHealthState
from indodax_lab.risk.engine import RiskEngine
from indodax_lab.risk.liquidity_gate import BookLevel, OrderBookSnapshot
from indodax_lab.runtime.candidate import CanonicalMarketEvent
from indodax_lab.runtime.exits import ExitState, exit_decisions
from indodax_lab.runtimes.production.baseline import BaselineError
from indodax_lab.runtimes.production.live import LiveTrader
from indodax_lab.runtimes.production.release_agents import ReleaseAgent, ReleaseAgentSpec

PAIR = "btc_idr"
START = datetime(2026, 10, 22, 10, 0, 30, tzinfo=UTC)
PRICE = Decimal("1000000000")


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Exchange(DeterministicFakeVenue):
    """Fake venue plus the read side: balances move with fills."""

    def __init__(self, clock: Clock, idr: str = "2000000", btc: str = "0") -> None:
        super().__init__()
        self.clock = clock
        self.balances = {"idr": Decimal(idr), "btc": Decimal(btc), "eth": Decimal("0")}
        self.fills: list[VenueFill] = []
        self.price = {PAIR: PRICE, "eth_idr": Decimal("50000000")}
        self.submitted: list = []
        self.hold: dict[str, Decimal] = {}  # coins locked by the owner's own open orders

    def submit_order(self, order):  # noqa: ANN001
        venue_order = super().submit_order(order)
        self.submitted.append(venue_order)
        return venue_order

    def fill(self, venue_order_id: str, qty: Decimal, price: Decimal, fee: Decimal) -> None:
        order = self.simulate_fill(venue_order_id, qty, price)
        base = order.pair.split("_")[0]
        sign = 1 if order.side == OrderSide.BUY else -1
        self.balances[base] += sign * qty
        self.balances["idr"] -= sign * qty * price + fee
        self.fills.append(VenueFill(
            fill_id=f"t{len(self.fills) + 1}", order_id=venue_order_id,
            client_order_id=order.client_order_id, pair=order.pair, side=order.side,
            role=OrderRole.TAKER, qty=qty, quote_qty=qty * price, price=price, commission=fee,
            commission_asset="idr", timestamp=self.clock(),
        ))

    # read client
    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return VenueAccountSnapshot(
            server_time=self.clock(),
            balances={
                c: VenueBalance(c, v - self.hold.get(c, Decimal("0")),
                                self.hold.get(c, Decimal("0")))
                for c, v in self.balances.items()
            },
        )

    def get_open_orders(self, pair: str) -> tuple:
        return tuple(o for o in self.orders.values() if o.pair == pair and o.status == "open")

    def get_trade_fills(self, pair: str, *, start_time_ms: int, end_time_ms: int, **_kw) -> tuple:
        return tuple(
            f for f in self.fills
            if f.pair == pair and start_time_ms <= f.timestamp.timestamp() * 1000 <= end_time_ms
        )


class Gateway:
    def __init__(self, exchange: Exchange) -> None:
        self.exchange = exchange

    def get_market_snapshot(self, pair: str, as_of_utc=None, **_kw):  # noqa: ANN001
        price = self.exchange.price[pair]
        return SimpleNamespace(
            pair=pair, last_price=price, bid=price, ask=price,
            health=SimpleNamespace(state=MarketHealthState.HEALTHY, is_clean=True),
        )


class Runtime:
    """Candidate stand-in: buys when told, exits through the real exit rules."""

    plan_digest = "a" * 64
    candidate_digest = "b" * 64
    required_window = None

    def __init__(self) -> None:
        self.buy: tuple[Decimal, Decimal] | None = None

    def evaluate(self, event, state):  # noqa: ANN001
        bar = event.observation
        out = []
        if self.buy is not None:
            stop, target = self.buy
            out.append(SignalIntent(
                intent_id=f"i{event.event_id}", decision_ts=event.event_time, pair=bar.pair,
                side=OrderSide.BUY, desired_qty=Decimal("1"), limit_price=bar.close,
                stop_loss=stop, take_profit=target, strategy_id="C07",
            ))
            self.buy = None
        for decision in exit_decisions(state.exit_state or ExitState(), bar):
            out.append(SignalIntent(
                intent_id=f"x{event.event_id}", decision_ts=event.event_time, pair=bar.pair,
                side=OrderSide.SELL, desired_qty=decision.qty, limit_price=decision.price,
                strategy_id="C07",
            ))
        return tuple(out)


def _agent(agent_id: str, runtime: Runtime, pair: str = PAIR) -> ReleaseAgent:
    spec = ReleaseAgentSpec(
        agent_id=agent_id, pair=pair, agent_kind="TA", candidate="1" * 64, plan="2" * 64,
        pipeline="3" * 64, strategies=(), strategy_specs=(),
    )
    return ReleaseAgent(
        spec=spec, candidate=SimpleNamespace(candidate=SimpleNamespace(candidate_id=agent_id)),
        runtime=runtime,
    )


def _bar(close_time: datetime, close: Decimal, low: Decimal | None = None,
         pair: str = PAIR) -> CanonicalMarketEvent:
    low = low if low is not None else close * Decimal("0.999")
    bar = MarketBar(
        pair=pair, open_time=close_time - timedelta(hours=1), close_time=close_time,
        open=close, high=close * Decimal("1.001"), low=low, close=close,
        base_volume=Decimal("10"), quote_volume=close * 10,
    )
    return CanonicalMarketEvent(
        event_id=f"{pair}-{int(close_time.timestamp())}", feed_id="f", sequence=1, pair=pair,
        event_time=close_time, available_at=close_time, observation=bar, quality_ref=None,
    )


def _book(exchange: Exchange, pair: str = PAIR) -> OrderBookSnapshot:
    price = exchange.price[pair]
    return OrderBookSnapshot(
        pair=pair,
        asks=(BookLevel(price=price * Decimal("1.0005"), qty=Decimal("100")),),
        bids=(BookLevel(price=price * Decimal("0.9995"), qty=Decimal("100")),),
        venue_ts=None, received_at=exchange.clock(),
    )


@pytest.fixture
def world(tmp_path: Path):
    clock = Clock()
    exchange = Exchange(clock)
    runtime = Runtime()
    notes: list[str] = []
    paused = {"value": False}

    def build(agents=None, *, root: Path = tmp_path / "prod") -> LiveTrader:
        trader = LiveTrader(
            root=root, release_id="rel-test",
            agents=agents or [_agent("btc-c07", runtime)],
            venue=exchange, reader=exchange, gateway=Gateway(exchange),
            depth=lambda pair: _book(exchange, pair),
            mode_store=DurableModeStore(root / "mode.json"),
            risk_engine=RiskEngine(kill_switch_path=root / "kill.sentinel",
                                   throttle_history_path=root / "throttle.json"),
            approvals=ManualApprovalStore(persistence_path=root / "approvals.json"),
            entries_paused=lambda: paused["value"], notify=notes.append, clock=clock,
        )
        trader.start()
        return trader

    return SimpleNamespace(clock=clock, exchange=exchange, runtime=runtime, notes=notes,
                           paused=paused, build=build)


def _warm(trader: LiveTrader, agent_id: str = "btc-c07", pair: str = PAIR, n: int = 20) -> None:
    last = START.replace(minute=0, second=0) - timedelta(hours=1)
    for k in range(n, 0, -1):
        trader.process(agent_id, _bar(last - timedelta(hours=k - 1), PRICE, pair=pair))


def _ready(world) -> LiveTrader:
    trader = world.build()
    _warm(trader)
    trader.sync()
    assert trader.report.healthy, trader.report.issues
    assert trader.resume(actor="owner") == ()
    return trader


def _signal(world, trader: LiveTrader, stop: Decimal = PRICE * Decimal("0.99")):
    world.runtime.buy = (stop, PRICE * Decimal("1.03"))
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0), PRICE))
    return [p for p in trader.approvals.get_all() if p.status == ProposalStatus.PENDING]


def test_genesis_opens_the_pool_and_records_the_owner_baseline(world) -> None:
    trader = world.build()
    assert trader.ledger.cash == Decimal("500000")
    assert trader.baselines.load() == {"idr": Decimal("1500000"), "btc": Decimal("0")}
    assert trader.mode_store.get_effective_mode() == ExecutionMode.RECOVERY


def test_no_entry_is_proposed_before_the_owner_resumes(world) -> None:
    trader = world.build()
    _warm(trader)
    trader.sync()
    assert _signal(world, trader) == []
    assert trader.status["btc-c07"].reason.startswith("MODE_NOT_MANUAL_APPROVAL")


def test_live_agents_say_entries_are_blocked_and_keep_the_last_skipped_signal(world) -> None:
    """In RECOVERY the console said RUNNING, and the next bar erased the skipped BUY."""
    trader = world.build()
    _warm(trader)
    trader.sync()
    assert _signal(world, trader) == []
    world.runtime.buy = None
    world.clock.advance(hours=1)
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0) + timedelta(hours=1), PRICE))
    [row] = trader.agents_view().data
    assert row.status.startswith("RUNNING:ENTRIES_BLOCKED:RECOVERY"), row.status
    assert "last skip" in row.status and "MODE_NOT_MANUAL_APPROVAL" in row.status, row.status


def test_replayed_history_never_proposes(world) -> None:
    trader = _ready(world)
    world.runtime.buy = (PRICE * Decimal("0.99"), None)
    trader.process("btc-c07", _bar(START - timedelta(hours=5), PRICE))
    assert not trader.approvals.get_all()
    assert trader.status["btc-c07"].status == "WARMING"


def test_entry_waits_for_approval_then_fills_and_the_stop_exits_without_approval(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    order = proposal.order
    assert order.side == OrderSide.BUY and order.limit_price == PRICE
    assert order.desired_qty * (PRICE - PRICE * Decimal("0.99")) <= Decimal("4000")
    assert order.desired_qty * PRICE <= Decimal("125000")  # 25% of the pool

    world.clock.advance(seconds=20)
    trader.sync()
    assert world.exchange.submitted == []  # not approved: nothing at the venue

    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    world.clock.advance(seconds=20)
    trader.sync()
    [sent] = world.exchange.submitted
    assert sent.side == OrderSide.BUY and sent.original_qty == order.desired_qty

    world.clock.advance(seconds=20)
    world.exchange.fill(sent.order_id, sent.original_qty, PRICE, fee=Decimal("300"))
    trader.sync()
    assert trader.report.healthy, trader.report.issues
    assert trader.ledger.positions[PAIR].base_qty == sent.original_qty
    [armed] = trader.book.exits.positions
    assert armed.stop_loss == PRICE * Decimal("0.99")
    assert trader.book.owners[PAIR] == "btc-c07"

    world.clock.advance(hours=1)
    world.exchange.price[PAIR] = PRICE * Decimal("0.985")
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0) + timedelta(hours=1),
                                   PRICE * Decimal("0.985"), low=PRICE * Decimal("0.98")))
    [_, sell] = world.exchange.submitted
    assert sell.side == OrderSide.SELL and sell.original_qty == sent.original_qty
    assert sell.price == PRICE * Decimal("0.985") * Decimal("0.9995")  # marketable: best bid

    world.clock.advance(seconds=20)
    world.exchange.fill(sell.order_id, sell.original_qty, sell.price, fee=Decimal("300"))
    trader.sync()
    assert trader.report.healthy, trader.report.issues
    assert PAIR not in trader.ledger.positions or trader.ledger.positions[PAIR].base_qty == 0
    assert trader.book.exits.positions == () and PAIR not in trader.book.owners
    assert any("tertutup" in note for note in world.notes)


def test_a_second_agent_on_an_occupied_pair_is_skipped(world) -> None:
    other = Runtime()
    trader = world.build([_agent("btc-c07", world.runtime), _agent("btc-c02", other)])
    _warm(trader)
    _warm(trader, "btc-c02")
    trader.sync()
    assert trader.resume(actor="owner") == ()
    assert len(_signal(world, trader)) == 1
    other.buy = (PRICE * Decimal("0.99"), None)
    trader.process("btc-c02", _bar(START.replace(minute=0, second=0), PRICE))
    assert len(trader.approvals.get_all()) == 1
    assert trader.status["btc-c02"].reason == "PAIR_OCCUPIED"


def test_owner_trading_the_same_account_halts_entries_until_rebaseline(world) -> None:
    trader = _ready(world)
    world.exchange.balances["idr"] -= Decimal("100000")  # owner withdrew or bought by hand
    world.clock.advance(seconds=20)
    trader.sync()
    assert not trader.report.healthy
    assert _signal(world, trader) == []
    assert trader.status["btc-c07"].reason == "RECONCILIATION_UNHEALTHY"
    trader.rebaseline(actor="owner", reason="manual trade")
    trader.sync()
    assert trader.report.healthy


def test_rebaseline_is_refused_while_a_bot_order_is_open(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    with pytest.raises(BaselineError, match="REBASELINE_REFUSED_OPEN_BOT_ORDERS"):
        trader.rebaseline(actor="owner", reason="x")


def test_an_unfilled_entry_is_cancelled_after_its_ttl(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    world.clock.advance(seconds=901)
    trader.sync()
    [order] = trader.oms.load_all_orders()
    assert order.state == OmsOrderState.CANCELLED


def test_an_expired_approval_never_reaches_the_venue(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    world.clock.advance(seconds=601)
    trader.sync()
    assert world.exchange.submitted == []


def test_price_drift_after_approval_blocks_the_entry(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    world.exchange.price[PAIR] = PRICE * Decimal("1.01")
    trader.sync()
    assert world.exchange.submitted == []
    assert any("belum dieksekusi" in note for note in world.notes)


def _filled_position(world) -> LiveTrader:
    trader = _ready(world)
    [proposal] = _signal(world, trader)
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    [sent] = world.exchange.submitted
    world.clock.advance(seconds=20)
    world.exchange.fill(sent.order_id, sent.original_qty, PRICE, fee=Decimal("300"))
    trader.sync()
    return trader


def test_the_kill_switch_stops_even_exits(world) -> None:
    trader = _filled_position(world)
    trader.risk_engine.trigger_kill_switch("OWNER")
    world.clock.advance(hours=1)
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0) + timedelta(hours=1),
                                   PRICE, low=PRICE * Decimal("0.98")))
    assert len(world.exchange.submitted) == 1  # only the entry


def _stop_bar(trader: LiveTrader, world) -> None:
    world.clock.advance(hours=1)
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0) + timedelta(hours=1),
                                   PRICE, low=PRICE * Decimal("0.98")))


def _sells(world) -> list:
    return [o for o in world.exchange.submitted if o.side == OrderSide.SELL]


def test_an_automatic_kill_switch_still_lets_the_stop_out(world) -> None:
    trader = _filled_position(world)
    trader.risk_engine.trigger_kill_switch("ORDER_SUBMIT_UNKNOWN")
    _stop_bar(trader, world)
    assert len(_sells(world)) == 1


def test_a_failed_read_while_exiting_does_not_disable_the_stop(world) -> None:
    trader = _filled_position(world)
    real, calls = trader.gateway.get_market_snapshot, {"n": 0}

    def flaky(pair, as_of_utc=None, **kw):  # noqa: ANN001
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("ticker timeout")
        return real(pair, as_of_utc, **kw)

    trader.gateway.get_market_snapshot = flaky
    _stop_bar(trader, world)
    assert _sells(world) == []  # the read failed after the exit order was persisted
    world.clock.advance(seconds=20)
    trader.sync()
    assert len(_sells(world)) == 1
    states = {o.internal_order_id: o.state for o in trader.oms.load_all_orders()}
    assert OmsOrderState.NEW not in states.values()
    assert OmsOrderState.REJECTED in states.values()  # the undispatched one, never at the venue


def test_an_entry_never_dispatched_is_released_after_its_proposal_expires(world) -> None:
    trader = _ready(world)
    [proposal] = _signal(world, trader)

    def refuse(*_args, **_kwargs):  # noqa: ANN002, ANN003
        raise PermissionError("GATE_REFUSED")

    trader.gate.authorize = refuse
    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    [order] = trader.oms.load_all_orders()
    assert order.state == OmsOrderState.NEW and world.exchange.submitted == []
    world.clock.advance(seconds=601)
    trader.sync()
    [order] = trader.oms.load_all_orders()
    assert order.state == OmsOrderState.REJECTED
    assert trader._reservations() == {}
    assert trader._entry_block_reason(PAIR, world.clock()) is None


def test_the_owners_coins_on_hold_do_not_shrink_the_bots_exit(world) -> None:
    world.exchange.balances["btc"] = Decimal("0.5")  # the owner's own coins, in the baseline
    trader = _filled_position(world)
    bot_qty = trader.ledger.positions[PAIR].base_qty
    world.exchange.hold["btc"] = Decimal("0.5")  # owner places a sell order with their coins
    _stop_bar(trader, world)
    [sell] = _sells(world)
    assert sell.original_qty == bot_qty


def test_exits_still_run_while_entries_are_paused_and_reconciliation_is_red(world) -> None:
    trader = _filled_position(world)
    world.paused["value"] = True
    world.exchange.balances["idr"] += Decimal("1")  # owner deposit: entry reconciliation red
    world.clock.advance(seconds=20)
    trader.sync()
    assert not trader.report.healthy
    world.clock.advance(hours=1)
    trader.process("btc-c07", _bar(START.replace(minute=0, second=0) + timedelta(hours=1),
                                   PRICE, low=PRICE * Decimal("0.98")))
    assert world.exchange.submitted[-1].side == OrderSide.SELL


def test_a_restart_keeps_the_armed_exit_and_comes_back_in_recovery(world, tmp_path: Path) -> None:
    trader = _filled_position(world)
    stop = trader.book.exits.positions[0].stop_loss
    again = world.build()
    assert again.mode_store.get_effective_mode() == ExecutionMode.RECOVERY
    assert again.book.exits.positions[0].stop_loss == stop
    assert again.ledger.positions[PAIR].base_qty > 0
    again.sync()
    assert again.report.healthy, again.report.issues


def test_resume_is_refused_without_a_healthy_reconciliation(world) -> None:
    trader = world.build()
    assert "RECONCILIATION_GATE_FAILED" in trader.resume(actor="owner")


def test_console_reads_show_agents_orders_and_positions(world) -> None:
    trader = _filled_position(world)
    [row] = trader.agents_view().data
    assert row.pair == PAIR and row.owned_qty > 0 and row.kind == "TA"
    snapshot = trader.execution_view().restore()
    assert snapshot.positions[PAIR]["base_qty"] > 0
    assert len(snapshot.orders) == 1 and snapshot.cash < Decimal("500000")


# -- the trader process composition (env -> app + trader), still against the simulated exchange --


@pytest.fixture(scope="module")
def staged_release(tmp_path_factory) -> Path:
    import sys

    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from indodax_lab.cli.export_release import build_entry
    from indodax_lab.paper.research_composition import research_resolver
    from indodax_lab.runtimes.production.release_agents import write_release
    from scripts.seed_local_research import seed_research_workspace

    research = tmp_path_factory.mktemp("research")
    seed_research_workspace(research)
    cid = research_resolver(research).candidates.list_candidates()[0].candidate_id
    out = tmp_path_factory.mktemp("staged")
    write_release(out, "rel-1", [build_entry(research, "btc-c07", PAIR, cid)])
    return out / "release"


def _env(root: Path) -> dict[str, str]:
    return {
        "PRODUCTION_NAMESPACE": "production", "PRODUCTION_STATE_ROOT": str(root),
        "PRODUCTION_TRADING_MODE": "MANUAL_APPROVAL",
        "PRODUCTION_OPERATOR_ALLOWLIST": "owner@example.com",
    }


def _client(app, host: str = "127.0.0.1"):
    from fastapi.testclient import TestClient

    async def wrapped(scope, receive, send):  # noqa: ANN001
        if scope["type"] == "http":
            scope = dict(scope, client=(host, 5000))
        await app(scope, receive, send)

    return TestClient(wrapped)


def test_trader_process_serves_controls_and_resumes_through_the_trader(
    staged_release: Path, tmp_path: Path
) -> None:
    import shutil

    from indodax_lab.runtimes.production.trader import compose

    root = tmp_path / "prod"
    shutil.copytree(staged_release, root / "release")
    clock = Clock()
    exchange = Exchange(clock)
    app, trader, runner = compose(
        _env(root), trading_client=exchange, read_client=exchange, gateway=Gateway(exchange),
        depth=lambda pair: _book(exchange, pair), telegram=None,
    )
    trader.clock = clock
    trader.start()
    trader.sync()
    client = _client(app)
    owner = {"Tailscale-User-Login": "owner@example.com"}

    # Found on the first ASUS deploy: the console must show the trader's report, not UNAVAILABLE.
    app.state.resolve_production_service().clock = clock  # one clock, as in production
    recon = client.get("/api/v1/production/reconciliation", headers=owner).json()
    assert recon["data"]["evidence"]["status"] == "AVAILABLE", recon
    assert recon["data"]["healthy"] is True
    # The rest of the console QA findings (2026-12-07): every page tells the trader's truth.
    get = lambda path: client.get(f"/api/v1/production/{path}", headers=owner).json()["data"]  # noqa: E731
    detail = get("reconciliation/detail")
    assert detail["result"] == "MATCH" and detail["last_run_at"], detail
    assert [c["result"] for c in detail["checks"]] == ["MATCH"]
    mode = get("mode")
    assert mode["evidence"]["status"] == "AVAILABLE" and mode["effective_mode"] == "RECOVERY", mode
    release = get("release/detail")
    assert release["evidence"]["status"] == "AVAILABLE", release
    assert release["release_id"] == json.loads((root / "release" / "agents.json").read_text())[
        "release_id"]
    assert all(c["status"] != "FAIL" for c in release["checks"]) and release["checks"]
    assert get("venue-health")["trade_client_in_use"] is True
    [slots] = [i for i in get("risk-limits")["items"] if i["key"] == "open_positions"]
    assert slots["basis"] == "BOT_LEDGER" and Decimal(slots["used"]) == 0, slots

    state = client.get("/api/v1/production/command-state", headers=owner).json()["data"]
    assert state["entries_paused"] is True and state["can_control"] is True
    agents = client.get("/api/v1/production/agents", headers=owner).json()["data"]["data"]
    assert [(a["strategy_id"], a["pair"]) for a in agents] == [("btc-c07", PAIR)]

    body = {"request_id": "r1", "reason": "go", "expected_revision": state["command_revision"]}
    receipt = client.post("/api/v1/production/commands/resume", json=body, headers=owner)
    assert receipt.status_code == 200, receipt.text
    assert trader.mode_store.get_effective_mode() == ExecutionMode.MANUAL_APPROVAL
    assert app.state.command_store.is_entries_paused() is False

    anonymous = client.post("/api/v1/production/commands/resume", json={**body, "request_id": "r2"})
    assert anonymous.status_code == 403


def test_resume_is_refused_by_the_trader_gates(staged_release: Path, tmp_path: Path) -> None:
    import shutil

    from indodax_lab.runtimes.production.trader import compose

    root = tmp_path / "prod"
    shutil.copytree(staged_release, root / "release")
    exchange = Exchange(Clock())
    app, trader, _runner = compose(
        _env(root), trading_client=exchange, read_client=exchange, gateway=Gateway(exchange),
        depth=lambda pair: _book(exchange, pair), telegram=None,
    )
    trader.start()  # no sync yet: no reconciliation evidence
    client = _client(app)
    owner = {"Tailscale-User-Login": "owner@example.com"}
    rev = client.get("/api/v1/production/command-state", headers=owner).json()["data"]
    response = client.post(
        "/api/v1/production/commands/resume",
        json={"request_id": "r1", "reason": "go", "expected_revision": rev["command_revision"]},
        headers=owner,
    )
    assert response.status_code == 409
    assert "RECONCILIATION_GATE_FAILED" in response.json()["detail"]["failed_gates"]
    assert app.state.command_store.is_entries_paused() is True


def test_trader_refuses_anything_but_manual_approval(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.trader import TraderConfigError, compose

    env = {**_env(tmp_path), "PRODUCTION_TRADING_MODE": "AUTONOMOUS_LIMITED"}
    with pytest.raises(TraderConfigError, match="MANUAL_APPROVAL"):
        compose(env, telegram=None)


def test_a_second_trader_on_the_same_root_is_refused(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.trader import SingleWriterLock, TraderConfigError

    first = SingleWriterLock(tmp_path).acquire()
    try:
        with pytest.raises(TraderConfigError, match="TRADER_ALREADY_RUNNING"):
            SingleWriterLock(tmp_path).acquire()
    finally:
        first.release()
    SingleWriterLock(tmp_path).acquire().release()


def test_the_read_only_console_still_refuses_the_trade_key(tmp_path: Path) -> None:
    from indodax_lab.runtimes.production.control_plane import create_production_app_from_env

    env = {"INDODAX_VIEW_API_KEY": "k", "INDODAX_VIEW_SECRET_KEY": "s",
           "PRODUCTION_NAMESPACE": "production", "PRODUCTION_STATE_ROOT": str(tmp_path),
           "PRODUCTION_OPERATOR_ALLOWLIST": "a@b", "INDODAX_TRADE_API_KEY": "t"}
    with pytest.raises(ValueError, match="TRADING_CREDENTIALS_PRESENT"):
        create_production_app_from_env(env, client_factory=lambda **_: None)


def test_a_console_approval_is_what_sends_the_order(staged_release: Path, tmp_path: Path) -> None:
    import shutil

    from indodax_lab.control.approval import TradePlan, approval_binding_hash
    from indodax_lab.execution.oms import OmsStateMachine
    from indodax_lab.runtimes.production.trader import compose

    root = tmp_path / "prod"
    shutil.copytree(staged_release, root / "release")
    clock = Clock()
    clock.now = datetime.now(UTC)  # the console judges proposal expiry by the wall clock
    exchange = Exchange(clock)
    app, trader, _runner = compose(
        _env(root), trading_client=exchange, read_client=exchange, gateway=Gateway(exchange),
        depth=lambda pair: _book(exchange, pair), telegram=None,
    )
    trader.clock = clock
    trader.start()
    trader.sync()
    client = _client(app)
    owner = {"Tailscale-User-Login": "owner@example.com"}
    rev = client.get("/api/v1/production/command-state", headers=owner).json()["data"]
    assert client.post("/api/v1/production/commands/resume", headers=owner, json={
        "request_id": "r1", "reason": "go", "expected_revision": rev["command_revision"],
    }).status_code == 200

    qty = Decimal("0.0001")
    order = OmsStateMachine.create(
        internal_order_id="intent-web", client_order_id="c-web", pair=PAIR, side=OrderSide.BUY,
        desired_qty=qty, created_at=clock(), limit_price=PRICE,
    )
    proposal = trader.approvals.propose(order, at=clock(), plan=TradePlan(
        strategy_id="C07", agent_kind="TA", entry_price=PRICE, stop_loss=PRICE * Decimal("0.99"),
        signal_at=clock(),
    ))
    trader.sync()
    assert exchange.submitted == []

    rev = client.get("/api/v1/production/command-state", headers=owner).json()["data"]
    decided = client.post("/api/v1/production/commands/approvals/decide", headers=owner, json={
        "request_id": "d1", "reason": "ok", "expected_revision": rev["command_revision"],
        "proposal_id": proposal.proposal_id, "decision": "APPROVE",
        "proposal_hash": approval_binding_hash(proposal),
    })
    assert decided.status_code == 200 and decided.json()["status"] == "APPLIED", decided.text
    clock.advance(seconds=15)
    trader.sync()
    [sent] = exchange.submitted
    assert sent.client_order_id == "c-web" and sent.original_qty == qty


def test_console_reconciliation_is_the_traders_report(world) -> None:
    trader = world.build()
    assert trader.reconciliation_view().evidence.reason == "NO_RUN_YET"
    trader.sync()
    view = trader.reconciliation_view()
    assert view.healthy is True and view.mismatch_count == 0
    world.clock.advance(seconds=121)
    assert trader.reconciliation_view().evidence.reason == "RECONCILIATION_STALE"


def test_a_new_proposal_is_announced_on_the_extra_channel(world) -> None:
    trader = _ready(world)
    seen: list[str] = []
    trader.on_proposal = seen.append
    [proposal] = _signal(world, trader)
    assert len(seen) == 1 and proposal.proposal_id in seen[0] and "stop" in seen[0]


# -- cross-pair agents (C04/C11/C12 shape): one decision per timestamp on the shared pool --


def _cross_agent(decide, pairs=(PAIR, "eth_idr")):  # noqa: ANN001
    from indodax_lab.runtimes.production.release_agents import CrossPairAgent, CrossPairAgentSpec

    spec = CrossPairAgentSpec(agent_id="rot-c04", strategy="c04", pairs=pairs,
                              strategy_spec="4" * 64)
    return CrossPairAgent(spec=spec, decide=decide)


def _cross_trader(world, tmp_path: Path, decide) -> LiveTrader:  # noqa: ANN001
    root = tmp_path / "cross"
    trader = LiveTrader(
        root=root, release_id="rel-x", agents=[], cross_agents=[_cross_agent(decide)],
        venue=world.exchange, reader=world.exchange, gateway=Gateway(world.exchange),
        depth=lambda pair: _book(world.exchange, pair),
        mode_store=DurableModeStore(root / "mode.json"),
        risk_engine=RiskEngine(kill_switch_path=root / "kill.sentinel",
                               throttle_history_path=root / "throttle.json"),
        approvals=ManualApprovalStore(persistence_path=root / "approvals.json"),
        entries_paused=lambda: False, notify=world.notes.append, clock=world.clock,
    )
    trader.start()
    last = START.replace(minute=0, second=0) - timedelta(hours=1)
    for k in range(60, 0, -1):
        for pair in (PAIR, "eth_idr"):
            price = world.exchange.price[pair]
            trader.process("rot-c04", _bar(last - timedelta(hours=k - 1), price, pair=pair))
    trader.sync()
    assert trader.resume(actor="owner") == ()
    return trader


def test_cross_pair_agent_decides_once_per_aligned_timestamp(world, tmp_path: Path) -> None:
    calls: list = []
    eth = world.exchange.price["eth_idr"]

    def decide(frame):  # noqa: ANN001
        calls.append(frame.as_of)
        return [SignalIntent(intent_id="e1", decision_ts=frame.as_of, pair="eth_idr",
                             side=OrderSide.BUY, desired_qty=Decimal("1"), limit_price=eth,
                             stop_loss=eth * Decimal("0.98"), strategy_id="C04")]

    trader = _cross_trader(world, tmp_path, decide)
    calls.clear()
    now_bar = START.replace(minute=0, second=0)
    trader.process("rot-c04", _bar(now_bar, PRICE))  # btc alone: not aligned yet
    assert calls == []
    trader.process("rot-c04", _bar(now_bar, eth, pair="eth_idr"))
    trader.process("rot-c04", _bar(now_bar, eth, pair="eth_idr"))  # duplicate: no second call
    assert calls == [now_bar]
    [proposal] = trader.approvals.get_all()
    assert proposal.order.pair == "eth_idr" and proposal.plan.strategy_id == "C04"
    assert trader.agents_view().data[0].pair == "btc_idr,eth_idr"

    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    [sent] = world.exchange.submitted
    world.clock.advance(seconds=20)
    world.exchange.fill(sent.order_id, sent.original_qty, eth, fee=Decimal("100"))
    trader.sync()
    assert trader.book.owners["eth_idr"] == "rot-c04"
    world.clock.advance(hours=1)
    trader.process("rot-c04", _bar(now_bar + timedelta(hours=1), eth, low=eth * Decimal("0.97"),
                                   pair="eth_idr"))
    assert world.exchange.submitted[-1].side == OrderSide.SELL


def test_cross_pair_entries_without_a_stop_are_refused(world, tmp_path: Path) -> None:
    def decide(frame):  # noqa: ANN001 - C11 shape: cash-bounded, no stop
        return [SignalIntent(intent_id="c11", decision_ts=frame.as_of, pair=PAIR,
                             side=OrderSide.BUY, desired_qty=Decimal("0.0001"),
                             limit_price=PRICE, strategy_id="C11")]

    trader = _cross_trader(world, tmp_path, decide)
    now_bar = START.replace(minute=0, second=0)
    trader.process("rot-c04", _bar(now_bar, PRICE))
    trader.process("rot-c04", _bar(now_bar, world.exchange.price["eth_idr"], pair="eth_idr"))
    assert not trader.approvals.get_all()
    assert trader.status["rot-c04"].reason == "STOP_LOSS_REQUIRED"


def test_the_trader_feeds_incidents_equity_and_audit_while_it_serves(monkeypatch, tmp_path):
    """The stores exist only to be fed: without the observation cycle no incident ever opens."""
    import types

    import uvicorn
    from fastapi import FastAPI

    from indodax_lab.api.services import observation_cycle
    from indodax_lab.paper import live_feed
    from indodax_lab.runtimes.production import trader as module

    app = FastAPI()
    fake = types.SimpleNamespace(start=lambda: None, sync=lambda: None, pairs=("btc_idr",),
                                 context=None)
    lock = types.SimpleNamespace(acquire=lambda: lock, release=lambda: None)
    started: list = []

    def observe(app_, seconds):
        stop = __import__("threading").Event()
        started.append((app_, seconds, stop))
        return None, stop

    monkeypatch.setattr(module, "compose", lambda env: (app, fake, None))
    monkeypatch.setattr(module, "SingleWriterLock", lambda root: lock)
    monkeypatch.setattr(observation_cycle, "start_observation_thread", observe)
    monkeypatch.setattr(live_feed, "BoundedShadowFeed", lambda *a, **k: types.SimpleNamespace(
        run=lambda: None))
    monkeypatch.setattr(live_feed, "public_candle_fetcher", lambda *a, **k: None)

    def serve(app_, **_kw):
        for handler in app_.router.on_startup:
            handler()
        assert [(a, s) for a, s, _ in started] == [(app, 30.0)]
        for handler in app_.router.on_shutdown:
            handler()

    monkeypatch.setattr(uvicorn, "run", serve)
    monkeypatch.setattr(module, "state_root_from_env", lambda env: tmp_path)
    module.run({})

    assert started[0][2].is_set()  # stopped with the server


def test_the_trader_restarts_a_market_feed_that_raised() -> None:
    """A feed exception left the live agents without bars (and so without exits) for good."""
    import threading

    from indodax_lab.runtimes.production.trader import keep_running

    stop, calls = threading.Event(), []

    def feed() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise AttributeError("first bar")
        stop.set()  # the second run ends normally, as on SIGTERM

    keep_running(feed, stop, retry_seconds=0)
    assert len(calls) == 2


def test_two_agents_share_a_pair_first_filled_owns_it_and_only_the_owner_exits(world) -> None:
    """ADR-011 (owner, 2026-12-08): several agents may watch one pair (TA, TA+ML, ...). One
    position per pair stays (Policy v1): the agent whose entry fills owns the pair, the others
    are refused PAIR_OCCUPIED, only the owner's exit rules sell, and the pair frees on close."""
    ml = Runtime()
    trader = world.build([_agent("btc-c07", world.runtime), _agent("btc-c07-m01", ml)])
    for agent_id in ("btc-c07", "btc-c07-m01"):
        _warm(trader, agent_id)
    trader.sync()
    assert trader.resume(actor="owner") == ()
    hour = START.replace(minute=0, second=0)
    stop = PRICE * Decimal("0.99")

    world.runtime.buy = (stop, None)
    trader.process("btc-c07", _bar(hour, PRICE))
    ml.buy = (stop, None)
    trader.process("btc-c07-m01", _bar(hour, PRICE))  # a live proposal already claims the pair
    [proposal] = [p for p in trader.approvals.get_all() if p.status == ProposalStatus.PENDING]
    assert trader.status["btc-c07-m01"].reason == "PAIR_OCCUPIED"

    trader.approvals.approve(proposal.proposal_id, operator_id="owner", at=world.clock())
    trader.sync()
    [sent] = world.exchange.submitted
    world.clock.advance(seconds=20)
    world.exchange.fill(sent.order_id, sent.original_qty, PRICE, fee=Decimal("300"))
    trader.sync()
    assert trader.book.owners[PAIR] == "btc-c07"
    rows = {row.strategy_id: row for row in trader.agents_view().data}
    assert rows["btc-c07"].owned_qty > 0 and rows["btc-c07-m01"].owned_qty == 0

    world.clock.advance(hours=1)
    stop_bar = _bar(hour + timedelta(hours=1), PRICE, low=PRICE * Decimal("0.98"))
    trader.process("btc-c07-m01", stop_bar)  # not the owner: its exit rules hold nothing
    assert len(world.exchange.submitted) == 1
    trader.process("btc-c07", stop_bar)
    [_entry, exit_order] = world.exchange.submitted
    assert exit_order.side == OrderSide.SELL
    world.clock.advance(seconds=20)
    world.exchange.fill(exit_order.order_id, exit_order.original_qty, stop, fee=Decimal("300"))
    trader.sync()
    assert PAIR not in trader.book.owners  # closed: the pair is free for any of its agents

    world.clock.advance(hours=1)
    trader.sync()  # a fresh reconciliation, as the sync loop gives every 30 s
    ml.buy = (stop, None)
    trader.process("btc-c07-m01", _bar(hour + timedelta(hours=2), PRICE))
    pending = [p for p in trader.approvals.get_all() if p.status == ProposalStatus.PENDING]
    assert [trader.book.planned_agent[p.order.internal_order_id] for p in pending] == [
        "btc-c07-m01"
    ]


def test_the_feed_warms_up_as_many_bars_as_the_longest_model_window(world, tmp_path) -> None:
    from indodax_lab.runtimes.production.trader import warmup_bars

    gated = Runtime()
    gated.required_window = 400
    trader = world.build([_agent("btc-c07", world.runtime), _agent("btc-c07-m01", gated)])
    assert warmup_bars(trader) == 400
    assert warmup_bars(world.build(root=tmp_path / "ta")) == 100
