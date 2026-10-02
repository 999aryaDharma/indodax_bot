"""Entrypoint guards for the read-only Production API: fail closed before binding a socket."""

from __future__ import annotations

from pathlib import Path

import pytest

from indodax_lab.cli import production_api

ENV = {
    "INDODAX_PRODUCTION_STATE_ROOT": "",
    "INDODAX_ALLOWED_LOGINS": "operator@example.com",
    "INDODAX_VIEW_API_KEY": "view-key",
    "INDODAX_VIEW_SECRET_KEY": "view-secret",
}


def _env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    return {**ENV, "INDODAX_PRODUCTION_STATE_ROOT": str(tmp_path), **overrides}


def test_refuses_to_start_without_view_credentials(tmp_path: Path) -> None:
    env = _env(tmp_path)
    del env["INDODAX_VIEW_SECRET_KEY"]
    with pytest.raises(SystemExit, match="INDODAX_VIEW_API_KEY"):
        production_api.build_from_env(env)


def test_a_trading_key_is_never_accepted_as_a_fallback(tmp_path: Path) -> None:
    env = _env(tmp_path)
    del env["INDODAX_VIEW_API_KEY"], env["INDODAX_VIEW_SECRET_KEY"]
    env.update(INDODAX_API_KEY="trade-key", INDODAX_SECRET_KEY="trade-secret")
    with pytest.raises(SystemExit, match="INDODAX_VIEW_API_KEY"):
        production_api.build_from_env(env)


def test_refuses_missing_allow_list_or_state_root(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="ALLOWED_LOGINS_REQUIRED"):
        production_api.build_from_env(_env(tmp_path, INDODAX_ALLOWED_LOGINS=""))
    with pytest.raises(SystemExit, match="PRODUCTION_STATE_ROOT_REQUIRED"):
        production_api.build_from_env(_env(tmp_path, INDODAX_PRODUCTION_STATE_ROOT=""))


def test_builds_an_app_from_a_complete_environment(tmp_path: Path) -> None:
    app = production_api.build_from_env(_env(tmp_path))
    assert app.state.commands_enabled is False


def test_binds_loopback_only() -> None:
    assert production_api.parse_args([]).host == "127.0.0.1"
    for host in ("0.0.0.0", "192.168.1.5", "::"):
        with pytest.raises(SystemExit):
            production_api.parse_args(["--host", host])
    assert production_api.parse_args(["--host", "::1", "--port", "8120"]).port == 8120


@pytest.mark.parametrize("name", ["INDODAX_API_KEY", "INDODAX_SECRET_KEY"])
def test_refuses_to_start_while_trading_credentials_are_in_the_environment(
    tmp_path: Path, name: str
) -> None:
    with pytest.raises(SystemExit, match="trading credentials"):
        production_api.build_from_env(_env(tmp_path, **{name: "x" * 12}))
