"""Tournament arenas: per-pair leaderboards over live-shadow cohorts and finished experiments.

Fair game means comparing like with like. Experiments only share a board when they trade the same
single pair on the same dataset; multi-pair runs are excluded with a reason instead of being split
or guessed. Performance here is descriptive evidence: a rank is never a promotion decision. With
the verified taker rates in force, runs are ranked net of estimated fees; otherwise gross.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from indodax_lab.evaluation.trade_metrics import compute_gross_metrics

EXPERIMENT_NOTICE = (
    "Realized PnL over closed trades: gross, plus net of estimated taker fees when the fee "
    "schedule is verified (rank follows net then; without it net is unavailable and rank follows "
    "gross). Unrealized positions are not counted. "
    "Rank is evidence for review, not a promotion decision."
)
UNPAIRED_REASON = "Cohort has no pair, so it cannot be compared fairly per-pair"


def _unavailable(reason: str) -> dict[str, Any]:
    return {"status": "UNAVAILABLE", "reason": reason}


def _dataset_key(manifest: Mapping[str, Any]) -> tuple[str, str]:
    ref = manifest.get("dataset_ref") or {}
    return str(ref.get("id", "unknown")), str(ref.get("sha256", ""))


def build_experiment_arena(
    experiments: list[Mapping[str, Any]],
    trade_report: Callable[[str], Mapping[str, Any]],
    fees: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    known = fees is not None and "blocked" not in fees
    boards: dict[tuple[str, str, str], dict[str, Any]] = {}
    excluded: list[dict[str, Any]] = []

    for item in experiments:
        experiment_id = str(item["id"])
        manifest = item.get("manifest") or {}
        name = manifest.get("name")
        pairs = list(manifest.get("pairs") or [])
        if len(pairs) != 1:
            excluded.append(
                {
                    "experiment_id": experiment_id,
                    "name": name,
                    "reason": "MULTI_PAIR_NOT_COMPARABLE",
                }
            )
            continue
        try:
            report = trade_report(experiment_id)
            capital = Decimal(str(manifest.get("capital")))
            closed = list(report.get("closed_trades") or [])
            pnl = sum((Decimal(str(trade["realized_pnl"])) for trade in closed), Decimal(0))
            if capital <= 0:
                raise ValueError("CAPITAL_INVALID")
            net = (
                Decimal(compute_gross_metrics(closed, capital, fees)["net_pnl"]["value"])
                if known and closed
                else (pnl if known else None)  # no trade: nothing paid
            )
        except (Exception, InvalidOperation):  # noqa: BLE001 - unreadable evidence is excluded
            excluded.append(
                {"experiment_id": experiment_id, "name": name, "reason": "RESULT_UNREADABLE"}
            )
            continue

        pair = str(pairs[0])
        dataset_id, dataset_sha = _dataset_key(manifest)
        key = (pair, dataset_id, dataset_sha)
        board = boards.setdefault(
            key,
            {
                "pair": pair,
                "dataset_ref": manifest.get("dataset_ref"),
                "entries": [],
            },
        )
        board["entries"].append(
            {
                "experiment_id": experiment_id,
                "name": name,
                "capital": str(capital),
                "realized_pnl": str(pnl),
                "return_pct": str(pnl / capital * Decimal(100)),
                "net_pnl": None if net is None else str(net),
                "net_return_pct": None if net is None else str(net / capital * Decimal(100)),
                "closed_trades": len(closed),
                "win_rate": report.get("win_rate"),
                "win_rate_status": report.get("win_rate_status", "UNAVAILABLE"),
                "open_remnants": len(report.get("open_orders") or []),
            }
        )

    ordered = []
    for key in sorted(boards):
        board = boards[key]
        board["entries"].sort(
            key=lambda e: (-Decimal(e["net_return_pct"] or e["return_pct"]), e["experiment_id"])
        )
        for rank, entry in enumerate(board["entries"], start=1):
            entry["rank"] = rank
        ordered.append(board)
    return {
        "status": "AVAILABLE",
        "boards": ordered,
        "excluded": excluded,
        "fee_status": (
            f"ESTIMATED_TAKER:{fees['schedule_id']}"
            if known
            else (fees or {}).get("blocked") or "FEES_UNKNOWN"
        ),
        "notice": EXPERIMENT_NOTICE,
    }


def build_shadow_arena(
    cohorts: list[Mapping[str, Any]],
    leaderboard: Callable[[str], Mapping[str, Any]],
) -> dict[str, Any]:
    by_pair: dict[str, list[dict[str, Any]]] = {}
    unpaired: list[dict[str, Any]] = []
    for item in cohorts:
        cohort_id = str(item.get("cohort_id") or item["id"])
        manifest = item.get("manifest") or {}
        pair = manifest.get("pair")
        if not pair:
            unpaired.append(
                {
                    "cohort_id": cohort_id,
                    "agent_count": len(item.get("agent_ids") or []),
                    "reason": UNPAIRED_REASON,
                }
            )
            continue
        row: dict[str, Any] = {
            "cohort_id": cohort_id,
            "agent_ids": list(item.get("agent_ids") or []),
            "initial_virtual_cash": manifest.get("initial_virtual_cash"),
        }
        try:
            board = leaderboard(cohort_id)
            row.update(
                status="AVAILABLE",
                entries=list(board.get("entries") or []),
                excluded_entries=list(board.get("excluded_entries") or []),
                comparability_reasons=list(board.get("comparability_reasons") or []),
            )
        except Exception:  # noqa: BLE001 - reported, never silently dropped
            row.update(status="UNAVAILABLE", entries=[], excluded_entries=[])
        by_pair.setdefault(str(pair), []).append(row)
    return {
        "status": "AVAILABLE",
        "pairs": [
            {"pair": pair, "cohorts": sorted(rows, key=lambda r: r["cohort_id"])}
            for pair, rows in sorted(by_pair.items())
        ],
        "unpaired": unpaired,
    }


__all__ = ["build_experiment_arena", "build_shadow_arena", "_unavailable"]
