"""G5 view-only smoke (Fase 5 prep, J3): read-only venue proof, tested locally.

The script runs only with owner-supplied view-only keys from the environment;
tests inject a fake transport, so no test ever touches the network.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from scripts import g5_view_only_smoke as smoke


def _env(**overrides: str) -> dict[str, str]:
    base = {
        "INDODAX_VIEW_API_KEY": "view-key",
        "INDODAX_VIEW_SECRET_KEY": "secret",
    }
    base.update(overrides)
    return base


class FakeResponse:
    def __init__(self, payload: object, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> object:
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def request(
        self, method: str, url: str, *, headers: object, data: object, timeout: object
    ) -> FakeResponse:
        self.calls.append({"method": method, "url": url, "timeout": timeout})
        return self.responses.pop(0)


def _happy_session() -> FakeSession:
    return FakeSession(
        [
            FakeResponse(
                {
                    "success": 1,
                    "return": {
                        "server_time": 1_726_000_000,
                        "balance": {"idr": "90000"},
                        "balance_hold": {"idr": "10000"},
                    },
                }
            ),
            FakeResponse(
                {
                    "success": 1,
                    "return": {
                        "orders": [
                            {
                                "order_id": "173",
                                "submit_time": "1693280465",
                                "price": "421003000.00000000",
                                "type": "buy",
                                "order_idr": "1266293.00000000",
                                "remain_idr": "1266293.00000000",
                            }
                        ]
                    },
                }
            ),
            FakeResponse(
                {
                    "data": [
                        {
                            "tradeId": "72057594037936570",
                            "orderId": "btcidr-limit-42",
                            "symbol": "btcidr",
                            "price": "1000000000",
                            "qty": "0.0001",
                            "quoteQty": "100000",
                            "commission": "321",
                            "commissionAsset": "idr",
                            "isBuyer": True,
                            "isMaker": False,
                            "time": 1_726_000_000_000,
                        }
                    ]
                }
            ),
        ]
    )


def _argv(tmp_path: Path) -> list[str]:
    return ["--pairs", "btc_idr", "--fill-limit", "10", "--out", str(tmp_path / "g5.json")]


def test_missing_view_credentials_refused(tmp_path: Path) -> None:
    out = io.StringIO()
    code = smoke.main(_argv(tmp_path), stdout=out, env={})
    assert code == 2
    assert "VIEW_CREDENTIALS_ABSENT" in out.getvalue()


def test_trading_credentials_refused_without_echo(tmp_path: Path) -> None:
    sentinel = "LIVE_TRADING_SENTINEL_aa11bb22"
    out = io.StringIO()
    code = smoke.main(
        _argv(tmp_path),
        stdout=out,
        env=_env(INDODAX_API_KEY=sentinel),
    )
    assert code == 2
    assert "TRADING_CREDENTIALS_PRESENT" in out.getvalue()
    assert sentinel not in out.getvalue()
    evidence = tmp_path / "g5.json"
    if evidence.exists():
        assert sentinel not in evidence.read_text(encoding="utf-8")


def test_happy_path_writes_evidence_without_secrets(tmp_path: Path) -> None:
    session = _happy_session()
    out = io.StringIO()
    code = smoke.main(
        _argv(tmp_path),
        stdout=out,
        env=_env(),
        client_factory=lambda api, secret, **kw: smoke.build_client(
            api, secret, session=session, **kw
        ),
    )
    assert code == 0, out.getvalue()
    summary = json.loads(out.getvalue())
    assert summary["open_orders"] == 1
    assert summary["fills_observed"] == 1
    assert summary["fills_with_commission"] == 1
    assert "balance" not in out.getvalue().lower()

    evidence = json.loads((tmp_path / "g5.json").read_text(encoding="utf-8"))
    assert evidence["ok"] is True
    assert evidence["key_present"] is True
    assert "secret" not in json.dumps(evidence).lower()
    assert "view-key" not in json.dumps(evidence)
    assert evidence["commission_assets"] == ["idr"]
    assert isinstance(evidence["clock_skew_ms"], int)
    assert evidence["recv_window_ms"] == 5000


def test_auth_failure_is_distinct_exit(tmp_path: Path) -> None:
    session = FakeSession(
        [FakeResponse({"error": "invalid credentials"}, 401)]
    )
    out = io.StringIO()
    code = smoke.main(
        _argv(tmp_path),
        stdout=out,
        env=_env(),
        client_factory=lambda api, secret, **kw: smoke.build_client(
            api, secret, session=session, max_attempts=1, **kw
        ),
    )
    assert code == 2
    assert "VENUE_AUTH" in out.getvalue()


def test_readonly_client_has_no_write_methods() -> None:
    from indodax_lab.execution.indodax_readonly import IndodaxReadOnlyClient

    forbidden = {
        "place_order",
        "create_order",
        "cancel_order",
        "withdraw",
        "submit",
        "create",
        "delete",
    }
    assert all(not hasattr(IndodaxReadOnlyClient, name) for name in forbidden)


def test_empty_pairs_refused_without_venue_calls(tmp_path: Path) -> None:
    """Blocking #1: no coverage must never report ok:true."""
    session = _happy_session()
    argv = ["--pairs", "  ", "--fill-limit", "10", "--out", str(tmp_path / "g5.json")]
    out = io.StringIO()
    code = smoke.main(
        argv,
        stdout=out,
        env=_env(),
        client_factory=lambda api, secret, **kw: smoke.build_client(
            api, secret, session=session, **kw
        ),
    )
    assert code == 2
    assert "PAIRS_REQUIRED" in out.getvalue()
    assert session.calls == []


def test_malformed_pair_refused_without_venue_calls(tmp_path: Path) -> None:
    session = _happy_session()
    argv = ["--pairs", "not-a-pair", "--fill-limit", "10",
            "--out", str(tmp_path / "g5.json")]
    out = io.StringIO()
    code = smoke.main(
        argv,
        stdout=out,
        env=_env(),
        client_factory=lambda api, secret, **kw: smoke.build_client(
            api, secret, session=session, **kw
        ),
    )
    assert code == 2
    assert "PAIRS_REQUIRED" in out.getvalue()
    assert session.calls == []


def test_evidence_write_failure_has_envelope(tmp_path: Path) -> None:
    """Blocking #2: OSError on --out is JSON, never a traceback."""
    session = _happy_session()
    argv = ["--pairs", "btc_idr", "--fill-limit", "10", "--out", str(tmp_path)]
    out = io.StringIO()
    code = smoke.main(
        argv,
        stdout=out,
        env=_env(),
        client_factory=lambda api, secret, **kw: smoke.build_client(
            api, secret, session=session, **kw
        ),
    )
    assert code == 1
    assert json.loads(out.getvalue())["error"] == "SMOKE_EVIDENCE_WRITE_FAILED"
