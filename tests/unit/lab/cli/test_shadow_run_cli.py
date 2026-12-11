"""`cli.shadow run`: bounded live shadow feed, with the network injected away in tests."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from indodax_lab.cli import shadow
from indodax_lab.contracts.common import CanonicalPair, QualityStatus
from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.contracts.market import CandleRecord
from indodax_lab.contracts.workbench import AgentManifest
from indodax_lab.paper.agents import AgentFactory


def _candle(close: datetime) -> CandleRecord:
    return CandleRecord(
        schema_version="v1",
        pair=CanonicalPair(pair="btc_idr"),
        venue_symbol="BTCIDR",
        interval="1h",
        open_time=close - timedelta(hours=1),
        close_time=close,
        open=Decimal("1"),
        high=Decimal("1"),
        low=Decimal("1"),
        close=Decimal("1"),
        base_volume=Decimal("1"),
        quote_volume=Decimal("1"),
        is_closed=True,
        available_at=close,
        source="test",
        ingested_at=close,
        quality_status=list(QualityStatus)[0],
        quality_flags=[],
    )


def _root_with_running_agent(root: Path) -> None:
    factory = AgentFactory(
        root,
        candidate_resolver=lambda ref: SimpleNamespace(
            candidate_digest=ref.sha256, plan_digest="plan"
        ),
    )
    factory.register(
        AgentManifest(
            agent_id="a1",
            version="v1",
            candidate_ref=ArtifactRef(kind="candidate", id="c", version="v1", sha256="a" * 64),
            cohort_id="cohort",
            initial_virtual_cash=Decimal("500000"),
            runtime_policy_refs=(),
            namespace_id="ns-a1",
            canonical_feed_identity="indodax:public:BTC/IDR:1h",
        )
    )
    factory.start("a1")


def _run(argv: list[str], fetch_factory=None):
    out = io.StringIO()
    code = shadow.main(argv, stdout=out, fetch_factory=fetch_factory)
    return code, out.getvalue()


def test_run_requires_at_least_one_bound(tmp_path: Path) -> None:
    code, out = _run(["--root", str(tmp_path), "run", "--pairs", "btc_idr", "--interval", "1h"])
    assert code != 0 or "bound" in out.lower()


def test_run_feeds_agents_and_reports_what_it_did(tmp_path: Path) -> None:
    root = tmp_path / "agents"
    _root_with_running_agent(root)
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = [_candle(now - timedelta(hours=h)) for h in range(0, 3)]

    def fetch_factory(wire_root, interval):
        return lambda pair, start, end: [b for b in bars if start < b.close_time <= end]

    code, out = _run(
        [
            "--root", str(root), "run", "--pairs", "btc_idr", "--interval", "1h",
            "--max-cycles", "1", "--warmup-bars", "3", "--wire-root", str(tmp_path / "wire"),
        ],
        fetch_factory=fetch_factory,
    )
    report = json.loads(out)
    assert code == 0 and report["ok"] is True
    assert report["events_published"] == 3 and report["stopped_by"] == "MAX_CYCLES"
    assert (root / "feed_state.json").exists()


def test_run_states_when_agents_have_no_strategy_behavior(tmp_path: Path) -> None:
    root = tmp_path / "agents"
    _root_with_running_agent(root)
    code, out = _run(
        ["--root", str(root), "run", "--pairs", "btc_idr", "--interval", "1h", "--max-cycles", "1"],
        fetch_factory=lambda wire_root, interval: (lambda pair, start, end: []),
    )
    assert code == 0
    assert "coverage only" in json.loads(out)["notice"]


def test_run_rejects_an_invalid_pair_without_touching_the_network(tmp_path: Path) -> None:
    called = []
    code, out = _run(
        [
            "--root", str(tmp_path), "run", "--pairs", "bad pair",
            "--interval", "1h", "--max-cycles", "1",
        ],
        fetch_factory=lambda *a: called.append(a),
    )
    assert code != 0 and "FEED_PAIR_INVALID" in out
    assert called == []


def test_agents_on_one_pair_share_one_book_fetch_per_bar() -> None:
    calls: list[str] = []
    now = [0.0]

    def fetch(pair: str) -> str:
        calls.append(pair)
        if pair == "bad_idr":
            raise ValueError("DEPTH_HTTP_502")
        return f"book-{pair}-{len(calls)}"

    book = shadow.shared_book(fetch, clock=lambda: now[0])
    assert book("btc_idr") == book("btc_idr") == "book-btc_idr-1"  # 2 agents, 1 request
    assert book("eth_idr") == "book-eth_idr-2"
    now[0] += 3600  # the next bar sees a fresh book
    assert book("btc_idr") == "book-btc_idr-3"
    for _ in range(2):  # a failure is never cached: each agent retries and is refused alone
        try:
            book("bad_idr")
        except ValueError:
            pass
    assert calls.count("bad_idr") == 2


def test_run_context_defaults_to_the_replay_window_of_400_days() -> None:
    # 240 days gave forward regimes that differed from replay on 0.5-1.6% of days (audit M4).
    args = shadow._argument_parser().parse_args(["run", "--pairs", "btc_idr", "--interval", "1h"])
    assert args.context_days == 400
