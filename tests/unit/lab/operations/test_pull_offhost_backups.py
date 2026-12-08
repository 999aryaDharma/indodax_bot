"""The off-host copy pulls each new bundle once, verified, and never places a corrupt one."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from indodax_lab.operations.backup import create_backup_bundle  # noqa: E402
from scripts.pull_offhost_backups import pull  # noqa: E402

TAR = (
    "import sys, tarfile, pathlib; base = pathlib.Path(sys.argv[1]);"
    "t = tarfile.open(fileobj=sys.stdout.buffer, mode='w|');"
    "t.add(base / sys.argv[2], arcname=sys.argv[2]); t.close()"
)
LS = "import os, sys; print(chr(10).join(sorted(os.listdir(sys.argv[1]))))"


def _host(tmp_path: Path, tamper: bool = False):  # noqa: ANN202
    """`asus` stands in for the ASUS directories; only the research one exists."""
    asus = tmp_path / "asus"
    source = tmp_path / "root"
    source.mkdir()
    (source / "data.txt").write_text("ledger", encoding="utf-8")
    create_backup_bundle(source, ["data.txt"], asus / "research" / "asus-1", source_host="asus")
    if tamper:
        (asus / "research" / "asus-1" / "data.txt").write_text("changed", encoding="utf-8")

    def command(_host: str, directory: str, *argv: str) -> list[str]:
        local = asus / Path(directory).name
        if argv[0] == "ls":
            return [sys.executable, "-c", LS, str(local)]
        return [sys.executable, "-c", TAR, str(local), argv[-1]]

    return command


def test_new_bundles_are_pulled_once_and_verified(tmp_path: Path) -> None:
    command = _host(tmp_path)
    dest = tmp_path / "laptop"
    report = pull("asus", dest, command)
    assert report == {"pulled": ["research/asus-1"], "missing_sources": ["production"]}
    assert (dest / "research" / "asus-1" / "data.txt").read_text(encoding="utf-8") == "ledger"
    assert pull("asus", dest, command)["pulled"] == []


def test_a_corrupt_copy_never_takes_the_bundles_place(tmp_path: Path) -> None:
    dest = tmp_path / "laptop"
    with pytest.raises(ValueError):
        pull("asus", dest, _host(tmp_path, tamper=True))
    assert not (dest / "research" / "asus-1").exists()
