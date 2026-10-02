"""Production composition root: the read-only console wired to real Production-owned sources.

What this wires (all read-only):
- the account, open orders and fills through a view-only venue client (history calls only);
- the execution store (opened read-only), mode journal (observed, never rewritten) and the
  kill-switch sentinel, but only when they already exist under the state root. Starting this API
  never creates, migrates or writes Production state. The kill switch is reported only when the
  sentinel file exists (an in-memory trip elsewhere cannot be known from here).

What it deliberately does not wire: guarded commands (`enable_commands` stays False),
reconciliation, release and audit readers (no read model exists yet, so they report UNAVAILABLE),
and any credential discovery. The caller passes an already-built venue client; the Tailscale
allow-list is mandatory.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from indodax_lab.api.app import create_app
from indodax_lab.api.auth import tailscale_principal_resolver
from indodax_lab.api.services.venue_fills import VenueFillsReader
from indodax_lab.api.services.venue_health import InstrumentedVenueClient, VenueHealthRecorder

EXECUTION_DB = "execution_state.sqlite3"
MODE_JOURNAL = "mode.json"
KILL_SWITCH_SENTINEL = "kill_switch.sentinel"
ACCOUNT_AUTHORITY = "production.indodax.account"


@dataclass(frozen=True)
class ProductionRuntimeConfig:
    namespace: str
    state_root: Path
    allowed_logins: tuple[str, ...]

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ProductionRuntimeConfig:
        env = os.environ if environ is None else environ
        root = (env.get("INDODAX_PRODUCTION_STATE_ROOT") or "").strip()
        if not root:
            raise ValueError("PRODUCTION_STATE_ROOT_REQUIRED")
        logins = tuple(
            login.strip()
            for login in (env.get("INDODAX_ALLOWED_LOGINS") or "").split(",")
            if login.strip()
        )
        if not logins:
            raise ValueError("ALLOWED_LOGINS_REQUIRED")
        namespace = (env.get("INDODAX_PRODUCTION_NAMESPACE") or "production").strip()
        return cls(namespace=namespace, state_root=Path(root), allowed_logins=logins)


class _ObservedMode:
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


class _VenueAccount:
    """Account authority exposing only the read calls the console needs."""

    authority = ACCOUNT_AUTHORITY

    def __init__(self, client: Any) -> None:
        self._client = client

    def get_account_snapshot(self):
        return self._client.get_account_snapshot()

    def get_open_orders(self, pair: str):
        return self._client.get_open_orders(pair)


def build_production_app(config: ProductionRuntimeConfig, venue_client: Any) -> FastAPI:
    """Build the read-only Production API. Raises ValueError on an unsafe configuration."""
    if not config.allowed_logins:
        raise ValueError("ALLOWED_LOGINS_REQUIRED")
    root = Path(config.state_root)
    execution_store = mode_store = risk_engine = None

    db = root / EXECUTION_DB
    if db.is_file():
        from indodax_lab.execution.state_store import ExecutionStateStore

        execution_store = ExecutionStateStore(db, namespace=config.namespace, read_only=True)
    journal = root / MODE_JOURNAL
    if journal.is_file():
        from indodax_lab.control.mode import DurableModeStore

        mode_store = _ObservedMode(DurableModeStore(journal, read_only=True))
    if (root / KILL_SWITCH_SENTINEL).exists():
        from indodax_lab.risk.engine import RiskEngine

        risk_engine = RiskEngine(kill_switch_path=root / KILL_SWITCH_SENTINEL)

    recorder = VenueHealthRecorder()
    venue_client = InstrumentedVenueClient(venue_client, recorder)
    return create_app(
        production_namespace=config.namespace,
        production_state_root=root.resolve() if root.is_absolute() else root,
        venue_account_source=_VenueAccount(venue_client),
        mode_store=mode_store,
        execution_store=execution_store,
        risk_engine=risk_engine,
        fills_reader=VenueFillsReader(venue_client),
        enable_commands=False,
        venue_health=recorder,
        principal_resolver=tailscale_principal_resolver(config.allowed_logins),
    )
