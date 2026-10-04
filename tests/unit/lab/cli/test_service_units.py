"""Systemd units must point at real entry points (B2, H1, L4).

Static validation only: units are never deployed by tests. Each
`ExecStart=` module must resolve to an existing file under `src/`, and
bounded-run arguments must be present where the CLI requires them.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEPLOY = REPO_ROOT / "deploy"
SRC = REPO_ROOT / "src"


def _exec_start(unit: str) -> str:
    text = (DEPLOY / unit).read_text(encoding="utf-8")
    match = re.search(r"^ExecStart=(.+)$", text, re.MULTILINE)
    assert match is not None, f"{unit} has no ExecStart"
    return match.group(1).strip()


def _module_exists(dotted: str) -> bool:
    return (SRC / (dotted.replace(".", "/") + ".py")).is_file()


def test_collector_unit_points_at_real_module() -> None:
    """B2: lab-collector.service must not reference cli.collector (absent)."""
    start = _exec_start("lab-collector.service")
    assert "indodax_lab.cli.collector" not in start
    module = re.search(r"-m\s+([\w.]+)", start)
    assert module is not None
    assert _module_exists(module.group(1)), start
    assert "--data-root" in start


def test_shadow_unit_points_at_real_run_subcommand() -> None:
    """H1: lab-shadow.service runs `cli.shadow ... run` with a bound."""
    start = _exec_start("lab-shadow.service")
    module = re.search(r"-m\s+([\w.]+)", start)
    assert module is not None
    assert _module_exists(module.group(1)), start
    assert " run " in f" {start} "
    bound = re.search(r"--max-(seconds|cycles|requests)\s+(\d+)", start)
    assert bound is not None, "shadow run must be bounded"
    assert int(bound.group(2)) > 0
    assert "--pairs" in start and "--interval" in start


def test_worker_unit_points_at_real_module_with_job() -> None:
    """L4: lab-worker.service runs orchestration.worker with an explicit job."""
    start = _exec_start("lab-worker.service")
    module = re.search(r"-m\s+([\w.]+)", start)
    assert module is not None
    assert _module_exists(module.group(1)), start
    assert "--queue-db" in start
    assert "--checkpoint-dir" in start
    assert "--worker-id" in start
    assert "--host-profile" in start
    assert "--job-id" in start
