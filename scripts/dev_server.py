"""Read-only local preview; real account wiring lives in Production composition."""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from fastapi import Request

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.api.app import create_app  # noqa: E402
from indodax_lab.api.auth import ActorClass, Principal  # noqa: E402
from indodax_lab.api.capabilities import Capability  # noqa: E402
from indodax_lab.execution.indodax_readonly import (  # noqa: E402
    IndodaxReadOnlyClient,
    VenueAccountSnapshot,
)


class IndodaxVenueAccountAdapter:
    """Read-only account adapter for production.indodax.account authority."""

    authority = "production.indodax.account"

    def __init__(self, client: IndodaxReadOnlyClient) -> None:
        self.client = client

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return self.client.get_account_snapshot()


def dev_principal_resolver(_request: Request) -> Principal:
    """Local reads only; no simulated account or control authority."""
    return Principal(
        subject="local-preview",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset({Capability.PRODUCTION_READ}),
    )


def create_local_dev_app(
    api_key: str | None = None,
    secret_key: str | None = None,
):
    key = api_key or os.environ.get("INDODAX_VIEW_API_KEY") or os.environ.get("INDODAX_API_KEY")
    secret = (
        secret_key
        or os.environ.get("INDODAX_VIEW_SECRET_KEY")
        or os.environ.get("INDODAX_SECRET_KEY")
    )

    venue_account_source = None
    if key and secret:
        read_client = IndodaxReadOnlyClient(api_key=key.strip(), secret_key=secret.strip())
        venue_account_source = IndodaxVenueAccountAdapter(read_client)

    return create_app(
        production_namespace="production",
        production_state_root=(Path(tempfile.gettempdir()) / "indodax_local_preview").resolve(),
        venue_account_source=venue_account_source,
        principal_resolver=dev_principal_resolver,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8001")))
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="Indodax view-only API key (or set INDODAX_VIEW_API_KEY env var)",
    )
    parser.add_argument(
        "--secret-key",
        type=str,
        default=None,
        help="Indodax view-only Secret key (or set INDODAX_VIEW_SECRET_KEY env var)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help=(
            "Serve FAKE Production sources (balances, orders, fills, release, adoption, guarded "
            "commands) to exercise every workflow locally. Not account state; never reads keys."
        ),
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help=(
            "REAL read-only Indodax account (balances, open orders, fills) plus LOCAL sandbox "
            "controls that never reach the exchange or the live trading system."
        ),
    )
    return parser


def _resolve_credentials(args: argparse.Namespace) -> tuple[str | None, str | None]:
    key = (
        args.api_key
        or os.environ.get("INDODAX_VIEW_API_KEY")
        or os.environ.get("INDODAX_API_KEY")
    )
    secret = (
        args.secret_key
        or os.environ.get("INDODAX_VIEW_SECRET_KEY")
        or os.environ.get("INDODAX_SECRET_KEY")
    )
    return (key.strip() if key else None), (secret.strip() if secret else None)


def _telegram_factory(store):
    """Telegram approvals for the sandbox only when the dedicated approval bot is configured."""
    from indodax_lab.control.approval_telegram import telegram_from_env

    return telegram_from_env(store, os.environ, sandbox=True)


def create_selected_app(args: argparse.Namespace):
    if args.live:
        if args.demo:
            raise SystemExit("--live and --demo are mutually exclusive.")
        key, secret = _resolve_credentials(args)
        if not (key and secret):
            raise SystemExit(
                "--live needs Indodax credentials: pass --api-key/--secret-key or set "
                "INDODAX_VIEW_API_KEY/INDODAX_VIEW_SECRET_KEY (a view-only key is recommended)."
            )
        from scripts.local_live_production import create_live_app

        return create_live_app(
            IndodaxReadOnlyClient(api_key=key, secret_key=secret), telegram=_telegram_factory
        )
    if args.demo:
        if args.api_key or args.secret_key:
            raise SystemExit("--demo uses fake sources and cannot be combined with API keys.")
        from scripts.local_demo_production import create_demo_app

        return create_demo_app(telegram=_telegram_factory)
    return create_local_dev_app(api_key=args.api_key, secret_key=args.secret_key)


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.live:
        print(f"LIVE-READ-ONLY + LOCAL SANDBOX on http://127.0.0.1:{args.port}")
        print("Balances, open orders and fills are REAL (read-only: getInfo / history only).")
        print("*** Commands (pause, resume, kill switch, allocation, adoption) are LOCAL ONLY ***")
        print("*** and do NOT reach the exchange or your live trading system.              ***")
    elif args.demo:
        print(f"DEMO preview on http://127.0.0.1:{args.port}")
        print("*** FAKE DATA: balances, orders and fills below are invented, not your account. ***")
        print("Guarded commands run against in-memory demo state only.")
    else:
        active_key = (
            args.api_key
            or os.environ.get("INDODAX_VIEW_API_KEY")
            or os.environ.get("INDODAX_API_KEY")
        )
        active_secret = (
            args.secret_key
            or os.environ.get("INDODAX_VIEW_SECRET_KEY")
            or os.environ.get("INDODAX_SECRET_KEY")
        )
        if active_key and active_secret:
            print(f"Read-only preview on http://127.0.0.1:{args.port}")
            print("Connected to Indodax Private API (VIEW ONLY: getInfo) for live portfolio.")
            print("Authority: production.indodax.account (No order or withdrawal authority).")
        else:
            print(
                "Tip: Pass --api-key and --secret-key\n"
                "     (or INDODAX_VIEW_API_KEY / INDODAX_VIEW_SECRET_KEY)\n"
                "     to display your live Indodax portfolio balances.\n"
                "     Or pass --demo to exercise the console with fake sources."
            )

    import uvicorn

    uvicorn.run(
        create_selected_app(args),
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
    )


if __name__ == "__main__":
    # `python scripts/dev_server.py` puts scripts/ first on sys.path, not the repo root.
    _ROOT_DIR = Path(__file__).resolve().parent.parent
    if str(_ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(_ROOT_DIR))
    main()
