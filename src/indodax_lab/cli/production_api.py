"""Run the read-only Production API (`python -m indodax_lab.cli.production_api`).

Configuration is environment-only so secrets never appear in process arguments:
INDODAX_PRODUCTION_STATE_ROOT, INDODAX_ALLOWED_LOGINS (Tailscale logins), INDODAX_VIEW_API_KEY and
INDODAX_VIEW_SECRET_KEY (a view-only key; a trading key is never read). It binds loopback only and
is meant to sit behind Tailscale Serve.
"""

from __future__ import annotations

import argparse
import ipaddress
import os
from collections.abc import Mapping, Sequence

from fastapi import FastAPI

from indodax_lab.api.production_runtime import ProductionRuntimeConfig, build_production_app
from indodax_lab.execution.indodax_readonly import IndodaxReadOnlyClient

TRADING_CREDENTIAL_NAMES = ("INDODAX_API_KEY", "INDODAX_SECRET_KEY")


def _loopback(value: str) -> str:
    try:
        if ipaddress.ip_address(value).is_loopback:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("host must be a loopback address; expose via Tailscale Serve")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=_loopback, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8120)
    return parser.parse_args(argv)


def build_from_env(environ: Mapping[str, str] | None = None) -> FastAPI:
    env = os.environ if environ is None else environ
    key = (env.get("INDODAX_VIEW_API_KEY") or "").strip()
    secret = (env.get("INDODAX_VIEW_SECRET_KEY") or "").strip()
    if not (key and secret):
        raise SystemExit(
            "INDODAX_VIEW_API_KEY and INDODAX_VIEW_SECRET_KEY are required "
            "(a view-only key; trading keys are not accepted here)."
        )
    if any((env.get(name) or "").strip() for name in TRADING_CREDENTIAL_NAMES):
        raise SystemExit(
            "Refusing to start: trading credentials are present in the environment "
            f"({', '.join(TRADING_CREDENTIAL_NAMES)}). Remove them; only a view key is used."
        )
    try:
        config = ProductionRuntimeConfig.from_env(env)
        return build_production_app(
            config, IndodaxReadOnlyClient(api_key=key, secret_key=secret)
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    app = build_from_env()
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
