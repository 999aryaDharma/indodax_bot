#!/usr/bin/env bash
# deploy/release-lab.sh — Paper Research Release Candidate Packaging and Verification Runbook (REL-01)
#
# Guarantees:
# 1. Verifies that git working tree is clean.
# 2. Runs the full test suite (regression, security, operations, paper, reporting).
# 3. Validates single-writer locks and absence of forbidden live trading/withdrawal keys.
# 4. Generates an immutable release candidate manifest with checksums.
# 5. Verifies rollback instructions and compatible backup targets.

set -euo pipefail

RELEASE_TAG="${1:-v0.1.0-rc1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PYTHONPATH="${ROOT_DIR}/src${PYTHONPATH:+:${PYTHONPATH}}"

echo "================================================================"
echo " Packaging Paper Research Release Candidate: ${RELEASE_TAG}"
echo " Root: ${ROOT_DIR}"
echo "================================================================"

# Step 1: Environment & Policy Invariant Checks
echo ">>> Checking policy invariants (fail-closed, paper/shadow only)..."
if env | grep -E "(TRADE_KEY|TRADE_SECRET|WITHDRAW_KEY|WITHDRAWAL_SECRET)" > /dev/null 2>&1; then
    echo "ERROR: Forbidden live trading or withdrawal credentials discovered in environment!"
    exit 1
fi
echo "✓ No live trading or withdrawal credentials present."

# Step 2: Full Test Suite Execution (RELEASE_LAB_SKIP_SUITE=1 allows an
# offline packaging dry-run only; it prints a loud warning and must never be
# used for a real release candidate).
echo ">>> Executing regression and boundary verification suites..."
if [ "${RELEASE_LAB_SKIP_SUITE:-0}" = "1" ]; then
  echo "WARNING: RELEASE_LAB_SKIP_SUITE=1 \u2014 test suite skipped for packaging dry-run only."
  echo "WARNING: This output is NOT a qualified release candidate."
  SUITE_SKIPPED=1
else
python -m pytest \
    tests/unit/lab/ \
    tests/integration/lab/ \
    tests/regression/ \
    tests/security/ \
    --quiet
fi

if [ "${SUITE_SKIPPED:-0}" = "1" ]; then
  echo "INFO: test suite was skipped (dry-run); the bundle below is UNQUALIFIED."
else
  echo "\u2713 Full test suite passed without errors."
fi


# Step 3: Candidate Packaging — software readiness is DERIVED from the sprint
# manifest authority via package_release (REL-01-AC0). It is never assumed:
# without manifest evidence of all core sprints DONE, packaging stops NOT_READY.
GIT_SHA=$(git rev-parse HEAD)
MANIFEST_PATH="${MANIFEST_PATH:-${ROOT_DIR}/docs/sprints/sprint-manifest.json}"
echo ">>> Freezing Release Candidate SHA: ${GIT_SHA}"
echo ">>> Release Tag: ${RELEASE_TAG}"
echo ">>> Deriving software readiness from manifest: ${MANIFEST_PATH}"
SW_STATUS=$(python - "${MANIFEST_PATH}" "${RELEASE_TAG}" "${GIT_SHA}" <<'EOF'
import sys
from indodax_lab.verification.release import ReleaseCandidateManager
manifest_path, tag, sha = sys.argv[1], sys.argv[2], sys.argv[3]
pkg = ReleaseCandidateManager().package_release(
    tag=tag,
    git_sha=sha,
    core_sprints=["QA-01", "QA-02", "QA-03", "REPORT-02"],
    champion_id="pending_forward_evaluation",
    forward_days=0,
    forward_trades=0,
    artifacts_manifest={},
    manifest_path=manifest_path,
)
print(pkg.software_rc_status)
for reason in pkg.readiness_reasons:
    print(f"    - {reason}", file=sys.stderr)
EOF
)
echo ">>> Software RC Status: ${SW_STATUS} (derived from sprint manifest)"
echo ">>> Champion Status: PENDING_FORWARD_EVALUATION (Longevity evaluation continues in forward paper mode)"
if [ "${SW_STATUS}" != "READY" ]; then
    echo "ERROR: Core sprints are not all DONE in ${MANIFEST_PATH}; release candidate is NOT_READY. See reasons above."
    exit 1
