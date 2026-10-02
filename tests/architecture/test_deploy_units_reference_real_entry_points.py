"""Every systemd unit must start a module that exists and can be run with `python -m`.

Two units are known to be stale (their entry points were never written to match). They are
listed explicitly so the gap stays visible and a new broken unit fails the build.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
KNOWN_STALE = {
    "lab-collector.service": "indodax_lab.cli.collector does not exist; the real collector is "
    "cli.collect_market_stream and needs --pair/--public-token/--data-root per instance",
    "lab-worker.service": "orchestration.worker has no __main__; ResearchWorker is driven by jobs",
    "ibs.service": "legacy flat bot (src/main.py), decommissioned after runtime parity",
}


def _exec_module(unit: Path) -> str | None:
    for line in unit.read_text(encoding="utf-8").splitlines():
        match = re.match(r"ExecStart=\S+python\S*\s+-m\s+(\S+)", line.strip())
        if match:
            return match.group(1)
    return None


def _runnable(module: str) -> bool:
    spec = importlib.util.find_spec(module)
    if spec is None or spec.origin is None:
        return False
    return "__main__" in Path(spec.origin).read_text(encoding="utf-8")


def test_every_unit_not_known_stale_starts_a_runnable_module() -> None:
    broken = {}
    for unit in sorted(DEPLOY.glob("*.service")):
        module = _exec_module(unit)
        if module is None or unit.name in KNOWN_STALE:
            continue
        if not _runnable(module):
            broken[unit.name] = module
    assert broken == {}


def test_the_known_stale_list_does_not_hide_a_unit_that_was_fixed() -> None:
    fixed = []
    for name in KNOWN_STALE:
        module = _exec_module(DEPLOY / name)
        if module is not None and _runnable(module):
            fixed.append(name)
    assert fixed == [], f"remove from KNOWN_STALE: {fixed}"


def test_the_shadow_unit_runs_the_bounded_feed() -> None:
    text = (DEPLOY / "lab-shadow.service").read_text(encoding="utf-8")
    assert "indodax_lab.cli.shadow" in text
    assert " run " in text and "--max-seconds" in text
