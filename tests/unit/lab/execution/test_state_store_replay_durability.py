"""A replay store trades fsync-per-commit for speed; transactions and results stay the same."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.execution.state_store import ExecutionStateStore


def test_full_durability_is_the_default_and_opens_a_connection_per_use(tmp_path: Path) -> None:
    store = ExecutionStateStore(tmp_path / "s.db", namespace="n", initial_cash=Decimal("100"))
    with store._connect() as first:  # noqa: SLF001
        sync_mode = first.execute("PRAGMA synchronous").fetchone()[0]
    with store._connect() as second:  # noqa: SLF001
        pass
    assert sync_mode == 2  # FULL
    assert first is not second


def test_a_replay_store_keeps_one_connection_without_fsync_but_commits(tmp_path: Path) -> None:
    path = tmp_path / "s.db"
    store = ExecutionStateStore(
        path, namespace="n", initial_cash=Decimal("100"), durability="replay"
    )
    with store._connect() as first:  # noqa: SLF001
        sync_mode = first.execute("PRAGMA synchronous").fetchone()[0]
    with store._connect() as second:  # noqa: SLF001
        pass
    assert sync_mode == 0  # OFF
    assert first is second
    assert store.restore().cash == Decimal("100")
    store.close()

    reopened = ExecutionStateStore(path, namespace="n", initial_cash=Decimal("100"))
    assert reopened.restore().cash == Decimal("100")  # what the replay store committed is on disk


def test_a_failed_transaction_rolls_back_on_the_shared_connection(tmp_path: Path) -> None:
    store = ExecutionStateStore(
        tmp_path / "s.db", namespace="n", initial_cash=Decimal("100"), durability="replay"
    )
    with pytest.raises(RuntimeError), store._connect() as conn:  # noqa: SLF001
        conn.execute("UPDATE state_metadata SET current_cash = '999'")
        raise RuntimeError("boom")
    assert store.restore().cash == Decimal("100")
    store.close()


def test_an_unknown_durability_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="DURABILITY_UNSUPPORTED"):
        ExecutionStateStore(tmp_path / "s.db", namespace="n", durability="fast")  # type: ignore[arg-type]


def test_a_read_only_store_cannot_use_replay_durability(tmp_path: Path) -> None:
    ExecutionStateStore(tmp_path / "s.db", namespace="n", initial_cash=Decimal("1")).close()
    with pytest.raises(ValueError, match="DURABILITY_UNSUPPORTED"):
        ExecutionStateStore(
            tmp_path / "s.db", namespace="n", read_only=True, durability="replay"
        )
