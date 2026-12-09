"""Regime trend hold (C13): long while the causal daily regime is bull, cash otherwise.

Contract:
- regime in ``hold_regimes`` -> BUY with a fixed disaster stop ``disaster_stop_pct`` below the
  close (the risk stage needs a stop to size; the exit state leaves it fixed, see
  ``runtime/exits.py: FIXED_STOP_COMPONENTS``); the risk stage skips a BUY on a held pair;
- any other known regime -> SELL (capped to what is held, nothing when flat);
- regime missing, stale or unknown -> abstain: neither a new entry nor a forced exit.

Evidence: docs/research/swing-models-2026-12.md (the same rule as a hold/cash switch, 2021-2026).
Strategies only emit intents, never orders.
"""

from __future__ import annotations

import math
from decimal import Decimal
from pathlib import Path

import pandas as pd

from indodax_lab.backtest.costs import OrderSide
from indodax_lab.contracts.decision import SignalIntent
from indodax_lab.strategies.base import DecisionFrame, StrategySpecification
from indodax_lab.strategies.registry import StrategyRegistry

# A SELL asks for everything; the risk stage caps it to the held quantity.
SELL_ALL_QTY = Decimal("1000000000")


def load_c13_specification(
    config_path: str | Path = "configs/strategies/C13_v1.yaml",
) -> StrategySpecification:
    return StrategyRegistry().load_specification_from_yaml(config_path)


def c13_decide(
    frame: DecisionFrame, spec: StrategySpecification | None = None
) -> list[SignalIntent]:
    spec = spec or load_c13_specification()
    hold = {str(r).lower() for r in spec.parameters.get("hold_regimes", ["bull"])}
    stop_pct = float(spec.parameters.get("disaster_stop_pct", 0.15))
    desired_qty = Decimal(str(spec.parameters.get("desired_qty", "0.1")))
    if not 0.0 < stop_pct < 1.0:
        return []
    intents: list[SignalIntent] = []
    for pair in frame.eligible_pairs:
        rows = frame.get_pair_features(pair)
        if rows.empty:
            continue
        row = rows.iloc[-1]
        if pd.to_datetime(row["decision_ts"], utc=True) != pd.Timestamp(frame.as_of):
            continue  # the event bar's own row only, never an older one
        regime = row.get("regime")
        if regime is None or pd.isna(regime) or str(regime).lower() == "unknown":
            continue
        try:
            close = float(row["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0.0:
            continue
        stamp = int(frame.as_of.timestamp())
        if str(regime).lower() in hold:
            intents.append(SignalIntent(
                intent_id=f"c13_{pair}_{stamp}", decision_ts=frame.as_of, pair=pair,
                side=OrderSide.BUY, desired_qty=desired_qty, limit_price=Decimal(str(close)),
                stop_loss=Decimal(str(close * (1.0 - stop_pct))), strategy_id=spec.strategy_id,
            ))
        else:
            intents.append(SignalIntent(
                intent_id=f"c13_{pair}_{stamp}_exit", decision_ts=frame.as_of, pair=pair,
                side=OrderSide.SELL, desired_qty=SELL_ALL_QTY, limit_price=Decimal(str(close)),
                strategy_id=spec.strategy_id,
            ))
    return intents
