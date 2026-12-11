from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from indodax_lab.market.depth import parse_depth, public_depth_fetcher

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)


def test_depth_payload_becomes_best_first_book() -> None:
    book = parse_depth(
        "btc_idr",
        {"buy": [["1000", "0.5"], [1010, "0.1"]], "sell": [["1030", 0.2], ["1020", "0.3"]]},
        received_at=NOW,
    )
    assert [level.price for level in book.bids] == [Decimal("1010"), Decimal("1000")]
    assert [level.price for level in book.asks] == [Decimal("1020"), Decimal("1030")]
    assert book.asks[0].qty == Decimal("0.3")
    assert book.venue_ts is None and book.received_at == NOW


@pytest.mark.parametrize(
    "payload",
    [{}, {"buy": [], "sell": [["1", "1"]]}, {"buy": [["x", "1"]], "sell": [["1", "1"]]},
     {"buy": [["0", "1"]], "sell": [["1", "1"]]}, {"buy": [["1"]], "sell": [["1", "1"]]}],
)
def test_malformed_or_empty_depth_is_refused_not_zero(payload: dict) -> None:
    with pytest.raises(ValueError, match="DEPTH_"):
        parse_depth("btc_idr", payload, received_at=NOW)


def test_fetcher_calls_the_public_depth_endpoint() -> None:
    calls: list[str] = []

    class Response:
        status_code = 200

        @staticmethod
        def json() -> dict:
            return {"buy": [["99", "1"]], "sell": [["101", "1"]]}

    class Session:
        def get(self, url: str, timeout: float) -> Response:
            calls.append(url)
            return Response()

    fetch = public_depth_fetcher(session=Session(), clock=lambda: NOW)
    book = fetch("eth_idr")
    assert calls == ["https://indodax.com/api/depth/ethidr"]
    assert book.pair == "eth_idr" and book.bids[0].price == Decimal("99")


def test_a_crossed_book_is_refused() -> None:
    with pytest.raises(ValueError, match="DEPTH_CROSSED"):
        parse_depth("btc_idr", {"buy": [["101", "1"]], "sell": [["100", "1"]]}, received_at=NOW)
