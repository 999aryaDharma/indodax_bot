"""Explicit environment composition for the read-only Production API."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from indodax_lab.api.app import create_app
from indodax_lab.api.auth import tailscale_principal_resolver
from indodax_lab.api.contracts.production import (
    AuditView,
    FillsView,
    ReconciliationView,
    ReleaseView,
)
from indodax_lab.api.services.venue_fills import VenueFillsReader
from indodax_lab.api.services.venue_health import InstrumentedVenueClient, VenueHealthRecorder
from indodax_lab.execution.indodax_readonly import IndodaxReadOnlyClient, VenueAccountSnapshot
from indodax_lab.runtimes.production.read_sources import (
    TRADING_CREDENTIAL_NAMES,
    discover_read_only_sources,
)


class ProductionIndodaxAccountProvider:
    """Production marker around the existing Indodax view-only client."""

    authority = "production.indodax.account"

    def __init__(self, client: Any) -> None:
        self._client = client

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return self._client.get_account_snapshot()

    def get_open_orders(self, pair: str) -> Any:
        return self._client.get_open_orders(pair)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(client=<redacted>)"


def create_production_app_from_env(
    environ: Mapping[str, str] | None = None,
    *,
    client_factory: Callable[..., Any] = IndodaxReadOnlyClient,
    mode_store: Any = None,
    execution_store: Any = None,
    risk_engine: Any = None,
    reconciliation_reader: Callable[[], ReconciliationView] | None = None,
    release_reader: Callable[[], ReleaseView] | None = None,
    fills_reader: Callable[[], FillsView] | None = None,
    audit_reader: Callable[[], AuditView] | None = None,
) -> FastAPI:
    """Compose Production reads; no credentials are read until this is explicitly called.

    Explicit owners win. Otherwise the execution store, mode journal and kill-switch sentinel
    are observed read-only from the state root when they already exist (never created or written).
    Trading credentials in the environment are refused outright.
    """
    env = os.environ if environ is None else environ
    if any((env.get(name) or "").strip() for name in TRADING_CREDENTIAL_NAMES):
        raise ValueError("TRADING_CREDENTIALS_PRESENT")
    api_key = env.get("INDODAX_VIEW_API_KEY", "")
    secret_key = env.get("INDODAX_VIEW_SECRET_KEY", "")
    namespace = env.get("PRODUCTION_NAMESPACE", "")
    state_root = env.get("PRODUCTION_STATE_ROOT", "")
    allowlist_text = env.get("PRODUCTION_OPERATOR_ALLOWLIST", "")

    configured_root = Path(state_root) if state_root.strip() else None
    if (
        not api_key.strip()
        or not secret_key.strip()
        or not namespace.strip()
        or configured_root is None
        or not configured_root.is_absolute()
    ):
        raise ValueError("PRODUCTION_RUNTIME_CONFIGURATION_REQUIRED")
    if namespace.strip().casefold() != "production":
        raise ValueError("PRODUCTION_NAMESPACE_REQUIRED")

    allowlist = tuple(value.strip() for value in allowlist_text.split(",") if value.strip())
    if not allowlist or any(any(char.isspace() for char in value) for value in allowlist):
        raise ValueError("PRODUCTION_OPERATOR_ALLOWLIST_REQUIRED")

    for owner in (mode_store, execution_store, risk_engine):
        if (
            owner is not None
            and getattr(owner, "namespace", namespace.strip()) != namespace.strip()
        ):
            raise ValueError("OPERATIONAL_OWNER_NAMESPACE_MISMATCH")

    observed = discover_read_only_sources(configured_root, namespace.strip())
    mode_store = mode_store if mode_store is not None else observed.get("mode_store")
    execution_store = (
        execution_store if execution_store is not None else observed.get("execution_store")
    )
    risk_engine = risk_engine if risk_engine is not None else observed.get("risk_engine")

    health = VenueHealthRecorder()
    client = InstrumentedVenueClient(client_factory(api_key=api_key, secret_key=secret_key), health)
    if fills_reader is None and callable(getattr(client._inner, "get_trade_fills", None)):
        fills_reader = VenueFillsReader(client)
    account_provider = ProductionIndodaxAccountProvider(client)
    return create_app(
        production_namespace=namespace,
        production_state_root=configured_root,
        venue_account_source=account_provider,
        mode_store=mode_store,
        execution_store=execution_store,
        risk_engine=risk_engine,
        reconciliation_reader=reconciliation_reader,
        release_reader=release_reader,
        fills_reader=fills_reader,
        audit_reader=audit_reader,
        venue_health=health,
        principal_resolver=tailscale_principal_resolver(allowlist),
    )


def main() -> None:
    """Run the Production API on loopback behind Tailscale Serve."""
    port_text = os.environ.get("PRODUCTION_API_PORT", "8000")
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ValueError("PRODUCTION_API_PORT_INVALID") from exc
    if not 1 <= port <= 65535:
        raise ValueError("PRODUCTION_API_PORT_INVALID")

    import uvicorn

    uvicorn.run(
        create_production_app_from_env(),
        host="127.0.0.1",
        port=port,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
