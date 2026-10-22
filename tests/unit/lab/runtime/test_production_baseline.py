from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance
from indodax_lab.runtimes.production.baseline import (
    BaselineError,
    BaselineStore,
    BotScopedClient,
    compute_baseline,
)

NOW = datetime(2026, 10, 22, tzinfo=UTC)


def _account(idr: str, btc: str, btc_hold: str = "0") -> VenueAccountSnapshot:
    return VenueAccountSnapshot(
        server_time=NOW,
        balances={
            "idr": VenueBalance("idr", Decimal(idr), Decimal("0")),
            "btc": VenueBalance("btc", Decimal(btc), Decimal(btc_hold)),
        },
    )


def test_genesis_baseline_leaves_exactly_the_bot_pool_visible() -> None:
    account = _account("2000000", "0.01")
    baseline = compute_baseline(
        account, ledger_cash=Decimal("500000"), ledger_positions={}, tracked_pairs=["btc_idr"]
    )
    assert baseline == {"idr": Decimal("1500000"), "btc": Decimal("0.01")}

    inner = SimpleNamespace(
        get_account_snapshot=lambda: account,
        get_open_orders=lambda pair: (SimpleNamespace(order_id="bot-1"),
                                      SimpleNamespace(order_id="owner-9")),
        get_trade_fills=lambda pair, **kw: (SimpleNamespace(order_id="owner-9"),),
    )
    client = BotScopedClient(inner, lambda: baseline, lambda oid: oid.startswith("bot"))
    scoped = client.get_account_snapshot()
    assert scoped.balances["idr"].total == Decimal("500000")
    assert scoped.balances["btc"].total == Decimal("0")
    assert [o.order_id for o in client.get_open_orders("btc_idr")] == ["bot-1"]
    assert client.get_trade_fills("btc_idr") == ()


def test_an_owner_trade_shows_up_as_a_difference_not_as_bot_money() -> None:
    baseline = {"idr": Decimal("1500000"), "btc": Decimal("0.01")}
    after_owner_buy = _account("1900000", "0.02")
    inner = SimpleNamespace(get_account_snapshot=lambda: after_owner_buy)
    scoped = BotScopedClient(inner, lambda: baseline, lambda oid: False).get_account_snapshot()
    assert scoped.balances["idr"].total == Decimal("400000")  # != ledger 500000 -> halt
    assert scoped.balances["btc"].total == Decimal("0.01")


def test_held_coins_stay_held_after_scoping() -> None:
    baseline = {"btc": Decimal("0.01")}
    inner = SimpleNamespace(get_account_snapshot=lambda: _account("0", "0.01", btc_hold="0.002"))
    scoped = BotScopedClient(inner, lambda: baseline, lambda oid: True).get_account_snapshot()
    assert scoped.balances["btc"].hold == Decimal("0.002")
    assert scoped.balances["btc"].total == Decimal("0.002")


def test_no_baseline_means_no_snapshot(tmp_path) -> None:
    store = BaselineStore(tmp_path / "baseline.json")
    client = BotScopedClient(SimpleNamespace(), store.load, lambda oid: True)
    with pytest.raises(BaselineError, match="BASELINE_NOT_RECORDED"):
        client.get_account_snapshot()


def test_store_round_trips_and_journals_every_baseline(tmp_path) -> None:
    store = BaselineStore(tmp_path / "baseline.json")
    store.save({"idr": Decimal("1")}, reason="GENESIS", actor="trader", at=NOW)
    store.save({"idr": Decimal("2")}, reason="REBASELINE", actor="owner", at=NOW)
    assert store.load() == {"idr": Decimal("2")}
    assert len(store.journal.read_text(encoding="utf-8").splitlines()) == 2
    store.path.write_text("{", encoding="utf-8")
    with pytest.raises(BaselineError, match="BASELINE_CORRUPT"):
        store.load()
