"""The opt-in demo must exercise every console workflow while staying visibly fake and local."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.dev_server import build_parser, create_local_dev_app, create_selected_app
from scripts.local_demo_production import DEMO_HEADER, create_demo_app

BASE = "/api/v1/production"


@pytest.fixture()
def demo(tmp_path: Path):
    with TestClient(create_demo_app(tmp_path)) as client:
        yield client


def test_every_read_surface_is_available_with_demo_sources(demo: TestClient) -> None:
    for path in (
        "/overview",
        "/portfolio",
        "/positions",
        "/orders/page",
        "/fills/page",
        "/ledger",
        "/reconciliation",
        "/release",
        "/audit",
        "/command-state",
        "/adoption",
    ):
        response = demo.get(f"{BASE}{path}")
        assert response.status_code == 200, path
        body = response.json()
        assert body["status"] in {"AVAILABLE", "PARTIAL"}, (path, body["status"])


def test_every_response_is_marked_as_fake(demo: TestClient) -> None:
    for path in ("/overview", "/command-state", "/adoption"):
        assert demo.get(f"{BASE}{path}").headers[DEMO_HEADER[0]] == DEMO_HEADER[1]


def test_demo_operator_can_run_guarded_workflows_end_to_end(demo: TestClient) -> None:
    state = demo.get(f"{BASE}/command-state").json()["data"]
    assert state["can_control"] is True

    paused = demo.post(
        f"{BASE}/commands/pause-entry",
        json={"request_id": "demo-pause", "reason": "demo pause", "expected_revision": 1},
    ).json()
    assert paused["status"] == "APPLIED"
    assert demo.get(f"{BASE}/command-state").json()["data"]["command_revision"] == 2

    proposed = demo.post(
        f"{BASE}/commands/adoption/propose",
        json={
            "request_id": "demo-propose",
            "reason": "adopt demo BTC",
            "expected_revision": 0,
            "assignments": [
                {"pair": "btc_idr", "asset": "btc", "strategy_id": "demo-s1", "quantity": "0.004"}
            ],
            "mark_prices": {"btc_idr": "1000000000"},
        },
    ).json()
    assert proposed["status"] == "ACCEPTED", proposed
    decided = demo.post(
        f"{BASE}/commands/adoption/decide",
        json={
            "request_id": "demo-decide",
            "reason": "approve demo adoption",
            "expected_revision": 0,
            "proposal_id": proposed["data"]["proposal_id"],
            "proposal_hash": proposed["data"]["proposal_hash"],
            "decision": "APPROVE",
        },
    ).json()
    assert decided["status"] == "APPLIED", decided
    owned = demo.get(f"{BASE}/adoption").json()["data"]["owned_assets"]
    assert [(a["pair"], a["strategy_id"]) for a in owned] == [("btc_idr", "demo-s1")]


def test_resume_stays_blocked_in_demo_because_no_risk_authority_is_faked(
    demo: TestClient,
) -> None:
    receipt = demo.post(
        f"{BASE}/commands/resume",
        json={"request_id": "demo-resume", "reason": "demo resume", "expected_revision": 1},
    )
    assert receipt.status_code == 409 or receipt.json()["status"] == "BLOCKED"


def test_demo_cannot_be_combined_with_credentials() -> None:
    args = build_parser().parse_args(["--demo", "--api-key", "k", "--secret-key", "s"])
    with pytest.raises(SystemExit):
        create_selected_app(args)


def test_default_preview_is_unchanged_and_not_demo() -> None:
    args = build_parser().parse_args([])
    with TestClient(create_selected_app(args)) as client:
        assert DEMO_HEADER[0] not in client.get(f"{BASE}/overview").headers
        assert client.post(f"{BASE}/commands/kill-switch", json={}).status_code == 404


def test_default_preview_factory_is_still_the_read_only_one() -> None:
    with TestClient(create_local_dev_app()) as client:
        assert client.get(f"{BASE}/command-state").json()["data"]["can_control"] is False


def test_demo_lists_agents_per_pair_with_each_analysis_stack(demo: TestClient) -> None:
    rows = demo.get(f"{BASE}/agents").json()["data"]["data"]
    by_pair: dict[str, list[dict]] = {}
    for row in rows:
        by_pair.setdefault(row["pair"], []).append(row)
    assert len(by_pair["btc_idr"]) >= 2
    assert {row["kind"] for row in rows} >= {"TA", "TA+ML", "TA+DL", "TA+ML+DL"}


def test_demo_has_pending_approvals_with_plans_and_they_can_be_decided(demo: TestClient) -> None:
    pending = demo.get(f"{BASE}/approvals").json()["data"]["pending"]
    assert len(pending) >= 2
    planned = next(item for item in pending if item["plan_available"])
    assert planned["stop_loss"] is not None and planned["risk_amount"] is not None

    receipt = demo.post(
        f"{BASE}/commands/approvals/decide",
        json={
            "request_id": "demo-approve",
            "reason": "Reviewed the demo plan",
            "expected_revision": 1,
            "proposal_id": planned["proposal_id"],
            "decision": "APPROVE",
            "proposal_hash": planned["proposal_hash"],
        },
    ).json()
    # The demo runs in SHADOW: an approval would never execute, so it is refused by name.
    assert receipt["status"] == "BLOCKED"
    assert "MODE_NOT_MANUAL_APPROVAL" in receipt["validation_issues"]
    rejected = demo.post(
        f"{BASE}/commands/approvals/decide",
        json={
            "request_id": "demo-reject",
            "reason": "Reviewed the demo plan",
            "expected_revision": receipt["effective_revision"],
            "proposal_id": planned["proposal_id"],
            "decision": "REJECT",
            "proposal_hash": planned["proposal_hash"],
        },
    ).json()
    assert rejected["status"] == "REJECTED", rejected
    remaining = demo.get(f"{BASE}/approvals").json()["data"]
    assert planned["proposal_id"] not in {item["proposal_id"] for item in remaining["pending"]}


def test_demo_kill_switch_can_be_engaged_and_then_reset_through_the_evidence_gates(
    demo: TestClient,
) -> None:
    engaged = demo.post(
        f"{BASE}/commands/kill-switch",
        json={"request_id": "demo-kill", "reason": "demo halt", "expected_revision": 1},
    ).json()
    assert engaged["status"] == "APPLIED"
    assert demo.get(f"{BASE}/risk").json()["data"]["kill_switch_active"] is True

    revision = demo.get(f"{BASE}/command-state").json()["data"]["command_revision"]
    reset = demo.post(
        f"{BASE}/commands/kill-switch/reset",
        json={"request_id": "demo-reset", "reason": "demo reset", "expected_revision": revision},
    ).json()
    assert reset["status"] == "APPLIED", reset
    assert demo.get(f"{BASE}/risk").json()["data"]["kill_switch_active"] is False
