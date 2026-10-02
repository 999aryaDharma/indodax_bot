"""Guarded adoption propose/decide command routes (API-04 adoption slice).

Fake venue/account only; temporary SQLite. No network, keys or runtime databases.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from adoption_support import (
    DECIDE,
    OPERATOR,
    PROPOSE,
    VIEWER,
    FakeVenue,
    VenueWithoutOpenOrders,
    accepted_proposal,
    decide_body,
    make_client,
    open_order,
    propose_body,
)
from fastapi.testclient import TestClient

from indodax_lab.api.app import create_app
from indodax_lab.execution.indodax_readonly import VenueBalance
from indodax_lab.portfolio.adoption import AdoptionStore


def test_propose_persists_hash_bound_proposal(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "ACCEPTED"
    assert receipt["command_type"] == "adoption/propose"
    assert receipt["effective_revision"] == 0
    assert receipt["audit_event_id"]
    data = receipt["data"]
    assert len(data["proposal_hash"]) == 64
    assert data["snapshot_revision"] == 0
    assert data["status"] == "PROPOSED"
    assert store is not None and store.get_proposal(data["proposal_id"]) is not None


def test_propose_reports_unadopted_remainder_without_inventing_marks(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    data = accepted_proposal(client)

    unadopted = {a["asset"]: a for a in data["unadopted_assets"]}
    assert Decimal(unadopted["btc"]["total_qty"]) == Decimal("0.04")


def test_viewer_cannot_propose_or_decide(tmp_path: Path) -> None:
    client, store = make_client(tmp_path, principal=VIEWER)

    assert client.post(PROPOSE, json=propose_body()).status_code == 403
    assert client.post(DECIDE, json={
        "request_id": "r", "reason": "x", "expected_revision": 0,
        "proposal_id": "p", "decision": "APPROVE", "proposal_hash": "h",
    }).status_code == 403
    assert store is not None and store.current_revision == 0


def test_propose_blocks_without_adoption_authority(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path, store=None)
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert "ADOPTION_AUTHORITY_UNAVAILABLE" in receipt["validation_issues"]


def test_propose_blocks_without_venue_account_authority(tmp_path: Path) -> None:
    app = create_app(
        production_namespace="production_main",
        production_state_root=tmp_path,
        venue_account_source=None,
        enable_commands=True,
        adoption_store=AdoptionStore(tmp_path / "adoption.db"),
    )
    app.state.principal_resolver = lambda request: OPERATOR
    receipt = TestClient(app).post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert "VENUE_ACCOUNT_AUTHORITY_UNAVAILABLE" in receipt["validation_issues"]


def test_propose_fails_closed_when_open_orders_cannot_be_read(tmp_path: Path) -> None:
    client, store = make_client(tmp_path, venue=VenueWithoutOpenOrders())
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert "VENUE_OPEN_ORDERS_AUTHORITY_UNAVAILABLE" in receipt["validation_issues"]
    assert store is not None and store.get_proposal(receipt["data"]["proposal_id"]) is None \
        if receipt.get("data") else True


def test_propose_blocks_on_open_order_for_assigned_pair(tmp_path: Path) -> None:
    venue = FakeVenue(open_orders={"btc_idr": (open_order(),)})
    client, _ = make_client(tmp_path, venue=venue)
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert any(i.startswith("UNRESOLVED_EXISTING_ORDERS") for i in receipt["validation_issues"])
    assert "btc_idr" in venue.queried_pairs


def test_propose_blocks_on_hidden_open_order_signalled_by_balance_hold(tmp_path: Path) -> None:
    # Held ETH implies an open ETH order even though ETH is not assigned.
    venue = FakeVenue(
        balances={
            "idr": VenueBalance("idr", Decimal("1000000"), Decimal("0")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
            "eth": VenueBalance("eth", Decimal("0"), Decimal("1")),
        },
        open_orders={"eth_idr": (open_order("eth_idr"),)},
    )
    client, _ = make_client(tmp_path, venue=venue)
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert "eth_idr" in venue.queried_pairs


def test_propose_blocks_on_quote_hold_that_cannot_be_attributed(tmp_path: Path) -> None:
    venue = FakeVenue(
        balances={
            "idr": VenueBalance("idr", Decimal("900000"), Decimal("100000")),
            "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0")),
        }
    )
    client, _ = make_client(tmp_path, venue=venue)
    receipt = client.post(PROPOSE, json=propose_body()).json()

    assert receipt["status"] == "BLOCKED"
    assert any(i.startswith("UNRESOLVED_EXISTING_ORDERS") for i in receipt["validation_issues"])


def test_propose_blocks_insufficient_balance_and_missing_mark(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    too_much = propose_body(request_id="r-a")
    too_much["assignments"][0]["quantity"] = "5"
    assert client.post(PROPOSE, json=too_much).json()["validation_issues"][0].startswith(
        "INSUFFICIENT_AVAILABLE_BALANCE"
    )
    no_mark = client.post(PROPOSE, json=propose_body(request_id="r-b", mark_prices={})).json()
    assert no_mark["status"] == "BLOCKED"
    assert no_mark["validation_issues"][0].startswith("MISSING_MARK_PRICE")


def test_propose_rejects_malformed_assignment_without_leaking_internals(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    body = propose_body()
    body["assignments"] = [{"pair": "btc_idr", "bogus": 1}]
    receipt = client.post(PROPOSE, json=body).json()

    assert receipt["status"] == "BLOCKED"
    assert receipt["validation_issues"] == ["INVALID_ASSIGNMENT"]


def test_propose_stale_revision_is_409_and_writes_nothing(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    response = client.post(PROPOSE, json=propose_body(revision=7))

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_REVISION"
    assert store is not None and store.current_revision == 0


def test_propose_is_idempotent_and_rejects_conflicting_replay(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    first = client.post(PROPOSE, json=propose_body()).json()
    again = client.post(PROPOSE, json=propose_body()).json()
    assert again["data"]["proposal_id"] == first["data"]["proposal_id"]

    conflict = client.post(PROPOSE, json=propose_body(reason="different reason"))
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "CONFLICTING_IDEMPOTENCY_PAYLOAD"


def test_approve_commits_ownership_and_bumps_revision(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    proposal = accepted_proposal(client)

    receipt = client.post(DECIDE, json=decide_body(proposal)).json()

    assert receipt["status"] == "APPLIED"
    assert receipt["effective_revision"] == 1
    assert receipt["data"]["adoption_id"]
    assert store is not None
    assert store.current_revision == 1
    assert store.get_pair_owner("btc_idr") == "s1"
    assert store.get_proposal(proposal["proposal_id"]).status == "APPROVED"


def test_approve_requires_exact_proposal_hash(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    proposal = accepted_proposal(client)

    missing = client.post(DECIDE, json=decide_body(proposal, proposal_hash=None))
    assert missing.status_code == 409
    assert missing.json()["detail"]["code"] == "PROPOSAL_HASH_REQUIRED"

    wrong = client.post(DECIDE, json=decide_body(proposal, request_id="r2", proposal_hash="0" * 64))
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["code"] == "PROPOSAL_MUTATED"
    assert store is not None
    assert store.current_revision == 0 and store.get_pair_owner("btc_idr") is None


def test_approve_unknown_proposal_is_404(tmp_path: Path) -> None:
    client, _ = make_client(tmp_path)
    response = client.post(DECIDE, json={
        "request_id": "r", "reason": "x", "expected_revision": 0,
        "proposal_id": "prop-missing", "decision": "APPROVE", "proposal_hash": "h",
    })
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PROPOSAL_NOT_FOUND"


def test_approve_stale_revision_after_another_adoption(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    first = accepted_proposal(client, request_id="req-p1")
    second = accepted_proposal(client, request_id="req-p2")
    assert client.post(DECIDE, json=decide_body(first)).json()["status"] == "APPLIED"

    stale = client.post(DECIDE, json=decide_body(second, request_id="req-d2"))

    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "STALE_REVISION"
    assert store is not None and store.current_revision == 1


def test_approve_blocks_when_account_changed_since_proposal(tmp_path: Path) -> None:
    venue = FakeVenue()
    client, store = make_client(tmp_path, venue=venue)
    proposal = accepted_proposal(client)
    venue.balances["btc"] = VenueBalance("btc", Decimal("0.001"), Decimal("0"))

    receipt = client.post(DECIDE, json=decide_body(proposal)).json()

    assert receipt["status"] == "BLOCKED"
    assert receipt["validation_issues"][0].startswith("INSUFFICIENT_AVAILABLE_BALANCE")
    assert store is not None
    assert store.current_revision == 0 and store.get_pair_owner("btc_idr") is None


def test_approve_blocks_when_open_order_appeared_since_proposal(tmp_path: Path) -> None:
    venue = FakeVenue()
    client, store = make_client(tmp_path, venue=venue)
    proposal = accepted_proposal(client)
    venue.open_orders["btc_idr"] = (open_order(),)

    receipt = client.post(DECIDE, json=decide_body(proposal)).json()

    assert receipt["status"] == "BLOCKED"
    assert any(i.startswith("UNRESOLVED_EXISTING_ORDERS") for i in receipt["validation_issues"])
    assert store is not None and store.get_pair_owner("btc_idr") is None


def test_approve_release_ref_must_match_verified_release(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    proposal = accepted_proposal(client)

    bad = client.post(DECIDE, json=decide_body(proposal, release_ref="rel-other")).json()
    assert bad["status"] == "BLOCKED"
    assert "RELEASE_AUTHORITY_UNAVAILABLE" in bad["validation_issues"]
    assert store is not None and store.current_revision == 0

    good = client.post(
        DECIDE, json=decide_body(proposal, request_id="req-d2", release_ref="rel-prod-v1")
    ).json()
    assert good["status"] == "APPLIED"


def test_reject_marks_proposal_without_touching_ownership_or_revision(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    proposal = accepted_proposal(client)

    receipt = client.post(DECIDE, json=decide_body(proposal, decision="REJECT")).json()

    assert receipt["status"] == "REJECTED"
    assert store is not None
    assert store.current_revision == 0 and store.get_pair_owner("btc_idr") is None
    stored = store.get_proposal(proposal["proposal_id"])
    assert stored.status == "REJECTED" and stored.rejection_reason

    after = client.post(DECIDE, json=decide_body(proposal, request_id="req-d2")).json()
    assert after["status"] == "BLOCKED"
    assert "PROPOSAL_NOT_PENDING" in after["validation_issues"]


def test_decide_is_idempotent(tmp_path: Path) -> None:
    client, store = make_client(tmp_path)
    proposal = accepted_proposal(client)
    body = decide_body(proposal)

    first = client.post(DECIDE, json=body).json()
    again = client.post(DECIDE, json=body).json()

    assert again["data"]["adoption_id"] == first["data"]["adoption_id"]
    assert store is not None and store.current_revision == 1


@pytest.mark.parametrize("age", [timedelta(seconds=0)])
def test_receipts_use_utc_timestamps(tmp_path: Path, age: timedelta) -> None:
    client, _ = make_client(tmp_path)
    receipt = client.post(PROPOSE, json=propose_body()).json()
    created = datetime.fromisoformat(receipt["created_at_utc"].replace("Z", "+00:00"))
    assert created.utcoffset() == timedelta(0)
    assert abs((datetime.now(UTC) - created) - age) < timedelta(minutes=1)
