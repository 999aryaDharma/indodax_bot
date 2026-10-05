"""G5 view-only venue smoke (Fase 5 prep, J3).

Operator tool, run by the owner with THEIR view-only key from the
environment. Records timestamp/recvWindow behavior, rate-limit/outage
observations, open-order visibility and fee/commission appearance in real
fills. Read-only by construction (IndodaxReadOnlyClient exposes no order or
withdraw methods); refuses trading keys. Keys are never printed or stored.

Local test: fake transport via client_factory (see tests).
Real run (owner only): INDODAX_VIEW_API_KEY/INDODAX_VIEW_SECRET_KEY set,
`python scripts/g5_view_only_smoke.py --pairs btc_idr --out evidence.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from indodax_lab.execution.indodax_readonly import (  # noqa: E402
    IndodaxReadOnlyClient,
    VenueAuthenticationError,
    VenueProtocolError,
    VenueReadError,
)
from indodax_lab.runtimes.production.read_sources import (  # noqa: E402
    TRADING_CREDENTIAL_NAMES,
)

VIEW_KEY_NAME = "INDODAX_VIEW_API_KEY"
VIEW_SECRET_NAME = "INDODAX_VIEW_SECRET_KEY"


def _valid_pairs(raw: str) -> list[str] | None:
    pairs = [p.strip().lower() for p in raw.split(",") if p.strip()]
    if not pairs:
        return None
    for pair in pairs:
        parts = pair.split("_")
        if len(parts) != 2 or not all(part.isalnum() for part in parts):
            return None
    return pairs


def build_client(api_key: str, secret_key: str, **kwargs: Any) -> IndodaxReadOnlyClient:
    """Injectable constructor (tests pass a fake session)."""
    return IndodaxReadOnlyClient(api_key, secret_key, **kwargs)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", default="btc_idr")
    parser.add_argument("--fill-limit", type=int, default=10)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--recv-window-ms", type=int, default=5000)
    parser.add_argument("--timeout-seconds", type=float, default=10.0)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    env: Mapping[str, str] | None = None,
    client_factory: Any = None,
) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 3
    env = os.environ if env is None else env

    api_key = (env.get(VIEW_KEY_NAME) or "").strip()
    secret_key = (env.get(VIEW_SECRET_NAME) or "").strip()
    if not api_key or not secret_key:
        stdout.write(json.dumps({"ok": False, "error": "VIEW_CREDENTIALS_ABSENT"}) + "\n")
        return 2
    if any((env.get(name) or "").strip() for name in TRADING_CREDENTIAL_NAMES):
        stdout.write(
            json.dumps({"ok": False, "error": "TRADING_CREDENTIALS_PRESENT"}) + "\n"
        )
        return 2
    if not 10 <= args.fill_limit <= 1000:
        stdout.write(json.dumps({"ok": False, "error": "FILL_LIMIT_OUT_OF_RANGE"}) + "\n")
        return 2
    pairs = _valid_pairs(args.pairs)
    if pairs is None:
        stdout.write(json.dumps({"ok": False, "error": "PAIRS_REQUIRED"}) + "\n")
        return 2

    factory = client_factory or build_client
    assert pairs, "pairs validated above"
    try:
        client = factory(
            api_key,
            secret_key,
            recv_window_ms=args.recv_window_ms,
            timeout_seconds=args.timeout_seconds,
        )
    except Exception:
        stdout.write(json.dumps({"ok": False, "error": "SMOKE_CLIENT_SETUP_FAILED"}) + "\n")
        return 1
    observations: list[dict[str, Any]] = []
    auth_failure: str | None = None

    def guarded(name: str, fn: Any) -> Any:
        nonlocal auth_failure
        if auth_failure is not None:
            observations.append(
                {"call": name, "elapsed_ms": 0, "error": "SKIPPED_AFTER_AUTH_FAILURE"}
            )
            return None
        started = time.perf_counter()
        try:
            result = fn()
        except VenueAuthenticationError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            observations.append(
                {"call": name, "elapsed_ms": elapsed_ms, "error": type(exc).__name__}
            )
            auth_failure = f"VENUE_AUTH:{name}"
            return None
        except (VenueReadError, VenueProtocolError) as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            observations.append(
                {"call": name, "elapsed_ms": elapsed_ms, "error": type(exc).__name__}
            )
            return None
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        observations.append({"call": name, "elapsed_ms": elapsed_ms, "error": None})
        return result

    snapshot = guarded("get_account_snapshot", client.get_account_snapshot)
    skew_ms: int | None = None
    currency_count = 0
    if snapshot is not None:
        local_now = datetime.now(UTC)
        skew_ms = int((snapshot.server_time - local_now).total_seconds() * 1000)
        currency_count = len(snapshot.balances)

    open_orders_total = 0
    fills_total = 0
    fills_with_commission = 0
    commission_assets: set[str] = set()
    for pair in pairs:
        orders = guarded("get_open_orders", lambda p=pair: client.get_open_orders(p))
        if orders is not None:
            open_orders_total += len(orders)
        fills = guarded(
            "get_trade_fills",
            lambda p=pair: client.get_trade_fills(p, limit=args.fill_limit),
        )
        if fills is not None:
            fills_total += len(fills)
            for fill in fills:
                if fill.commission > 0:
                    fills_with_commission += 1
                commission_assets.add(fill.commission_asset)

    evidence = {
        "tool": "g5_view_only_smoke",
        "generated_at": datetime.now(UTC).isoformat(),
        "ok": auth_failure is None
        and all(o["error"] is None for o in observations),
        "key_present": True,
        "recv_window_ms": args.recv_window_ms,
        "pairs": pairs,
        "clock_skew_ms": skew_ms,
        "currency_count": currency_count,
        "open_orders": open_orders_total,
        "fills_observed": fills_total,
        "fills_with_commission": fills_with_commission,
        "commission_assets": sorted(commission_assets),
        "observations": observations,
    }
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    except OSError:
        stdout.write(
            json.dumps({"ok": False, "error": "SMOKE_EVIDENCE_WRITE_FAILED"}) + "\n"
        )
        return 1

    if auth_failure is not None:
        stdout.write(json.dumps({"ok": False, "error": auth_failure}) + "\n")
        return 2
    failed = [o for o in observations if o["error"] is not None]
    if failed:
        stdout.write(
            json.dumps(
                {
                    "ok": False,
                    "error": "VENUE_READ_FAILED",
                    "failed_calls": [o["call"] for o in failed],
                }
            )
            + "\n"
        )
        return 1
    stdout.write(
        json.dumps(
            {
                "ok": True,
                "open_orders": open_orders_total,
                "fills_observed": fills_total,
                "fills_with_commission": fills_with_commission,
            }
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
