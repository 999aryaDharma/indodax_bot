from datetime import UTC, datetime
from pathlib import Path

from indodax_lab.web.fee_rates import resolve_fee_rates

REPO = Path(__file__).resolve().parents[3]
COSTS = REPO / "configs" / "costs" / "indodax_idr_v1.yaml"


def test_the_verified_current_schedule_yields_taker_rates() -> None:
    result = resolve_fee_rates(COSTS, now=datetime(2026, 10, 2, tzinfo=UTC))
    assert "blocked" not in result
    assert result["buy_rate"] == "0.002111"
    assert result["sell_rate"] == "0.004211"  # 0.2% service + 0.21% tax + CFX


def test_a_period_whose_schedule_is_unverified_is_never_used() -> None:
    result = resolve_fee_rates(COSTS, now=datetime(2025, 1, 15, tzinfo=UTC))
    assert result["blocked"].startswith("COST_SCHEDULE_NOT_VERIFIED")


def test_a_missing_file_is_reported_not_raised(tmp_path: Path) -> None:
    assert resolve_fee_rates(tmp_path / "none.yaml")["blocked"].startswith("COST_SCHEDULE_UNAVAILABLE")
