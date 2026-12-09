"""Console agent changes are files until the feed (the registry's only writer) applies them."""

from __future__ import annotations

from pathlib import Path

import pytest

from indodax_lab.paper.agent_requests import (
    QueuedAgentWrites,
    RequestApplyingFactory,
    apply_agent_requests,
)
from indodax_lab.paper.agents import AgentError
from tests.integration.lab.test_agent_isolation import SHA_A, _binding, _factory, _manifest


def test_console_requests_wait_for_the_feed_and_apply_once(tmp_path: Path) -> None:
    factory = _factory(tmp_path / "agents", bindings={("cand_exp1", "v1"): _binding(SHA_A)})
    inbox = tmp_path / "agents" / "requests"
    console = QueuedAgentWrites(factory, inbox)

    assert console.register(_manifest("agent_a")).lifecycle == "QUEUED"
    assert factory.list_agents() == []  # the console wrote no registry row

    feed = RequestApplyingFactory(factory, inbox)
    feed.agents_for_feed("any")
    assert factory.get("agent_a").lifecycle == "REGISTERED"

    assert console.start("agent_a").lifecycle == "START_QUEUED"
    assert factory.get("agent_a").lifecycle == "REGISTERED"
    assert apply_agent_requests(factory, inbox)[0].endswith(":ok")
    assert factory.get("agent_a").lifecycle == "RUNNING"
    assert apply_agent_requests(factory, inbox) == []  # moved to done/: never applied twice
    assert len(list((inbox / "done").glob("*.json"))) == 2


def test_a_failing_request_is_kept_with_its_reason_and_recover_stays_on_the_host(
    tmp_path: Path,
) -> None:
    factory = _factory(tmp_path / "agents", bindings={("cand_exp1", "v1"): _binding(SHA_A)})
    inbox = tmp_path / "agents" / "requests"
    console = QueuedAgentWrites(factory, inbox)
    console.register(_manifest("agent_a"))
    apply_agent_requests(factory, inbox)
    factory.retire("agent_a")
    console.start("agent_a")  # allowed to queue; the feed refuses a retired agent

    [line] = apply_agent_requests(factory, inbox)
    assert "AGENT_RETIRED" in line
    [error] = (inbox / "failed").glob("*.error")
    assert "AGENT_RETIRED" in error.read_text(encoding="utf-8")
    with pytest.raises(AgentError, match="AGENT_RECOVER_ON_HOST_ONLY"):
        console.recover("agent_a")
    with pytest.raises(AgentError, match="AGENT_NOT_FOUND"):
        console.start("nobody")


def test_register_then_start_from_the_console_before_the_feed_runs(tmp_path: Path) -> None:
    factory = _factory(tmp_path / "agents", bindings={("cand_exp1", "v1"): _binding(SHA_A)})
    inbox = tmp_path / "agents" / "requests"
    console = QueuedAgentWrites(factory, inbox)
    console.register(_manifest("agent_a"))
    assert console.start("agent_a").lifecycle == "START_QUEUED"
    assert [line.split(":", 1)[1] for line in apply_agent_requests(factory, inbox)] == ["ok", "ok"]
    assert factory.get("agent_a").lifecycle == "RUNNING"


def test_the_http_adapter_serves_parallel_reads_of_the_shared_registry(tmp_path: Path) -> None:
    """The Playground reads every agent at once; parallel reads on one connection failed (503)."""
    from concurrent.futures import ThreadPoolExecutor

    from indodax_lab.web.research_services import DurableAgentAdapter

    factory = _factory(tmp_path / "agents", bindings={("cand_exp1", "v1"): _binding(SHA_A)})
    for n in range(6):
        factory.register(_manifest(f"agent_{n}"))
    adapter = DurableAgentAdapter(factory)

    with ThreadPoolExecutor(16) as pool:
        found = list(pool.map(lambda n: adapter.get(f"agent_{n % 6}"), range(120)))

    assert all(item is not None and item["agent_id"] == f"agent_{n % 6}"
               for n, item in enumerate(found))
