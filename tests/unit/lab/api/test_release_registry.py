from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from indodax_lab.api.services.release_registry import build_release_detail, release_view_reader
from indodax_lab.verification.release_bundle import create_release_bundle

SHA = "c2567f5960a1e4d8b7f30c9e51d2a48f6b0c3e77"
PAYLOADS = {
    "config.payload": b"config-v1",
    "schema.payload": b"schema-v1",
    "feature_schema.payload": b"features-v4",
    "model.payload": b"model-bytes",
    "risk_policy.payload": b"risk-v12",
}


def write_release(root: Path, *, runtime_sha: str | None = SHA, skip: tuple[str, ...] = ()) -> None:
    release = root / "release"
    release.mkdir(parents=True)
    bundle = create_release_bundle(
        bundle_id="prod-0.4.3",
        git_commit_sha=SHA,
        config_payload=PAYLOADS["config.payload"],
        schema_payload=PAYLOADS["schema.payload"],
        author="arya",
        candidate_id="cand_btc_c07_042",
        model_artifact_payload=PAYLOADS["model.payload"],
        feature_schema_payload=PAYLOADS["feature_schema.payload"],
        risk_policy_payload=PAYLOADS["risk_policy.payload"],
        packaged_at=datetime(2026, 9, 19, 3, 10, tzinfo=UTC),
    )
    (release / "bundle.json").write_text(bundle.model_dump_json(), encoding="utf-8")
    meta = {"release_id": "prod-0.4.3", "strategy": "C07", "model": "M02", "host": "asus"}
    if runtime_sha:
        meta["runtime_git_sha"] = runtime_sha
    (release / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    for name, data in PAYLOADS.items():
        if name not in skip:
            (release / name).write_bytes(data)


def statuses(detail: dict) -> dict[str, str]:
    return {check["key"]: check["status"] for check in detail["checks"]}


def test_a_complete_untampered_release_verifies(tmp_path: Path) -> None:
    write_release(tmp_path)
    detail = build_release_detail(tmp_path)
    assert detail["verified"] is True
    assert set(statuses(detail).values()) == {"PASS"}
    assert detail["release_id"] == "prod-0.4.3" and detail["candidate_id"] == "cand_btc_c07_042"


def test_changed_config_bytes_fail_and_verified_is_false(tmp_path: Path) -> None:
    write_release(tmp_path)
    (tmp_path / "release" / "config.payload").write_bytes(b"config-v1-edited")
    detail = build_release_detail(tmp_path)
    assert statuses(detail)["config"] == "FAIL"
    assert detail["verified"] is False


def test_a_missing_payload_is_not_verified_never_a_pass(tmp_path: Path) -> None:
    write_release(tmp_path, skip=("model.payload",))
    detail = build_release_detail(tmp_path)
    assert statuses(detail)["model"] == "NOT_VERIFIED"
    assert detail["verified"] is None


def test_runtime_commit_must_match_the_bundle(tmp_path: Path) -> None:
    write_release(tmp_path, runtime_sha="deadbeef" * 5)
    assert statuses(build_release_detail(tmp_path))["git_sha"] == "FAIL"
    other = tmp_path / "other"
    other.mkdir()
    write_release(other, runtime_sha=None)
    assert statuses(build_release_detail(other))["git_sha"] == "NOT_VERIFIED"


def test_no_bundle_means_unavailable_with_a_reason(tmp_path: Path) -> None:
    detail = build_release_detail(tmp_path)
    assert detail["status"] == "UNAVAILABLE" and detail["reason"] == "NO_RELEASE_BUNDLE"
    (tmp_path / "release").mkdir()
    (tmp_path / "release" / "bundle.json").write_text("{not json", encoding="utf-8")
    assert build_release_detail(tmp_path)["reason"] == "RELEASE_BUNDLE_INVALID"


def test_the_legacy_reader_reports_verified_only_when_everything_passed(tmp_path: Path) -> None:
    write_release(tmp_path)
    view = release_view_reader(tmp_path)()
    assert view.evidence.source == "production.release_registry"
    assert view.release_id == "prod-0.4.3" and view.verified is True
    (tmp_path / "release" / "risk_policy.payload").unlink()
    assert release_view_reader(tmp_path)().verified is None
