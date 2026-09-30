import sqlite3
from decimal import Decimal

from indodax_lab.execution.state_store import ExecutionStateStore


def test_dashboard_read_does_not_configure_wal_or_initialize_database(tmp_path, monkeypatch):
    path = tmp_path / "state.sqlite3"
    store = ExecutionStateStore(path, namespace="production", initial_cash=Decimal("10"))
    expected = store.restore()
    statements = []
    original = sqlite3.connect

    def connect(*args, **kwargs):
        conn = original(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    actual = store.restore(read_only=True)
    assert actual == expected
    assert not any("journal_mode" in sql.lower() for sql in statements)
    assert not any(
        sql.lstrip().upper().startswith(("CREATE", "INSERT", "UPDATE", "DELETE"))
        for sql in statements
    )
    store.db_path = tmp_path / "missing.sqlite3"
    try:
        store.restore(read_only=True)
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("missing database must not be initialized")
    assert not store.db_path.exists()
