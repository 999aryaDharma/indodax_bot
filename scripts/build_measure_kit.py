"""Build a self-contained kit that measures model latency and memory on another Linux host (ASUS).

The target host has Python 3.10 without pip, and this codebase needs 3.11 (`datetime.UTC`, `StrEnum`).
Nothing is installed there: the kit carries a standalone CPython 3.11, the pure and binary wheels
(unpacked, never `pip install`ed), the `indodax_lab` sources, a verified model package and two shell
scripts. Running it writes only inside the kit directory; `cleanup.sh` deletes that directory.

    python scripts/build_measure_kit.py --package dist/models-2026-10-03 --out dist/measure-kit

Then copy `dist/measure-kit.tar.gz` to the host, extract, `./run.sh`, read `report.json`,
`./cleanup.sh`. `run.sh` runs at the lowest CPU priority, caps the process's address space and stops
after a timeout, so a runaway measurement cannot starve what else runs on the host.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261001/"
    "cpython-3.11.17%2B20261001-x86_64-unknown-linux-gnu-install_only.tar.gz"
)
# Listed with their runtime dependencies and fetched with --no-deps: resolving the whole set for a
# foreign platform backtracks for a very long time, and an explicit list is also auditable.
REQUIREMENTS = [
    "numpy>=1.26,<3", "pandas>=2.1,<3", "python-dateutil", "pytz", "tzdata", "six",
    "pydantic>=2,<3", "pydantic-core==2.46.5", "annotated-types", "typing-extensions", "typing-inspection",
    "PyYAML>=6", "psutil>=5.9", "scipy>=1.11", "xgboost>=2.1,<4",
    "onnxruntime>=1.20,<2", "coloredlogs", "humanfriendly", "flatbuffers", "packaging", "protobuf", "sympy", "mpmath",
]
RUN_SH = """#!/bin/sh
# Measures model latency and memory. Writes only inside this directory. Lowest CPU priority, capped
# address space (default 3 GiB of virtual memory), stops after 15 minutes.
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/site:$PWD/src:$PWD"
export PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
ulimit -v "${KIT_ULIMIT_KB:-3145728}"
rm -rf state && mkdir -p state
nice -n 19 timeout 900 ./python/bin/python3 scripts/measure_model_runtime.py \\
    --bundle package --state-root state --init-research-root \\
    --calls "${KIT_CALLS:-200}" --deadline-ms "${KIT_DEADLINE_MS:-250}" --memory-mb "${KIT_MEMORY_MB:-512}" \\
    --out report.json
"""
CLEANUP_SH = """#!/bin/sh
# Removes this kit directory and nothing else, wherever the script is called from.
set -eu
KIT="$(cd "$(dirname "$0")" && pwd -P)"
[ -f "$KIT/KIT_SHA256" ] && [ -x "$KIT/run.sh" ] || { echo "not a kit directory: $KIT" >&2; exit 1; }
cd /
rm -rf -- "$KIT"
"""


PYTHON_SHA256 = ""  # pin after the first verified download; an empty pin only prints the digest


def _download(url: str, target: Path) -> None:
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=300) as response, target.open("wb") as handle:  # noqa: S310
        shutil.copyfileobj(response, handle)


def build(package: Path, out: Path, cache: Path) -> Path:
    if out.exists():
        if not (out / "KIT_SHA256").is_file():
            raise SystemExit(f"REFUSED: {out} exists and is not a previous kit (no KIT_SHA256); not removing it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    archive = cache / "cpython-3.11-linux-x86_64.tar.gz"
    _download(PYTHON_URL, archive)
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")  # noqa: S202 - a pinned release asset, extracted with the data filter
    wheels = cache / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    requirements = out / "requirements.txt"
    requirements.write_text("\n".join(REQUIREMENTS) + "\n", encoding="utf-8")
    subprocess.run(
        [
            sys.executable, "-m", "pip", "download", "--dest", str(wheels), "--only-binary=:all:",
            "--platform", "manylinux2014_x86_64", "--platform", "manylinux_2_17_x86_64",
            "--platform", "manylinux_2_28_x86_64", "--platform", "any",
            "--python-version", "3.11", "--implementation", "cp", "--abi", "cp311",
            "--no-deps", "-r", str(requirements),
        ],
        check=True,
    )
    site = out / "site"
    site.mkdir()
    for wheel in sorted(wheels.glob("*.whl")):
        with zipfile.ZipFile(wheel) as archive_file:
            archive_file.extractall(site)  # a wheel is a zip of importable files; nothing is installed
    shutil.copytree(
        ROOT / "src" / "indodax_lab", out / "src" / "indodax_lab",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (out / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "measure_model_runtime.py", out / "scripts")
    shutil.copytree(ROOT / "configs" / "features", out / "configs" / "features")
    shutil.copytree(ROOT / "configs" / "costs", out / "configs" / "costs")
    shutil.copytree(package, out / "package")
    for name, text in (("run.sh", RUN_SH), ("cleanup.sh", CLEANUP_SH)):
        (out / name).write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    digest = hashlib.sha256()
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        digest.update(path.relative_to(out).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    (out / "KIT_SHA256").write_text(digest.hexdigest() + "\n", encoding="ascii")
    archive_path = out.parent / f"{out.name}.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tar:
        tar.add(out, arcname=out.name)
    return archive_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--package", type=Path, required=True, help="a model package from package_models.py")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=ROOT / "tmp" / "kit-cache")
    args = parser.parse_args(argv)
    print(build(args.package, args.out, args.cache))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
