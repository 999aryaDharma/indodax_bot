"""Resolve the fee rates a read model may apply, or say exactly why none may be used.

An unverified schedule is never used (`lookup_cost` refuses it), so net figures appear only once
the schedule's evidence is verified by governance.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from indodax_lab.backtest.costs import (
    UnknownCostScheduleError,
    UnverifiedCostScheduleError,
    load_cost_schedule_table,
    lookup_cost,
)

_tables: dict[tuple[str, int], Any] = {}


def _table(path: Path) -> Any:
    """Parsing the YAML took ~0.4 s per call on ASUS; keep it until the file changes."""
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _tables:
        _tables.clear()
        _tables[key] = load_cost_schedule_table(path)
    return _tables[key]


def resolve_fee_rates(
    path: Path, *, market: str = "spot_idr", now: datetime | None = None
) -> dict[str, Any]:
    """Taker rates (the conservative role) in force now, or {"blocked": reason}."""
    moment = now or datetime.now(UTC)
    try:
        table = _table(path)
        buy = lookup_cost(table, market=market, side="buy", role="taker", fee_basis_ts=moment)
        sell = lookup_cost(table, market=market, side="sell", role="taker", fee_basis_ts=moment)
    except UnverifiedCostScheduleError as exc:
        return {"blocked": f"COST_SCHEDULE_NOT_VERIFIED:{str(exc).split(':', 1)[-1]}"}
    except (UnknownCostScheduleError, OSError, ValueError) as exc:
        return {"blocked": f"COST_SCHEDULE_UNAVAILABLE:{type(exc).__name__}"}
    return {
        "buy_rate": str(buy.total_rate),
        "sell_rate": str(sell.total_rate),
        "schedule_id": f"{buy.schedule_id}+{sell.schedule_id}",
    }
