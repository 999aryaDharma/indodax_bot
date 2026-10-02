from datetime import UTC, datetime
from pathlib import Path

from indodax_lab.web.fee_rates import resolve_fee_rates

REPO = Path(__file__).resolve().parents[3]
COSTS = REPO / "configs" / "costs" / "indodax_idr_v1.yaml"


def test_an_unverified_current_schedule_is_never_used() -> None:
    result = resolve_fee_rates(COSTS, now=datetime(2026, 10, 2, tzinfo=UTC))
    assert result["blocked"].startswith("COST_SCHEDULE_NOT_VERIFIED")


def test_a_missing_file_is_reported_not_raised(tmp_path: Path) -> None:
    assert resolve_fee_rates(tmp_path / "none.yaml")["blocked"].startswith("COST_SCHEDULE_UNAVAILABLE")
