"""Architecture guard: labeled ESTIMATED arena ranks never feed promotion or gates.

Owner condition (2026-10-07): rank on an ESTIMATED net (verified schedule,
fees applied once per trial) is a display choice only. Promotion, candidate
qualification and readiness/G1 code must not import the arena-rank binding.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path("src/indodax_lab")
FORBIDDEN = "indodax_lab.evaluation.experiment_fee_binding"
GUARDED = (
    "evaluation/promotion_requests.py",
    "evaluation/candidates.py",
    "evaluation/qualification_producers.py",
    "paper/promotion.py",
    "api/services/readiness.py",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def test_guarded_modules_exist() -> None:
    missing = [rel for rel in GUARDED if not (ROOT / rel).is_file()]
    assert missing == [], f"guard list is stale: {missing}"


def test_promotion_and_gates_do_not_import_arena_rank_binding() -> None:
    violations = {
        rel: sorted(i for i in _imports(ROOT / rel) if i.startswith(FORBIDDEN))
        for rel in GUARDED
    }
    violations = {rel: hits for rel, hits in violations.items() if hits}
    assert violations == {}, (
        "ESTIMATED arena ranks are display-only; promotion/qualification/readiness "
        f"must not consume them: {violations}"
    )
