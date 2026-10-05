"""Every systemd unit must start a module that exists and can be run with `python -m`.

One unit is known to be stale (its entry point was never written to match). It is
listed explicitly so the gap stays visible and a new broken unit fails the build.
`lab-collector.service` and `lab-worker.service` were removed from this list on
2026-10-05 (GAP-2.1: real entry points + static tests in
tests/unit/lab/cli/test_service_units.py).
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
KNOWN_STALE = {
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
