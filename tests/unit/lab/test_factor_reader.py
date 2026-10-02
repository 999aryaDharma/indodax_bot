from pathlib import Path

from indodax_lab.web.factor_reader import read_feature_sets

REPO = Path(__file__).resolve().parents[3]


def test_registered_feature_sets_are_listed_with_their_point_in_time_rules() -> None:
    view = read_feature_sets(REPO / "configs" / "features")
    assert view["status"] == "AVAILABLE"
    ids = {entry["feature_set_id"] for entry in view["feature_sets"]}
    assert {"tabular_bar", "tabular_bar_5m"} <= ids
    sample = view["feature_sets"][0]["features"][0]
    assert {"name", "family", "formula", "availability", "lag_bars", "lookback_bars"} <= sample.keys()
    assert sample["availability"] in {"closed_bar", "asof_closed_bar", "point_in_time", "known_at_time"}
    assert view["feature_sets"][0]["source_id"].startswith("sha256:")


def test_families_without_a_registry_are_unavailable_not_invented() -> None:
    view = read_feature_sets(REPO / "configs" / "features")
    assert {item["family"] for item in view["unregistered_families"]} == {"fundamental", "on_chain"}


def test_a_missing_directory_is_unavailable(tmp_path: Path) -> None:
    assert read_feature_sets(tmp_path / "nope")["status"] == "UNAVAILABLE"


def test_a_broken_registry_is_rejected_with_a_reason_and_does_not_hide_the_rest(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text("feature_set_id: x\n", encoding="utf-8")
    view = read_feature_sets(tmp_path)
    assert view["feature_sets"] == []
    assert view["rejected"][0]["file"] == "bad.yaml"
