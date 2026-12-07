"""Release identity from the Production release directory, re-verified on every read.

Layout (all optional except the bundle), under ``<state_root>/release/``:

    bundle.json        ReleaseBundle (content-integrity digests; NOT a signature)
    meta.json          runtime facts: release_id, strategy, model, host, started_at,
                       risk_policy_id, mode, runtime_git_sha
    lineage.json       list of earlier releases
    config.payload, schema.payload, model.payload, feature_schema.payload, risk_policy.payload
                       the exact bytes whose hashes the bundle certifies

A check passes only when the bytes were available and their hash matched. A missing payload is
NOT VERIFIED, never PASS.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from indodax_lab.verification.release_bundle import ReleaseBundle, compute_sha256

SOURCE = "production.release_registry"
RELEASE_DIR = "release"


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def load_bundle(root: Path) -> tuple[ReleaseBundle | None, str | None]:
    raw = _read(Path(root) / RELEASE_DIR / "bundle.json")
    if raw is None:
        return None, "NO_RELEASE_BUNDLE"
    try:
        return ReleaseBundle.model_validate_json(raw), None
    except ValueError:
        return None, "RELEASE_BUNDLE_INVALID"


def _check(key: str, label: str, passed: bool | None, detail: str) -> dict[str, str]:
    status = "NOT_VERIFIED" if passed is None else ("PASS" if passed else "FAIL")
    return {"key": key, "label": label, "status": status, "detail": detail}


def verify(root: Path, bundle: ReleaseBundle, meta: dict[str, Any]) -> list[dict[str, str]]:
    base = Path(root) / RELEASE_DIR
    checks: list[dict[str, str]] = []

    runtime_sha = meta.get("runtime_git_sha")
    checks.append(
        _check(
            "git_sha",
            "Git SHA",
            None if not runtime_sha else runtime_sha == bundle.git_commit_sha,
            "the runtime did not report its commit"
            if not runtime_sha
            else "runtime commit equals the bundle's commit"
            if runtime_sha == bundle.git_commit_sha
            else f"runtime {runtime_sha[:10]} differs from bundle {bundle.git_commit_sha[:10]}",
        )
    )

    def payload_check(key: str, label: str, filename: str, expected: str | None) -> None:
        if expected is None:
            checks.append(_check(key, label, None, "the bundle carries no hash for this item"))
            return
        data = _read(base / filename)
        if data is None:
            checks.append(_check(key, label, None, f"{filename} is not available to this console"))
            return
        ok = compute_sha256(data) == expected
        checks.append(
            _check(key, label, ok, "hash equals the bundle's hash" if ok else "hash differs")
        )

    payload_check("config", "Config integrity", "config.payload", bundle.config_hash)
    payload_check("schema", "Schema", "schema.payload", bundle.schema_hash)
    payload_check(
        "feature_schema", "Feature schema", "feature_schema.payload", bundle.feature_schema_hash
    )
    payload_check("model", "Model artifact", "model.payload", bundle.model_artifact_hash)
    payload_check("risk_policy", "Risk policy", "risk_policy.payload", bundle.risk_policy_hash)

    combined = (
        f"{bundle.bundle_id}:{bundle.git_commit_sha}:{bundle.config_hash}:{bundle.schema_hash}:"
        f"{bundle.candidate_id or ''}:{bundle.model_artifact_hash or ''}:"
        f"{bundle.feature_schema_hash or ''}:{bundle.risk_policy_hash or ''}:"
        f"{bundle.packaged_at_utc.isoformat()}:{bundle.author}"
    )
    digest_ok = compute_sha256(combined) == bundle.bundle_digest
    checks.append(
        _check(
            "bundle_digest",
            "Bundle digest",
            digest_ok,
            "internal digest recomputed" if digest_ok else "internal digest mismatch",
        )
    )
    return checks


def _meta(root: Path) -> dict[str, Any]:
    raw = _read(Path(root) / RELEASE_DIR / "meta.json")
    if raw is None:
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _lineage(root: Path) -> list[dict[str, Any]]:
    raw = _read(Path(root) / RELEASE_DIR / "lineage.json")
    if raw is None:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def build_release_detail(root: Path, now: datetime | None = None) -> dict[str, Any]:
    """Plain dict mirroring `ReleaseDetailView`."""
    moment = now or datetime.now(UTC)
    bundle, reason = load_bundle(root)
    if bundle is None and reason == "NO_RELEASE_BUNDLE":
        agents = _agents_release_detail(root, moment)
        if agents is not None:
            return agents
    if bundle is None:
        return {"status": "UNAVAILABLE", "reason": reason, "as_of": moment}
    meta = _meta(root)
    checks = verify(root, bundle, meta)
    statuses = {c["status"] for c in checks}
    verified = False if "FAIL" in statuses else (True if statuses == {"PASS"} else None)
    return {
        "status": "AVAILABLE",
        "reason": None,
        "as_of": moment,
        "release_id": meta.get("release_id") or bundle.bundle_id,
        "git_sha": bundle.git_commit_sha,
        "candidate_id": bundle.candidate_id,
        "strategy": meta.get("strategy"),
        "model": meta.get("model"),
        "config_hash": bundle.config_hash,
        "risk_policy": meta.get("risk_policy_id"),
        "feature_schema": bundle.feature_schema_hash,
        "bundle_digest": bundle.bundle_digest,
        "host": meta.get("host"),
        "started_at": meta.get("started_at"),
        "mode": meta.get("mode"),
        "packaged_at": bundle.packaged_at_utc,
        "author": bundle.author,
        "checks": checks,
        "verified": verified,
        "lineage": _lineage(root),
    }


def _agents_release_detail(root: Path, moment: datetime) -> dict[str, Any] | None:
    """The live trader's multi-agent release (`release/agents.json`, CR-20261022).

    The trader re-verifies every artifact's canonical digest when it loads; here a strategy YAML
    is checked against its file hash and a JSON manifest only for presence (its digest is over the
    canonical manifest, not the file bytes), so those stay NOT_VERIFIED, never PASS.
    """
    base = Path(root) / RELEASE_DIR
    raw = _read(base / "agents.json")
    if raw is None:
        return None
    try:
        body = json.loads(raw)
        release_id = str(body["release_id"])
        agents = list(body.get("agents", [])) + list(body.get("cross_pair", []))
    except (ValueError, KeyError, TypeError):
        return {"status": "UNAVAILABLE", "reason": "RELEASE_AGENTS_INVALID", "as_of": moment}
    checks: list[dict[str, str]] = []
    for agent in agents:
        label = f"{agent.get('agent_id')} ({agent.get('pair') or ','.join(agent.get('pairs', []))})"
        for digest in agent.get("strategy_specs", []):
            data = _read(base / "artifacts" / f"{digest}.yaml")
            passed = None if data is None else compute_sha256(data) == digest
            checks.append(_check(f"{agent.get('agent_id')}:{digest[:12]}", f"{label} strategy spec",
                                 passed, "file sha256" if data is not None else "missing"))
        for key in ("candidate", "plan", "pipeline"):
            digest = agent.get(key)
            present = digest is not None and (base / "artifacts" / f"{digest}.json").is_file()
            checks.append(_check(
                f"{agent.get('agent_id')}:{key}", f"{label} {key}",
                False if not present else None,
                "missing" if not present else "present; canonical digest verified by the trader",
            ))
    statuses = {c["status"] for c in checks}
    return {
        "status": "AVAILABLE",
        "reason": None,
        "as_of": moment,
        "release_id": release_id,
        "strategy": ", ".join(str(a.get("agent_id")) for a in agents),
        "bundle_digest": compute_sha256(raw),
        "checks": checks,
        "verified": False if "FAIL" in statuses else None,
    }


def release_view_reader(root: Path) -> Callable[[], Any]:
    """`release_reader` for the read service (owner source name, fresh at read time)."""
    from indodax_lab.api.contracts.production import ReleaseView, ResourceEvidence

    def read() -> ReleaseView:
        now = datetime.now(UTC)
        detail = build_release_detail(root, now)
        if detail["status"] != "AVAILABLE":
            return ReleaseView(
                evidence=ResourceEvidence(
                    status="UNAVAILABLE", source=SOURCE, reason=detail["reason"]
                )
            )
        return ReleaseView(
            evidence=ResourceEvidence(
                status="AVAILABLE",
                source=SOURCE,
                source_revision=detail["bundle_digest"][:16],
                as_of=now,
                source_updated_at=now,
                freshness="FRESH",
            ),
            status="AVAILABLE",
            release_id=detail["release_id"],
            verified=detail["verified"],
        )

    return read
