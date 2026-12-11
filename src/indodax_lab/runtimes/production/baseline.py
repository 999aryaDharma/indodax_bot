"""The bot's slice of a shared Indodax account (CR-20261022 §3 "sub-akun bot").

The account may also hold the owner's own IDR and coins. At genesis the bot records a baseline per
currency, ``venue total - bot ledger``; from then on reconciliation compares the bot ledger with
``venue - baseline`` and only sees the bot's own open orders and fills. A manual trade by the owner
moves the venue totals, so reconciliation halts new entries until the owner re-baselines
explicitly (never automatically, never while a bot order is open). Every baseline is appended to a
journal next to the current one.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance


class BaselineError(RuntimeError):
    pass


def compute_baseline(
    account: VenueAccountSnapshot,
    *,
    ledger_cash: Decimal,
    ledger_positions: Mapping[str, Decimal],
    tracked_pairs: Iterable[str],
) -> dict[str, Decimal]:
    """Per-currency amount that is not the bot's: venue total minus bot ledger."""
    wanted = {"idr": ledger_cash}
    for pair in tracked_pairs:
        wanted[pair.split("_")[0]] = ledger_positions.get(pair, Decimal("0"))
    zero = VenueBalance(currency="", available=Decimal("0"), hold=Decimal("0"))
    return {cur: account.balances.get(cur, zero).total - mine for cur, mine in wanted.items()}


class BaselineStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.journal = self.path.with_suffix(".journal.jsonl")

    def load(self) -> dict[str, Decimal] | None:
        if not self.path.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return {cur: Decimal(value) for cur, value in raw["balances"].items()}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BaselineError("BASELINE_CORRUPT") from exc

    def save(
        self, balances: Mapping[str, Decimal], *, reason: str, actor: str, at: datetime
    ) -> None:
        record = {
            "at": at.astimezone(UTC).isoformat(),
            "reason": reason,
            "actor": actor,
            "balances": {cur: str(value) for cur, value in sorted(balances.items())},
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
        temp = self.path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(self.path)


class BotScopedClient:
    """Read client restricted to the bot: balances minus baseline, only the bot's orders/fills."""

    def __init__(
        self,
        inner: Any,
        baseline: Callable[[], Mapping[str, Decimal] | None],
        is_bot_order: Callable[[str], bool],
        is_bot_client_order: Callable[[str], bool] = lambda _client_order_id: False,
    ) -> None:
        self.inner = inner
        self._baseline = baseline
        self._is_bot_order = is_bot_order
        self._is_bot_client_order = is_bot_client_order
        #: pair -> newest fill time of the last RAW page when it came back full: the owner's fills
        #: count against the venue's page limit too, so saturation is judged before filtering.
        self.saturated: dict[str, Any] = {}

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        baseline = self._baseline()
        if baseline is None:
            raise BaselineError("BASELINE_NOT_RECORDED")
        account = self.inner.get_account_snapshot()
        balances = dict(account.balances)
        for cur, offset in baseline.items():
            held = balances.get(cur, VenueBalance(currency=cur, available=Decimal("0"),
                                                  hold=Decimal("0")))
            balances[cur] = replace(held, available=held.available - offset)
        return VenueAccountSnapshot(server_time=account.server_time, balances=balances)

    def get_open_orders(self, pair: str) -> tuple[Any, ...]:
        return tuple(o for o in self.inner.get_open_orders(pair) if self._is_bot_order(o.order_id))

    def get_trade_fills(self, pair: str, **kwargs: Any) -> tuple[Any, ...]:
        fills = self.inner.get_trade_fills(pair, **kwargs)
        limit = kwargs.get("limit")
        if fills and limit and len(fills) >= limit:
            self.saturated[pair] = max(f.timestamp for f in fills)
        else:
            self.saturated.pop(pair, None)
        # A fill of an order whose venue id the bot never learned (an UNKNOWN submit) is still
        # the bot's when it carries one of the bot's client order ids.
        return tuple(
            f for f in fills
            if self._is_bot_order(f.order_id)
            or bool(
                (cid := getattr(f, "client_order_id", None)) and self._is_bot_client_order(cid)
            )
        )

    def get_order(self, pair: str, order_id: str) -> Any:
        return self.inner.get_order(pair, order_id)
