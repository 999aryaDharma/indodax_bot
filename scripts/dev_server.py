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


if __name__ == "__main__":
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
    args = parser.parse_args()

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
        print(f"Read-only preview on http://127.0.0.1:{args.port}; account data unavailable.")
        print("Tip: Pass --api-key and --secret-key (or INDODAX_VIEW_API_KEY / INDODAX_VIEW_SECRET_KEY)")
        print("     to display your live Indodax portfolio balances.")

    import uvicorn

    uvicorn.run(
        create_local_dev_app(api_key=args.api_key, secret_key=args.secret_key),
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
    )
