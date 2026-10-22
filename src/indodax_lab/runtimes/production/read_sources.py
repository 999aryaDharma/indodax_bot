"""Read-only observers of Production-owned state, for the console's composition root.

Everything here only observes. Handles are opened read-only, nothing is created or migrated, and
a source that is absent is simply not wired (its view then reports UNAVAILABLE). File names are a
convention of the state root until the Production writer defines its own layout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

EXECUTION_DB = "execution_state.sqlite3"
MODE_JOURNAL = "mode.json"
KILL_SWITCH_SENTINEL = "kill_switch.sentinel"
RISK_POLICY_FILE = "risk_policy.json"
TRADING_CREDENTIAL_NAMES = (
    "INDODAX_API_KEY",
    "INDODAX_SECRET_KEY",
    "INDODAX_TRADE_API_KEY",
    "INDODAX_TRADE_SECRET_KEY",
)


class ObservedMode:
    """Persisted mode as an observer sees it: requested mode and journal, no guessed effective."""

    def __init__(self, store: Any) -> None:
        self._store = store

    def verify_journal_integrity(self) -> bool:
        return self._store.verify_journal_integrity()

    def get_journal(self):
        return self._store.get_journal()

    def get_requested_mode(self):
        return self._store.get_requested_mode()

    def get_effective_mode(self):
        return None  # only the running Production process knows its effective mode


def discover_read_only_sources(root: Path, namespace: str) -> dict[str, Any]:
    """Existing execution store, mode journal and kill-switch sentinel under `root`, read-only.

    The kill switch is wired only when its sentinel exists: an in-memory trip inside the Production
    process cannot be known from here, so absence is "unknown", not "not tripped".
    """
    sources: dict[str, Any] = {}
    db = root / EXECUTION_DB
    if db.is_file():
        from indodax_lab.execution.state_store import ExecutionStateStore

        sources["execution_store"] = ExecutionStateStore(db, namespace=namespace, read_only=True)
    journal = root / MODE_JOURNAL
    if journal.is_file():
        from indodax_lab.control.mode import DurableModeStore

        sources["mode_store"] = ObservedMode(DurableModeStore(journal, read_only=True))
    sentinel = root / KILL_SWITCH_SENTINEL
    if sentinel.exists():
        from indodax_lab.risk.engine import RiskEngine

        sources["risk_engine"] = RiskEngine(kill_switch_path=sentinel)
    return sources


def risk_policy_reader(root: Path):
    """Callable returning the Production risk policy file if present and valid, else None."""

    def read():
        path = root / RISK_POLICY_FILE
        if not path.is_file():
            return None
        from indodax_lab.backtest.risk import RiskPolicy

        try:
            return RiskPolicy.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError:
            return None

    return read
