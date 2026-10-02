"""Static guarantees of the Phase 1 deployment files (they cannot be built in CI here)."""

from __future__ import annotations

import re
from pathlib import Path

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


def test_the_only_published_port_is_loopback() -> None:
    ports = [p for s in _compose()["services"].values() for p in s.get("ports", [])]
    assert ports and all(str(p).startswith("127.0.0.1:") for p in ports)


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
