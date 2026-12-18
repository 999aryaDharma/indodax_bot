"""Static guarantees of the Phase 1 deployment files (they cannot be built in CI here)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

PHASE1 = Path(__file__).resolve().parents[2] / "deploy" / "phase1"


def _compose() -> dict:
    return yaml.safe_load((PHASE1 / "docker-compose.yml").read_text(encoding="utf-8"))


def test_every_service_is_locked_down_and_memory_bounded() -> None:
    for name, service in _compose()["services"].items():
        assert service.get("read_only") is True, name
        assert "ALL" in service.get("cap_drop", []), name
        assert "no-new-privileges:true" in service.get("security_opt", []), name
        assert service.get("mem_limit"), name


def test_read_only_console_is_reachable_only_through_a_root_only_socket() -> None:
    # Same boundary as the trading stack: a loopback port lets any host process forge
    # Tailscale-User-Login and read the account; nginx chmods sockets 0666, so the named volume
    # under the 0710 Docker data root is the boundary.
    compose = _compose()
    assert all(not s.get("ports") for s in compose["services"].values())
    assert "console-socket:/console" in compose["services"]["web"]["volumes"]
    # Exactly a named local volume: a driver/driver_opts bind would put the 0666 socket on the host.
    assert compose["volumes"]["console-socket"] == {"name": "indodax-readonly-console"}
    conf = (PHASE1 / "nginx.conf").read_text(encoding="utf-8")
    assert "listen unix:/console/console.sock;" in conf
    assert not re.search(r"listen\s+\d", conf)


def test_state_is_mounted_read_only_and_secrets_live_outside_the_repo() -> None:
    api = _compose()["services"]["api"]
    assert any(str(v).endswith(":/state:ro") for v in api["volumes"])
    assert str(api["env_file"]).startswith("/etc/")
    text = (PHASE1 / "docker-compose.yml").read_text(encoding="utf-8")
    assert not re.search(r"(?i)(secret|api_key)\s*[:=]\s*\S{8,}", text.replace("INDODAX_VIEW", ""))


def test_nginx_only_forwards_read_methods_and_does_not_serve_research() -> None:
    conf = (PHASE1 / "nginx.conf").read_text(encoding="utf-8")
    assert "limit_except GET HEAD { deny all; }" in conf
    assert "Tailscale-User-Login" in conf
    assert "RESEARCH_NOT_DEPLOYED" in conf and "SYSTEM_NOT_DEPLOYED" in conf


def test_the_image_runs_unprivileged_and_starts_the_read_only_entry_point() -> None:
    dockerfile = (PHASE1 / "Dockerfile").read_text(encoding="utf-8")
    assert "USER 10001" in dockerfile
    assert "indodax_lab.runtimes.production.control_plane" in dockerfile
    assert "requirements-production-api.txt" in dockerfile
    # Found on the first ASUS deploy: without configs/ every L2 agent failed STRATEGY_CONFIG_NOT_FOUND.
    assert "COPY configs ./configs" in dockerfile


def _trading() -> dict:
    return yaml.safe_load((PHASE1 / "docker-compose.trading.yml").read_text(encoding="utf-8"))


def test_trading_stack_is_locked_down_and_owns_its_state() -> None:
    services = _trading()["services"]
    for name, service in services.items():
        assert service.get("read_only") is True, name
        assert "ALL" in service.get("cap_drop", []), name
        assert "no-new-privileges:true" in service.get("security_opt", []), name
        assert service.get("mem_limit"), name
    trader = services["trader"]
    assert trader["command"][-3:] == ["-m", "indodax_lab.runtimes.production.trader", "run"][-3:]
    assert trader["environment"]["PRODUCTION_TRADING_MODE"] == "MANUAL_APPROVAL"
    assert any(str(v).endswith(":/state") for v in trader["volumes"])  # the single writer
    assert str(trader["env_file"]) == "/etc/indodax/production-trader.env"


def test_trading_console_is_reachable_only_through_a_root_only_socket() -> None:
    # A loopback TCP port lets any host process forge Tailscale-User-Login and get control.
    # nginx chmods unix sockets 0666, so the directory is the boundary: a named volume lives
    # under /var/lib/docker (0710 root), which no non-root host user can traverse.
    compose = _trading()
    services = compose["services"]
    assert all(not s.get("ports") for s in services.values())
    assert "console-socket:/console" in services["web"]["volumes"]
    assert compose["volumes"]["console-socket"] == {"name": "indodax-trading-console"}
    conf = (PHASE1 / "nginx-trading.conf").read_text(encoding="utf-8")
    assert "listen unix:/console/console.sock;" in conf
    assert not re.search(r"listen\s+\d", conf)


def test_phase1_console_observes_into_its_own_writable_root() -> None:
    api = _compose()["services"]["api"]
    assert api["environment"]["OBSERVATION_STATE_ROOT"] == "/observation"
    assert any(str(v).endswith(":/observation") for v in api["volumes"])


def test_trading_nginx_posts_only_to_guarded_commands() -> None:
    conf = (PHASE1 / "nginx-trading.conf").read_text(encoding="utf-8")
    commands = conf.split("location /api/v1/production/commands/", 1)[1].split("}", 2)
    assert "limit_except POST { deny all; }" in commands[0] + "}"
    assert "limit_except GET HEAD { deny all; }" in conf


def test_trading_console_serves_research_and_system_behind_the_production_identity_gate() -> None:
    """Research takes writes (the Workbench); System stays read-only. Both need the identity."""
    conf = (PHASE1 / "nginx-trading.conf").read_text(encoding="utf-8")
    for prefix in ("/api/v1/research/", "/api/v1/system/"):
        block = conf.split(f"location {prefix} {{", 1)[1].split("}", 2)
        body = block[0] + "}" + block[1]
        assert ("limit_except GET HEAD { deny all; }" in body) == (prefix == "/api/v1/system/")
        assert "auth_request /_console_identity;" in body
    assert "proxy_pass http://127.0.0.1:8120/api/v1/production/mode;" in conf
    service = _trading()["services"]["research-console"]
    assert service["read_only"] is True and "ALL" in service["cap_drop"] and service["mem_limit"]
    assert not any(service.get(k) for k in ("ports", "env_file", "environment"))
    assert [str(v).split(":")[-1] for v in service["volumes"]] == ["/research"]
    assert "production" not in str(service["volumes"]).lower()
    assert "scripts/research_console.py" in service["command"]
    dockerfile = (PHASE1 / "Dockerfile").read_text(encoding="utf-8")
    assert "scripts/research_console.py" in dockerfile
    assert "scripts/dev_research_server.py" in dockerfile
    system = _trading()["services"]["system-console"]
    assert system["read_only"] is True and "ALL" in system["cap_drop"] and system["mem_limit"]
    assert not any(system.get(k) for k in ("ports", "env_file"))
    assert set(system["environment"]) == {"BACKUP_DIR", "SYSTEM_STATE_DIR", "SHADOW_AGENTS_DIR"}
    assert system["environment"]["SHADOW_AGENTS_DIR"] == "/research/agents"
    mounts = [str(v).rsplit("}", 1)[-1] for v in system["volumes"]]
    assert mounts == [":/backups:ro", "/agents:/research/agents:ro"]  # agents only, never the root
    assert "http://system-console:8122" in conf and "http://research-console:8121" in conf


def test_l2_shadow_is_research_only_bounded_and_holds_no_credentials() -> None:
    compose = yaml.safe_load((PHASE1 / "docker-compose.shadow.yml").read_text(encoding="utf-8"))
    (service,) = compose["services"].values()
    assert service["read_only"] is True and "ALL" in service["cap_drop"] and service["mem_limit"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert not any(service.get(k) for k in ("ports", "env_file", "environment"))
    assert [str(v).split(":")[-1] for v in service["volumes"]] == ["/research"]
    assert "production" not in str(service["volumes"]).lower()
    command = service["command"]
    assert command[2:5] == ["indodax_lab.cli.shadow", "--research-root", "/research"]
    assert "--max-seconds" in command
    # A model gate decides only from TABULAR_WINDOW contiguous bars: a smaller warmup leaves every
    # model-gated agent vetoing MODEL_FEATURES_WARMUP for days (seen on ASUS 2026-12-08).
    from indodax_lab.runtime.feature_providers import TABULAR_WINDOW

    assert int(command[command.index("--warmup-bars") + 1]) >= TABULAR_WINDOW


def test_the_page_is_revalidated_so_a_browser_never_keeps_an_old_bundle() -> None:
    """Without it a browser kept a week-old index.html pointing at the old bundle (2026-12-09)."""
    for name in ("nginx.conf", "nginx-trading.conf"):
        conf = (PHASE1 / name).read_text(encoding="utf-8")
        root = conf[conf.index("location / {"):]
        assert 'add_header Cache-Control "no-cache"' in root[: root.index("}")]
        assert "location /assets/" in conf and "immutable" in conf
        assert "gzip on;" in conf and "application/javascript" in conf


def test_the_scout_is_research_only_credential_free_and_writes_only_the_research_root() -> None:
    compose = yaml.safe_load((PHASE1 / "docker-compose.scout.yml").read_text(encoding="utf-8"))
    (service,) = compose["services"].values()
    assert service["read_only"] is True and "ALL" in service["cap_drop"] and service["mem_limit"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert not any(service.get(k) for k in ("ports", "env_file", "environment"))
    assert [str(v).split(":")[-1] for v in service["volumes"]] == ["/research"]
    assert "production" not in str(service["volumes"]).lower()
    assert service["command"][2:5] == ["indodax_lab.cli.scout", "--research-root", "/research"]


def test_the_image_switches_onnxruntime_telemetry_off() -> None:
    """onnxruntime phones home on import unless this is set (seen from ASUS, 2026-12-08)."""
    assert "ORT_DISABLE_TELEMETRY=1" in (PHASE1 / "Dockerfile").read_text(encoding="utf-8")


def test_every_image_names_the_commit_it_was_built_from() -> None:
    """Forward evidence must be tied to a code version (audit I1, 2026-12-10)."""
    dockerfile = (PHASE1 / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG GIT_SHA" in dockerfile
    assert "LABEL org.opencontainers.image.revision=$GIT_SHA" in dockerfile
    assert "GIT_SHA=$GIT_SHA" in dockerfile  # also an env var at runtime
    for name in ("docker-compose.yml", "docker-compose.scout.yml", "docker-compose.shadow.yml",
                 "docker-compose.trading.yml"):
        compose = yaml.safe_load((PHASE1 / name).read_text(encoding="utf-8"))
        for service, spec in compose["services"].items():
            if "build" in spec:
                assert spec["build"]["args"]["GIT_SHA"] == "${GIT_SHA:-unknown}", (name, service)
    assert (PHASE1 / "REVISION").read_text(encoding="utf-8").strip() == "$Format:%H$"
    attributes = (PHASE1.parents[1] / ".gitattributes").read_text(encoding="utf-8")
    assert "deploy/phase1/REVISION export-subst" in attributes.splitlines()


def _compose_up(
    tmp_path: Path, revision: str, compose: str = "x.yml"
) -> subprocess.CompletedProcess:
    """Run compose-up.sh from an archive-like copy (no .git) with a fake `docker` on PATH."""
    phase1 = tmp_path / "repo" / "deploy" / "phase1"
    phase1.mkdir(parents=True)
    shutil.copy(PHASE1 / "compose-up.sh", phase1)
    if (PHASE1 / compose).exists():
        shutil.copy(PHASE1 / compose, phase1)
    (phase1 / "REVISION").write_text(revision + "\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text('#!/bin/sh\necho "docker $* GIT_SHA=$GIT_SHA"\n',
                                    encoding="utf-8", newline="\n")
    (bin_dir / "docker").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
           "GIT_CEILING_DIRECTORIES": str(tmp_path)}
    return subprocess.run([shutil.which("sh"), str(phase1 / "compose-up.sh"), compose, "trader"],
                          capture_output=True, text=True, env=env, check=False)


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_compose_up_bakes_the_archived_commit_and_refuses_anything_else(tmp_path: Path) -> None:
    """A stale or malformed sha would merge different code into one evidence segment (I1)."""
    sha = "0123456789abcdef0123456789abcdef01234567"
    ok = _compose_up(tmp_path / "a", sha)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert f"up -d --build trader GIT_SHA={sha}" in ok.stdout
    for bad in ("$Format:%H$", "abc123", sha + "x"):  # unfilled outside a checkout, short, junk
        refused = _compose_up(tmp_path / str(abs(hash(bad))), bad)
        assert refused.returncode == 1 and "docker" not in refused.stdout, bad


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX sh")
def test_compose_up_recreates_web_with_the_trader(tmp_path: Path) -> None:
    """web shares the trader's network namespace: left on the old one, nginx 502s (2026-12-17)."""
    sha = "0123456789abcdef0123456789abcdef01234567"
    recreate = "-f docker-compose.trading.yml up -d --no-deps --force-recreate web"
    trading = _compose_up(tmp_path / "t", sha, "docker-compose.trading.yml")
    assert trading.returncode == 0, trading.stdout + trading.stderr
    lines = trading.stdout.splitlines()
    up = next(i for i, line in enumerate(lines) if "up -d --build trader" in line)
    assert any(recreate in line for line in lines[up + 1:]), trading.stdout
    shadow = _compose_up(tmp_path / "s", sha, "docker-compose.shadow.yml")
    assert shadow.returncode == 0 and "--force-recreate web" not in shadow.stdout


def test_the_trader_has_headroom_and_the_research_backup_runs_daily() -> None:
    assert _trading()["services"]["trader"]["mem_limit"] == "1g"  # 620/768 MiB seen 2026-12-09
    timer = (PHASE1 / "indodax-research-backup.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* 03:20:00 UTC" in timer and "Persistent=true" in timer