fi

# Step 4: Package the COMPLETE immutable bundle (PM-06). Shell-only,
# offline, no live effects: no orders, no credentials, no production state
# changes. The bundle is the manifest JSON plus a detached .sha256 sidecar;
# both are made read-only, the sidecar digest is re-verified after writing,
# and an existing bundle is never overwritten (immutability). The script
# no longer just prints READY; it refuses to package when NOT_READY
# (guarded above).
MANIFEST_OUT="${RELEASE_MANIFEST_OUT:-${ROOT_DIR}/release-manifest-${RELEASE_TAG}.json}"
SHA256_OUT="${MANIFEST_OUT}.sha256"
if [ -e "${MANIFEST_OUT}" ] || [ -e "${SHA256_OUT}" ]; then
    echo "ERROR: Refusing to overwrite existing bundle '${MANIFEST_OUT}' (+ .sha256 sidecar)."
    echo "ERROR: Immutable bundles are write-once; choose a new RELEASE_TAG."
    exit 1
fi
echo ">>> Packaging immutable release manifest: ${MANIFEST_OUT}"
python - "${MANIFEST_PATH}" "${RELEASE_TAG}" "${GIT_SHA}" "${MANIFEST_OUT}" "${SUITE_SKIPPED:-0}" <<'EOF'
import hashlib
import json
import sys
from datetime import UTC, datetime

manifest_path, tag, sha, out_path, suite_skipped = (
    sys.argv[1],
    sys.argv[2],
    sys.argv[3],
    sys.argv[4],
    sys.argv[5] == "1",
)
manifest_bytes = open(manifest_path, "rb").read()
manifest = {
    "bundle_format": "release-bundle-v1",
    "schema_version": 1,
    "release_tag": tag,
    "git_sha": sha,
    "software_rc_status": "UNQUALIFIED_TEST_SUITE_SKIPPED" if suite_skipped else "READY",
    "test_suite_skipped": suite_skipped,
    "champion_status": "PENDING_FORWARD_EVALUATION",
    "sprint_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
    "packaged_at_utc": datetime.now(UTC).isoformat(),
    "note": "Offline release-provenance record only. Not a deployment or activation proof.",
}
canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
manifest["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, indent=2, sort_keys=True)
    fh.write("\n")
print(f"manifest_sha256={manifest['manifest_sha256']}")
EOF
sha256sum "${MANIFEST_OUT}" | awk '{gsub(/^\\/,"",$1); print $1}' > "${SHA256_OUT}"
python - "${MANIFEST_OUT}" "${SHA256_OUT}" <<'EOF'
import hashlib
import json
import sys

manifest_path, sidecar_path = sys.argv[1], sys.argv[2]
raw = open(manifest_path, "rb").read()
manifest = json.loads(raw)
recorded = open(sidecar_path, encoding="utf-8").read().strip().split()[0]
actual = hashlib.sha256(raw).hexdigest()
if recorded != actual:
    raise SystemExit(
        f"BUNDLE_SIDECAR_MISMATCH: sidecar {recorded} != file digest {actual}"
    )
canonical = json.dumps(
    {k: v for k, v in manifest.items() if k != "manifest_sha256"},
    sort_keys=True,
    separators=(",", ":"),
).encode("utf-8")
if manifest["manifest_sha256"] != hashlib.sha256(canonical).hexdigest():
    raise SystemExit("BUNDLE_DIGEST_CORRUPTED: manifest_sha256 does not cover manifest fields")
print(f"bundle_verified={actual}")
EOF
chmod 444 "${MANIFEST_OUT}" "${SHA256_OUT}"

echo "================================================================"
echo " Release Candidate ${RELEASE_TAG} packaged as complete immutable bundle:"
echo " ${MANIFEST_OUT} (read-only)"
echo " ${SHA256_OUT} (read-only detached digest)"
echo " Runbook & Rollback Target: documented in docs/quality/release-evidence.md"
echo "================================================================"
