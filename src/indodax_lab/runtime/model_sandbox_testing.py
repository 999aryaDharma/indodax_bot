"""Worker factories that misbehave on purpose, for the sandbox tests only (never used at runtime)."""

from __future__ import annotations

import os
import time
from typing import Any


def misbehaving_factory(spec: dict[str, Any]) -> Any:
    """A model that answers 0.7, optionally slowly, fatly, by crashing or by failing to load."""
    if spec.get("fail_load") or (spec.get("fail_load_path") and os.path.exists(spec["fail_load_path"])):
        raise RuntimeError("cannot load")
    ballast: list[bytearray] = []

    class _Handle:
        meta = {"sequence_length": 1, "latency_ms": 0.1, "veto_capable": True, "feature_set": "tabular_bar_v1"}

        @staticmethod
        def predict(names: Any, rows: Any) -> list[float]:
            if spec.get("crash"):
                os._exit(3)
            if spec.get("raise"):
                raise ValueError("model bug")
            if spec.get("delay_ms"):
                time.sleep(spec["delay_ms"] / 1000.0)
            if spec.get("alloc_mb"):
                ballast.append(bytearray(int(spec["alloc_mb"]) * 1024 * 1024))
                for index in range(0, len(ballast[-1]), 4096):  # touch every page: resident, not just reserved
                    ballast[-1][index] = 1
            return [0.7 for _ in rows]

    return _Handle()
