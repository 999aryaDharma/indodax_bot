from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.cli.ingest_factors import main as ingest_main
from indodax_lab.features.external_factors import FactorStore, load_factor_registries
from indodax_lab.web.factor_reader import read_feature_sets

REPO = Path(__file__).resolve().parents[4]
REGISTRY = REPO / "configs" / "factors"
DAY = datetime(2026, 10, 1, tzinfo=UTC)


def _store(tmp_path: Path) -> FactorStore:
    return FactorStore(tmp_path / "factors", load_factor_registries(REGISTRY))


def test_a_value_is_visible_only_after_its_publication_lag(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ingest_csv(
        "factor_id,asset,observed_at,value\n"
        f"btc_hashrate,btc,{DAY.isoformat()},650.5\n"
    )
    assert store.as_of("btc_hashrate", "btc", DAY + timedelta(hours=23)) is None
    assert store.as_of("btc_hashrate", "btc", DAY + timedelta(days=1)) == Decimal("650.5")
    assert store.as_of("btc_hashrate", "btc", DAY + timedelta(days=5)) is None  # stale, not zero
    assert store.as_of("btc_hashrate", "eth", DAY + timedelta(days=1)) is None


def test_a_correction_only_wins_from_its_own_availability(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ingest_csv(f"factor_id,asset,observed_at,value\nbtc_hashrate,btc,{DAY.isoformat()},600\n")
    late = DAY + timedelta(days=2)
    store.ingest_csv(
        "factor_id,asset,observed_at,value,available_at\n"
        f"btc_hashrate,btc,{DAY.isoformat()},610,{late.isoformat()}\n"
    )
    assert store.as_of("btc_hashrate", "btc", DAY + timedelta(days=1, hours=1)) == Decimal("600")
    assert store.as_of("btc_hashrate", "btc", late) == Decimal("610")
    assert len(list((tmp_path / "factors" / "btc_hashrate").glob("*.json"))) == 2


@pytest.mark.parametrize("body, error", [
    ("factor_id,asset,observed_at,value\nnope,btc,2026-10-01T00:00:00+00:00,1\n", "FACTOR_UNKNOWN"),
    ("factor_id,asset,observed_at,value\nbtc_hashrate,sol,2026-10-01T00:00:00+00:00,1\n",
     "FACTOR_ASSET_NOT_REGISTERED"),
    ("factor_id,asset,observed_at,value\nbtc_hashrate,btc,2026-10-01T00:00:00,1\n", "NOT_UTC"),
    ("factor_id,asset,observed_at,value,available_at\n"
     "btc_hashrate,btc,2026-10-01T00:00:00+00:00,1,2026-10-01T01:00:00+00:00\n",
     "FACTOR_AVAILABLE_BEFORE_PUBLICATION_LAG"),
    ("factor_id,asset,observed_at,value\nbtc_hashrate,btc,2026-10-01T00:00:00+00:00,x\n",
     "FACTOR_VALUE_INVALID"),
    ("factor_id,asset,value\nbtc_hashrate,btc,1\n", "FACTOR_CSV_COLUMNS_REQUIRED"),
])
def test_invalid_rows_refuse_the_whole_file(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        _store(tmp_path).ingest_csv(body)
    assert not (tmp_path / "factors").exists()


def test_a_tampered_partition_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    [path] = store.ingest_csv(
        f"factor_id,asset,observed_at,value\nbtc_hashrate,btc,{DAY.isoformat()},1\n"
    )
    Path(path).write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="FACTOR_PARTITION_CORRUPT"):
        store.as_of("btc_hashrate", "btc", DAY + timedelta(days=1))


def test_cli_and_factors_page_show_registry_and_coverage(tmp_path: Path) -> None:
    csv = tmp_path / "in.csv"
    csv.write_text(f"factor_id,asset,observed_at,value\nactive_addresses,eth,{DAY.isoformat()},5\n",
                   encoding="utf-8")
    lines: list[str] = []

    class Out:
        def write(self, text: str) -> None:
            lines.append(text)

    assert ingest_main(["--registry", str(REGISTRY), "--store", str(tmp_path / "factors"),
                        "--csv", str(csv)], stdout=Out()) == 0, lines
    view = read_feature_sets(REPO / "configs" / "features", REGISTRY, tmp_path / "factors")
    assert view["unregistered_families"] == []
    external = next(s for s in view["feature_sets"] if s["feature_set_id"] == "external_factors")
    rows = {f["name"]: f for f in external["features"]}
    assert rows["active_addresses"]["coverage"]["rows"] == 1
    assert rows["btc_hashrate"]["coverage"]["status"] == "UNAVAILABLE"
    assert "UNVERIFIED" in rows["btc_hashrate"]["formula"]
