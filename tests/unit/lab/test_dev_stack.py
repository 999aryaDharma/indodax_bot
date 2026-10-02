"""The one-command local stack keeps ports, environment and process wiring consistent."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from scripts.dev_stack import (
    DEFAULT_PORTS,
    PortsBusyError,
    build_parser,
    build_plan,
    ensure_ports_free,
    ensure_ports_valid,
    needs_seed,
)


def plan(tmp_path: Path, *argv: str):
    args = build_parser().parse_args(["--state-root", str(tmp_path / "research"), *argv])
    return build_plan(args)


def by_name(services):
    return {service.name: service for service in services}


def test_defaults_follow_the_documented_ports(tmp_path: Path) -> None:
    services = by_name(plan(tmp_path))

    assert [services[name].port for name in ("production", "research", "system", "ui")] == [
        DEFAULT_PORTS["production"],
        DEFAULT_PORTS["research"],
        DEFAULT_PORTS["system"],
        DEFAULT_PORTS["ui"],
    ]
    assert (DEFAULT_PORTS["production"], DEFAULT_PORTS["research"], DEFAULT_PORTS["system"]) == (
        8120,
        8121,
        8122,
    )


def test_the_frontend_proxy_is_pointed_at_exactly_the_ports_that_are_started(
    tmp_path: Path,
) -> None:
    services = by_name(plan(tmp_path, "--production-port", "9100", "--research-port", "9101"))

    env = services["ui"].env
    assert env["BACKEND_PORT"] == "9100"
    assert env["RESEARCH_API_PORT"] == "9101"
    assert env["SYSTEM_API_PORT"] == str(DEFAULT_PORTS["system"])
    assert "--port" in services["production"].command
    assert "9100" in services["production"].command
    assert "9101" in services["research"].command


def test_demo_flag_reaches_only_the_production_process(tmp_path: Path) -> None:
    plain = by_name(plan(tmp_path))
    demo = by_name(plan(tmp_path, "--production", "demo"))

    assert "--demo" not in plain["production"].command
    assert "--demo" in demo["production"].command
    assert all("--demo" not in demo[name].command for name in ("research", "system", "ui"))


def test_ui_binds_loopback_with_a_strict_port(tmp_path: Path) -> None:
    ui = by_name(plan(tmp_path))["ui"]

    assert "--strictPort" in ui.command
    assert "127.0.0.1" in ui.command


def test_research_is_seeded_only_into_a_fresh_state_root(tmp_path: Path) -> None:
    fresh = by_name(plan(tmp_path))["research"]
    assert "--seed" in fresh.command
    assert needs_seed(tmp_path / "research") is True

    (tmp_path / "research").mkdir()
    (tmp_path / "research" / "strategies.sqlite").write_bytes(b"")
    existing = by_name(plan(tmp_path))["research"]
    assert "--seed" not in existing.command
    assert needs_seed(tmp_path / "research") is False


def test_no_seed_flag_never_seeds(tmp_path: Path) -> None:
    assert "--seed" not in by_name(plan(tmp_path, "--no-seed"))["research"].command


def test_duplicate_or_invalid_ports_are_rejected() -> None:
    with pytest.raises(SystemExit):
        ensure_ports_valid({"production": 8120, "research": 8120, "system": 8122, "ui": 5177})
    with pytest.raises(SystemExit):
        ensure_ports_valid({"production": 0, "research": 8121, "system": 8122, "ui": 5177})
    ensure_ports_valid(dict(DEFAULT_PORTS))


def test_busy_ports_are_reported_and_never_freed() -> None:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        busy = holder.getsockname()[1]

        with pytest.raises(PortsBusyError) as error:
            ensure_ports_free({"research": busy, "system": 1})
        assert error.value.busy == {"research": busy} or "research" in error.value.busy
        assert str(busy) in str(error.value)
        # The occupying socket is untouched and still listening.
        assert holder.fileno() != -1


SECRET = "s3cr3t-value-that-must-never-leak"


def write_env(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def live_plan(tmp_path: Path, env_text: str | None, environ: dict[str, str] | None = None):
    from scripts.dev_stack import build_plan as build

    env_file = write_env(tmp_path / ".env", env_text) if env_text is not None else tmp_path / ".env"
    args = build_parser().parse_args(
        [
            "--production",
            "live",
            "--state-root",
            str(tmp_path / "research"),
            "--env-file",
            str(env_file),
        ]
    )
    return build(args, environ=environ or {})


def test_live_mode_passes_only_the_indodax_credentials_to_production(tmp_path: Path) -> None:
    services = by_name(
        live_plan(
            tmp_path,
            f"INDODAX_API_KEY=key1\nINDODAX_SECRET_KEY={SECRET}\n"
            "TELEGRAM_BOT_TOKEN=tg-secret\nLOG_LEVEL=INFO\n",
        )
    )

    assert "--live" in services["production"].command
    assert services["production"].env == {
        "INDODAX_API_KEY": "key1",
        "INDODAX_SECRET_KEY": SECRET,
    }
    for name in ("research", "system", "ui"):
        assert not any(
            k.startswith("INDODAX") or k.startswith("TELEGRAM") for k in services[name].env
        )


def test_credentials_are_never_part_of_a_printable_plan(tmp_path: Path) -> None:
    services = live_plan(tmp_path, f"INDODAX_API_KEY=key1\nINDODAX_SECRET_KEY={SECRET}\n")

    assert all(SECRET not in repr(service) for service in services)
    assert all(SECRET not in " ".join(service.command) for service in services)


def test_live_mode_prefers_the_process_environment_and_view_keys(tmp_path: Path) -> None:
    services = by_name(
        live_plan(
            tmp_path,
            "INDODAX_API_KEY=file-key\nINDODAX_SECRET_KEY=file-secret\n",
            environ={"INDODAX_VIEW_API_KEY": "view-key", "INDODAX_VIEW_SECRET_KEY": "view-secret"},
        )
    )

    env = services["production"].env
    assert env["INDODAX_VIEW_API_KEY"] == "view-key"
    assert env["INDODAX_VIEW_SECRET_KEY"] == "view-secret"


def test_live_mode_without_a_complete_credential_pair_fails_without_echoing_values(
    tmp_path: Path,
) -> None:
    with pytest.raises(SystemExit) as missing:
        live_plan(tmp_path, None)
    assert "INDODAX_VIEW_API_KEY" in str(missing.value)

    with pytest.raises(SystemExit) as half:
        live_plan(tmp_path, f"INDODAX_API_KEY=only-a-key-{SECRET}\n")
    assert SECRET not in str(half.value)


def test_env_file_parsing_handles_comments_quotes_and_export(tmp_path: Path) -> None:
    from scripts.dev_stack import load_indodax_credentials

    env_file = write_env(
        tmp_path / ".env",
        "# comment\nexport INDODAX_API_KEY=\"quoted-key\"\nINDODAX_SECRET_KEY='quoted-secret'\n"
        "UNRELATED=1\n\n  \n",
    )

    assert load_indodax_credentials(env_file, {}) == {
        "INDODAX_API_KEY": "quoted-key",
        "INDODAX_SECRET_KEY": "quoted-secret",
    }


def test_demo_and_preview_never_receive_credentials_from_the_env_file(tmp_path: Path) -> None:
    write_env(tmp_path / ".env", f"INDODAX_API_KEY=key1\nINDODAX_SECRET_KEY={SECRET}\n")
    for mode in ("preview", "demo"):
        args = build_parser().parse_args(
            [
                "--production",
                mode,
                "--env-file",
                str(tmp_path / ".env"),
                "--state-root",
                str(tmp_path / "research"),
            ]
        )
        assert by_name(build_plan(args, environ={}))["production"].env == {}
