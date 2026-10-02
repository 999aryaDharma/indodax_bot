"""Read models the guarded command UI depends on: command fence state and adoption review."""

from __future__ import annotations

from pathlib import Path

from adoption_support import (
    DECIDE,
    OPERATOR,
    VIEWER,
    FakeVenue,
    accepted_proposal,
    decide_body,
    make_client,
)
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app

COMMAND_STATE = "/api/v1/production/command-state"
ADOPTION = "/api/v1/production/adoption"


def test_command_state_reports_real_fences_not_a_constant(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)

    first = client.get(COMMAND_STATE).json()
    assert first["status"] == "AVAILABLE"
    assert first["data"]["command_revision"] == 1
    assert first["data"]["entries_paused"] is False
    assert first["data"]["adoption_revision"] == 0
    assert first["data"]["command_store_durable"] is False

    paused = client.post(
        "/api/v1/production/commands/pause-entry",
        json={"request_id": "r-pause", "reason": "test", "expected_revision": 1},
    )
    assert paused.status_code == 200

    second = client.get(COMMAND_STATE).json()
    assert second["data"]["command_revision"] == 2
    assert second["data"]["entries_paused"] is True
    assert store is not None and second["data"]["adoption_revision"] == store.current_revision


def test_command_state_is_unavailable_when_commands_are_not_enabled(tmp_path: Path) -> None:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=False,
    )
    app.state.principal_resolver = lambda request: VIEWER
    body = TestClient(app).get(COMMAND_STATE).json()

    assert body["status"] == "UNAVAILABLE"
    assert body["data"]["command_revision"] is None
    assert body["data"]["entries_paused"] is None
    assert body["data"]["evidence"]["reason"] == "COMMANDS_NOT_ENABLED"


def test_command_state_without_adoption_store_keeps_command_fence(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path, store=None)
    data = client.get(COMMAND_STATE).json()["data"]

    assert data["command_revision"] == 1
    assert data["adoption_revision"] is None


def test_adoption_view_is_unavailable_without_a_store(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path, store=None)
    body = client.get(ADOPTION).json()

    assert body["status"] == "UNAVAILABLE"
    assert body["data"]["evidence"]["reason"] == "ADOPTION_AUTHORITY_UNAVAILABLE"
    assert body["data"]["revision"] is None
    assert body["data"]["pending_proposals"] == []
    assert body["data"]["owned_assets"] == []


def test_adoption_view_lists_pending_proposal_with_its_binding_hash(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    proposal = accepted_proposal(client)

    body = client.get(ADOPTION).json()
    view = body["data"]

    assert body["status"] == "AVAILABLE"
    assert view["revision"] == 0
    assert [p["proposal_id"] for p in view["pending_proposals"]] == [proposal["proposal_id"]]
    pending = view["pending_proposals"][0]
    assert pending["proposal_hash"] == proposal["proposal_hash"]
    assert pending["adopted_assets"][0]["pair"] == "btc_idr"
    assert {a["asset"] for a in pending["unadopted_assets"]} == {"btc"}
    # The hash served by the read model is the one the decide route accepts.
    decided = client.post(
        DECIDE, json=decide_body(proposal, proposal_hash=pending["proposal_hash"])
    )
    assert decided.json()["status"] == "APPLIED"


def test_adoption_view_moves_proposal_out_of_pending_on_approve_and_reject(
    tmp_path: Path,
) -> None:
    client, _ = make_client(tmp_path)
    approved = accepted_proposal(client, request_id="req-p1")
    assert client.post(DECIDE, json=decide_body(approved)).json()["status"] == "APPLIED"

    view = client.get(ADOPTION).json()["data"]
    assert view["revision"] == 1
    assert view["pending_proposals"] == []
    assert [(a["pair"], a["strategy_id"]) for a in view["owned_assets"]] == [("btc_idr", "s1")]
    assert view["latest_adoption_id"]

    rejected = accepted_proposal(client, request_id="req-p2", revision=1)
    client.post(
        DECIDE,
        json=decide_body(
            rejected, request_id="req-d2", decision="REJECT", expected_revision=1
        ),
    )
    assert client.get(ADOPTION).json()["data"]["pending_proposals"] == []


def test_read_models_require_production_read_capability(tmp_path: Path) -> None:
    anonymous, _ = make_client(tmp_path, principal=None)
    assert anonymous.get(COMMAND_STATE).status_code == 403
    assert anonymous.get(ADOPTION).status_code == 403

    (tmp_path / "viewer").mkdir()
    viewer, _ = make_client(tmp_path / "viewer", principal=VIEWER)
    assert viewer.get(COMMAND_STATE).status_code == 200
    assert viewer.get(ADOPTION).status_code == 200


def _without_evidence_clock(view: dict) -> dict:
    return {k: v for k, v in view.items() if k != "evidence"}


def test_read_models_do_not_change_state(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    accepted_proposal(client)
    assert store is not None
    revision = store.current_revision
    before = _without_evidence_clock(client.get(ADOPTION).json()["data"])
    for _ in range(3):
        client.get(COMMAND_STATE)
        client.get(ADOPTION)

    assert _without_evidence_clock(client.get(ADOPTION).json()["data"]) == before
    assert store.current_revision == revision
    assert client.get(COMMAND_STATE).json()["data"]["command_revision"] == 1


def test_command_state_tells_the_caller_whether_it_may_control(tmp_path: Path) -> None:
    operator, _ = make_client(tmp_path)
    assert operator.get(COMMAND_STATE).json()["data"]["can_control"] is True

    (tmp_path / "viewer").mkdir()
    viewer, _ = make_client(tmp_path / "viewer", principal=VIEWER)
    assert viewer.get(COMMAND_STATE).json()["data"]["can_control"] is False


def test_command_state_never_offers_control_when_commands_are_disabled(tmp_path: Path) -> None:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=False,
    )
    app.state.principal_resolver = lambda request: OPERATOR
    assert TestClient(app).get(COMMAND_STATE).json()["data"]["can_control"] is False


def test_command_state_labels_a_local_sandbox_so_controls_are_never_mistaken_for_live(
    tmp_path: Path,
) -> None:
    default_client, _ = make_client(tmp_path)
    assert default_client.get(COMMAND_STATE).json()["data"]["command_scope"] is None

    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=FakeVenue(),
        enable_commands=True,
        command_scope="LOCAL_SANDBOX",
    )
    app.state.principal_resolver = lambda request: OPERATOR
    data = TestClient(app).get(COMMAND_STATE).json()["data"]
    assert data["command_scope"] == "LOCAL_SANDBOX"
    assert data["can_control"] is True


def test_unknown_command_scope_is_rejected_at_composition(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(ValueError, match="COMMAND_SCOPE"):
        create_app(
            production_namespace="production_main",
            production_state_root=tmp_path,
            venue_account_source=FakeVenue(),
            command_scope="STAGING",
        )
