"""L3/L4: scheduled, verified backup of a Production state root (read-only of the source)."""

from __future__ import annotations

import io
import json
import re
import sqlite3
from pathlib import Path

import pytest

from indodax_lab.cli.backup_state import main

REPO_ROOT = Path(__file__).resolve().parents[4]
PHASE1 = REPO_ROOT / "deploy" / "phase1"


def test_backup_bundle_holds_a_consistent_copy_of_every_state_file(tmp_path: Path) -> None:
    state = tmp_path / "state"
    (state / "observation").mkdir(parents=True)
    with sqlite3.connect(state / "execution_state.sqlite3") as conn:
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES ('kept')")
    (state / "mode.json").write_text('{"mode": "READ_ONLY"}', encoding="utf-8")
    (state / "observation" / "incidents.jsonl").write_text("{}\n", encoding="utf-8")
    before = sorted(p.relative_to(state).as_posix() for p in state.rglob("*"))

    out = io.StringIO()
    code = main(
        ["--source", str(state), "--out-root", str(tmp_path / "backups"), "--host", "asus"],
        stdout=out,
    )

    assert code == 0, out.getvalue()
    result = json.loads(out.getvalue())
    bundle = Path(result["bundle"])
    assert bundle.parent == tmp_path / "backups"
    assert set(result["members"]) == {"execution_state.sqlite3", "mode.json", "observation"}
    with sqlite3.connect(bundle / "execution_state.sqlite3") as conn:
        assert conn.execute("SELECT v FROM t").fetchone() == ("kept",)
    # The source is only read: nothing added, removed or left behind.
    assert sorted(p.relative_to(state).as_posix() for p in state.rglob("*")) == before


def test_a_restored_root_backs_up_into_a_bundle_that_restores_again(tmp_path: Path) -> None:
    from indodax_lab.operations.restore import restore_snapshot_bundle

    state = tmp_path / "state"
    state.mkdir()
    (state / "mode.json").write_text("{}", encoding="utf-8")
    roots = []
    for hop in ("a", "b"):
        out = io.StringIO()
        assert main(["--source", str(state), "--out-root", str(tmp_path / hop)], stdout=out) == 0
        bundle = json.loads(out.getvalue())["bundle"]
        state = Path(restore_snapshot_bundle(bundle, tmp_path / f"restored-{hop}").target_root)
        roots.append(state)
    assert (roots[-1] / "mode.json").read_text(encoding="utf-8") == "{}"


def test_missing_source_fails_closed_without_creating_a_bundle(tmp_path: Path) -> None:
    out = io.StringIO()
    code = main(
        ["--source", str(tmp_path / "absent"), "--out-root", str(tmp_path / "b")], stdout=out
    )
    assert code == 2
    assert json.loads(out.getvalue())["ok"] is False
    assert not (tmp_path / "b").exists() or not any((tmp_path / "b").iterdir())


@pytest.mark.parametrize(
    ("unit", "service_name"), [("production", "backup"), ("research", "research-backup")]
)
def test_timer_runs_the_backup_job_of_the_phase1_compose_file(unit: str, service_name: str) -> None:
    """Production state daily; the L2 research root (the G3 forward evidence) weekly."""
    service = (PHASE1 / f"indodax-{unit}-backup.service").read_text(encoding="utf-8")
    timer = (PHASE1 / f"indodax-{unit}-backup.timer").read_text(encoding="utf-8")
    compose = (PHASE1 / "docker-compose.yml").read_text(encoding="utf-8")
    start = re.search(r"^ExecStart=(.+)$", service, re.MULTILINE).group(1)
    assert "docker compose" in start and start.endswith(f" run --rm {service_name}")
    assert re.search(r"^OnCalendar=", timer, re.MULTILINE)
    assert "Persistent=true" in timer
    # Where the repo is actually deployed on ASUS (git archive copy, not /opt).
    assert "WorkingDirectory=/srv/storage/trading-bot/repo/deploy/phase1" in service
    installer = (PHASE1 / "install-backup-timer.sh").read_text(encoding="utf-8")
    assert "for job in production research" in installer
    assert f"indodax-{unit}-backup.timer" in installer
    job = compose[compose.index(f"  {service_name}:") :]
    job = job.split("\n\n", 1)[0]  # this service's block only
    assert "indodax_lab.cli.backup_state" in job
    # A cleanly closed WAL database has no -shm, and SQLite cannot open it on a :ro mount
    # (seen on ASUS 2026-12-08): the mount is rw, the read-only guarantee is the URI mode.
    assert re.search(r"^      - \S+:/state$", job, re.MULTILINE)
    backup_src = Path(__file__).resolve().parents[4] / "src/indodax_lab/operations/backup.py"
    assert "?mode=ro" in backup_src.read_text(encoding="utf-8")
    assert 'profiles: ["jobs"]' in job  # never started by a plain `docker compose up`


def test_a_bundle_is_refused_when_it_would_eat_the_live_stores_headroom(
    tmp_path: Path, monkeypatch
) -> None:
    """Daily research bundles on the agent stores' volume: refuse below max(N GiB, 3x last)."""
    import shutil as _shutil
    from collections import namedtuple

    state = tmp_path / "state"
    state.mkdir()
    (state / "mode.json").write_text("{}", encoding="utf-8")
    backups = tmp_path / "backups"
    (backups / "asus-old").mkdir(parents=True)
    (backups / "asus-old" / "big.bin").write_bytes(b"x" * 1000)
    usage = namedtuple("usage", "total used free")
    args = ["--source", str(state), "--out-root", str(backups), "--min-free-gib", "20"]

    monkeypatch.setattr(_shutil, "disk_usage", lambda _p: usage(0, 0, 19 * 2**30))
    out = io.StringIO()
    assert main(args, stdout=out) == 2
    assert json.loads(out.getvalue())["error"].startswith("INSUFFICIENT_FREE_SPACE")
    assert sorted(p.name for p in backups.iterdir()) == ["asus-old"]  # nothing written

    monkeypatch.setattr(_shutil, "disk_usage", lambda _p: usage(0, 0, 21 * 2**30))
    assert main(args, stdout=io.StringIO()) == 0
    (backups / "asus-old" / "big.bin").write_bytes(b"x" * 8 * 2**20)  # 3x last > free
    for bundle in backups.iterdir():
        if bundle.name != "asus-old":
            _shutil.rmtree(bundle)
    monkeypatch.setattr(_shutil, "disk_usage", lambda _p: usage(0, 0, 20 * 2**20))
    assert main(args[:4] + ["--min-free-gib", "0.001"], stdout=io.StringIO()) == 2


def test_the_research_backup_job_keeps_headroom_on_the_shared_volume() -> None:
    import yaml

    compose = yaml.safe_load((PHASE1 / "docker-compose.yml").read_text(encoding="utf-8"))
    command = compose["services"]["research-backup"]["command"]
    assert command[command.index("--min-free-gib") + 1] == "20"
