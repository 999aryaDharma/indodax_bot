"""OPS-02 restore CLI: verified bundle -> new immutable version in a new or restore-only root."""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

from indodax_lab.cli.backup_state import main as backup
from indodax_lab.cli.restore_state import main as restore


def _bundle(tmp_path: Path) -> Path:
    state = tmp_path / "state"
    state.mkdir()
    with sqlite3.connect(state / "ledger.sqlite3") as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES ('kept')")
    (state / "mode.json").write_text('{"mode": "RECOVERY"}', encoding="utf-8")
    out = io.StringIO()
    assert backup(["--source", str(state), "--out-root", str(tmp_path / "b")], stdout=out) == 0
    return Path(json.loads(out.getvalue())["bundle"])


def _run(*argv: str) -> tuple[int, dict]:
    out = io.StringIO()
    code = restore(list(argv), stdout=out)
    return code, json.loads(out.getvalue())


def test_restore_publishes_a_verified_version_into_a_new_root(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path)
    code, result = _run("--bundle", str(bundle), "--target", str(tmp_path / "restored"))
    assert code == 0, result
    root = Path(result["restored_root"])
    assert root.parent == tmp_path / "restored" / "versions"
    with sqlite3.connect(root / "ledger.sqlite3") as conn:
        assert conn.execute("SELECT v FROM t").fetchall() == [("kept",)]
    assert set(result["files"]) == {"ledger.sqlite3", "mode.json"}
    # A second bundle may be published next to the first one in the same restore store.
    code, again = _run("--bundle", str(bundle), "--target", str(tmp_path / "restored"))
    assert code == 0 and again["restored_root"] == result["restored_root"]


def test_restore_refuses_a_target_that_holds_anything_else(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path)
    live = tmp_path / "live-state"
    live.mkdir()
    (live / "ledger.sqlite3").write_bytes(b"live")
    code, result = _run("--bundle", str(bundle), "--target", str(live))
    assert code == 2 and "TARGET_NOT_EMPTY" in result["error"]
    assert (live / "ledger.sqlite3").read_bytes() == b"live"
    assert sorted(p.name for p in live.iterdir()) == ["ledger.sqlite3"]


def test_restore_refuses_a_bundle_whose_bytes_do_not_match_its_manifest(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path)
    (bundle / "mode.json").write_text('{"mode": "AUTONOMOUS_LIMITED"}', encoding="utf-8")
    target = tmp_path / "restored"
    code, result = _run("--bundle", str(bundle), "--target", str(target))
    assert code == 2 and "ChecksumMismatch" in result["error"]
    assert not (target / "active.json").exists()
