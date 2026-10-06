"""GAP-3.6 PM-06 supply-chain gates: release bundle completeness + CI jobs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / "deploy" / "release-lab.sh"
CI = REPO / ".github" / "workflows" / "ci.yml"


GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")
#: Git-for-Windows bash keeps the Windows PATH (repo python + deps) and maps
#: drives as ``/d/...``; WSL bash maps them as ``/mnt/d/...``.
BASH_EXE = str(GIT_BASH) if GIT_BASH.is_file() else "bash"


def _bash_path(path: Path) -> str:
    text = str(path).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        prefix = "/mnt/" if BASH_EXE == "bash" else "/"
        return f"{prefix}{text[0].lower()}{text[2:]}"
    return text


def _top_level_jobs(text: str) -> list[str]:
    match = re.search(r"(?m)^jobs:\s*$", text)
    assert match is not None, "ci.yml has no top-level jobs: block"
    return re.findall(r"(?m)^  ([a-z0-9-]+):\s*$", text.split("jobs:", 1)[1])


def test_ci_keeps_existing_jobs_triggers_and_adds_supply_chain() -> None:
    text = CI.read_text(encoding="utf-8")
    assert "push:" in text and "pull_request" in text  # triggers untouched
    jobs = _top_level_jobs(text)
    assert "test" in jobs and "frontend" in jobs  # existing jobs untouched
    for job in ("secret-scan", "cve-audit", "sbom"):
        assert job in jobs, f"missing PM-06 job: {job}"


def test_release_lab_dry_run_writes_complete_immutable_bundle(tmp_path: Path) -> None:
    tag = "v9.9.9-pm06-test"
    out = tmp_path / f"release-manifest-{tag}.json"
    manifest_src = tmp_path / "sprint-manifest.json"
    manifest_src.write_text(
        json.dumps(
            {
                "sprints": [
                    {"id": sid, "status": "DONE"}
                    for sid in ("QA-01", "QA-02", "QA-03", "REPORT-02")
                ]
            }
        ),
        encoding="utf-8",
    )
    env = dict(
        os.environ,
        RELEASE_MANIFEST_OUT=str(out),
        RELEASE_LAB_SKIP_SUITE="1",
        MANIFEST_PATH=str(manifest_src),
    )
    proc = subprocess.run(
        [BASH_EXE, _bash_path(SCRIPT), tag],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    manifest = json.loads(out.read_text(encoding="utf-8"))
    for field in (
        "schema_version",
        "release_tag",
        "git_sha",
        "software_rc_status",
        "sprint_manifest_sha256",
        "manifest_sha256",
        "packaged_at_utc",
        "test_suite_skipped",
    ):
        assert field in manifest, f"bundle missing field: {field}"
    # Dry-run (suite skipped) bundles are explicitly UNQUALIFIED, never READY.
    assert manifest["test_suite_skipped"] is True
    assert manifest["software_rc_status"] == "UNQUALIFIED_TEST_SUITE_SKIPPED"
    sidecar = out.with_suffix(".json.sha256")
    assert sidecar.is_file()
    assert hashlib.sha256(out.read_bytes()).hexdigest() == sidecar.read_text().strip().split()[0]
    assert "packaged" in (proc.stdout + proc.stderr).lower()
