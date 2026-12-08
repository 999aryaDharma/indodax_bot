"""requirements-production-api.txt must cover everything the read-only API process imports."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared(path: Path, seen: set[Path] | None = None) -> set[str]:
    seen = seen or set()
    if path in seen:
        return set()
    seen.add(path)
    names: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("-r "):
            names |= _declared(path.parent / line[3:].strip(), seen)
            continue
        names.add(_normalize(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0]))
    return names


def _closure(direct: set[str]) -> set[str]:
    out, queue = set(), list(direct)
    while queue:
        name = queue.pop()
        if name in out:
            continue
        out.add(name)
        try:
            requires = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue
        for requirement in requires:
            if "extra ==" in requirement:
                continue
            queue.append(_normalize(re.split(r"[<>=!~\[; (]", requirement, maxsplit=1)[0]))
    return out


def test_every_third_party_import_of_the_read_only_api_is_declared() -> None:
    probe = (
        "import json, sys\n"
        "import indodax_lab.runtimes.production.control_plane\n"
        "import indodax_lab.runtimes.production.trader\n"
        "import indodax_lab.runtimes.production.live\n"
        "import indodax_lab.runtimes.production.release_agents\n"
        "import indodax_lab.market.depth\n"
        "import indodax_lab.market.gateway\n"
        "import indodax_lab.paper.live_feed\n"
        # L2 shadow runs from the same image (deploy/phase1/docker-compose.shadow.yml).
        "import indodax_lab.cli.shadow\n"
        "import indodax_lab.paper.research_composition\n"
        "import indodax_lab.operations.restore\n"
        "import indodax_lab.cli.backfill_candles\n"
        "import indodax_lab.data.indodax_candles\n"
        "import indodax_lab.execution.indodax_trading\n"
        "print(json.dumps(sorted({m.split('.')[0] for m in sys.modules} - set(sys.stdlib_module_names))))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(SRC), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
        check=True,
    )
    tops = set(json.loads(result.stdout)) - {"indodax_lab", "cython_runtime"}
    owners = metadata.packages_distributions()
    needed = {
        _normalize(dist)
        for top in tops
        for dist in owners.get(top, [])
    }
    declared = _closure(_declared(ROOT / "requirements-production-api.txt"))
    # Optional accelerators/legacy shims that only appear when installed in a dev environment.
    optional = {"brotli", "chardet", "setuptools", "sniffio"}
    missing = sorted(needed - declared - optional)
    assert missing == [], f"add to requirements-production-api.txt: {missing}"


def test_pydantic_is_pinned_to_one_version_where_strategies_are_published_and_verified() -> None:
    """Strategy hashes cover pydantic's JSON schema: a host on another release rejects every
    manifest published elsewhere (ASUS on 2.14 refused all of Lenovo's 2.9 strategies)."""
    import re

    pins = {
        name: re.findall(r"^pydantic==(\S+)", (ROOT / name).read_text(encoding="utf-8"), re.M)
        for name in ("requirements-production-api.txt", "requirements-research.txt")
    }
    assert all(len(found) == 1 for found in pins.values()), pins
    assert len({found[0] for found in pins.values()}) == 1, pins
