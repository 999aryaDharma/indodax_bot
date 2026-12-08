"""Tournament arenas: leaderboards are per pair, and never mix incomparable runs."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from indodax_lab.web.research_api import ResearchReadRepository, create_research_app

DATASET_A = {"kind": "dataset", "id": "ds-a", "version": "v1", "sha256": "a" * 64}
DATASET_B = {"kind": "dataset", "id": "ds-b", "version": "v1", "sha256": "b" * 64}


def experiment(
    ident: str, pairs: list[str], dataset=DATASET_A, status="SUCCESS", capital="1000000"
):
    return {
        "id": ident,
        "experiment_id": ident,
        "status": status,
        "manifest": {
            "name": f"run {ident}",
            "pairs": pairs,
            "capital": capital,
            "dataset_ref": dataset,
        },
        "result": {"artifact_sha256": "c" * 64} if status == "SUCCESS" else None,
    }


def report(pnls: list[str], *, open_remnants: int = 0) -> dict[str, Any]:
    closed = [
        {"pair": "btc_idr", "qty": "1", "buy_price": "1", "sell_price": "2", "realized_pnl": p}
        for p in pnls
    ]
    wins = sum(Decimal(p) > 0 for p in pnls)
    return {
        "experiment_id": "x",
        "fills": [],
        "closed_trades": closed,
        "open_orders": [{"pair": "btc_idr"}] * open_remnants,
        "fee_status": "FEES_UNKNOWN",
        "fee_reason": "no fee schedule bound to trial",
        "win_rate": str(Decimal(wins) / Decimal(len(pnls))) if pnls else None,
        "win_rate_status": "AVAILABLE" if pnls else "UNAVAILABLE",
        "win_rate_reason": "",
    }


class FakeExperiments:
    def __init__(self, rows, reports) -> None:
        self.rows, self.reports = rows, reports

    def list(self, limit: int = 50, cursor: str | None = None):
        ordered = sorted(self.rows, key=lambda r: r["id"])
        return ordered, None, len(ordered)

    def get(self, experiment_id: str):
        return next((r for r in self.rows if r["id"] == experiment_id), None)

    def trade_report(self, experiment_id: str) -> dict[str, Any]:
        if experiment_id not in self.reports:
            raise RuntimeError("artifact unreadable")
        return self.reports[experiment_id]


class FakeTournament:
    def __init__(self, cohorts, boards) -> None:
        self.cohorts, self.boards = cohorts, boards

    def list_cohorts(self, limit: int = 50, cursor: str | None = None):
        return self.cohorts, None, len(self.cohorts)

    def leaderboard(self, cohort_id: str, as_of=None) -> dict[str, Any]:
        return self.boards[cohort_id]


def cohort(ident: str, pair: str | None, agents=("a1", "a2")) -> dict[str, Any]:
    return {
        "id": ident,
        "cohort_id": ident,
        "agent_ids": list(agents),
        "manifest": {"cohort_id": ident, "pair": pair, "initial_virtual_cash": "500000"},
    }


def board(*agents: str) -> dict[str, Any]:
    return {
        "entries": [
            {"rank": i + 1, "agent_id": a, "candidate_id": f"c-{a}", "net_return": {"value": "1"}}
            for i, a in enumerate(agents)
        ],
        "excluded_entries": [],
        "comparability_reasons": [],
    }


def client(experiments=None, tournament=None, fee_resolver=None) -> TestClient:
    app = create_research_app(
        ResearchReadRepository(),
        experiment_adapter=experiments,
        tournament_adapter=tournament,
        fee_resolver=fee_resolver,
    )
    return TestClient(app)


def arenas(api: TestClient) -> dict[str, Any]:
    response = api.get("/research/arenas")
    assert response.status_code == 200, response.text
    return response.json()["data"]


# ---- experiment arena ---------------------------------------------------------------------


def test_experiments_are_ranked_per_pair_by_return_on_capital() -> None:
    rows = [
        experiment("e1", ["btc_idr"]),
        experiment("e2", ["btc_idr"]),
        experiment("e3", ["eth_idr"]),
    ]
    reports = {"e1": report(["10000", "-2000"]), "e2": report(["50000"]), "e3": report(["-1000"])}
    data = arenas(client(FakeExperiments(rows, reports)))["experiment"]

    assert data["status"] == "AVAILABLE"
    boards = {b["pair"]: b for b in data["boards"]}
    assert set(boards) == {"btc_idr", "eth_idr"}
    btc = boards["btc_idr"]["entries"]
    assert [e["experiment_id"] for e in btc] == ["e2", "e1"]
    assert [e["rank"] for e in btc] == [1, 2]
    assert Decimal(btc[0]["realized_pnl"]) == Decimal("50000")
    assert Decimal(btc[0]["return_pct"]) == Decimal("5")
    assert btc[1]["closed_trades"] == 2 and Decimal(btc[1]["win_rate"]) == Decimal("0.5")


def test_runs_on_different_datasets_never_share_a_board() -> None:
    rows = [experiment("e1", ["btc_idr"]), experiment("e2", ["btc_idr"], dataset=DATASET_B)]
    reports = {"e1": report(["1"]), "e2": report(["2"])}
    boards = arenas(client(FakeExperiments(rows, reports)))["experiment"]["boards"]

    assert len(boards) == 2
    assert {b["dataset_ref"]["id"] for b in boards} == {"ds-a", "ds-b"}
    assert all(len(b["entries"]) == 1 for b in boards)


def test_multi_pair_runs_are_excluded_with_a_reason_not_split_or_guessed() -> None:
    rows = [experiment("e1", ["btc_idr", "eth_idr"]), experiment("e2", ["btc_idr"])]
    reports = {"e1": report(["1"]), "e2": report(["1"])}
    data = arenas(client(FakeExperiments(rows, reports)))["experiment"]

    assert [e["experiment_id"] for e in data["excluded"]] == ["e1"]
    assert data["excluded"][0]["reason"] == "MULTI_PAIR_NOT_COMPARABLE"
    assert [e["experiment_id"] for b in data["boards"] for e in b["entries"]] == ["e2"]


def test_unfinished_experiments_never_enter_the_arena() -> None:
    rows = [experiment("e1", ["btc_idr"]), experiment("e2", ["btc_idr"], status="RUNNING")]
    data = arenas(client(FakeExperiments(rows, {"e1": report(["1"])})))["experiment"]
    assert [e["experiment_id"] for b in data["boards"] for e in b["entries"]] == ["e1"]


def test_an_unreadable_result_is_excluded_instead_of_ranked_as_zero() -> None:
    rows = [experiment("e1", ["btc_idr"]), experiment("e2", ["btc_idr"])]
    data = arenas(client(FakeExperiments(rows, {"e1": report(["1"])})))["experiment"]
    assert [e["experiment_id"] for e in data["excluded"]] == ["e2"]
    assert data["excluded"][0]["reason"] == "RESULT_UNREADABLE"


def test_fees_are_reported_as_unknown_and_pnl_is_labelled_gross() -> None:
    rows = [experiment("e1", ["btc_idr"])]
    data = arenas(client(FakeExperiments(rows, {"e1": report(["1"])})))["experiment"]
    assert data["fee_status"] == "FEES_UNKNOWN"
    assert "gross" in data["notice"].lower()
    assert "not" in data["notice"].lower() and "promotion" in data["notice"].lower()


def test_with_known_taker_rates_runs_are_ranked_net_of_fees() -> None:
    """A run that churns can lead on gross PnL and still lose after paying the venue."""
    churn = [
        {"pair": "btc_idr", "qty": "1", "buy_price": "100000", "sell_price": "100600",
         "realized_pnl": "600"}
    ] * 10  # gross 6000, fees 10 x (100 + 503) = 6030
    steady = [
        {"pair": "btc_idr", "qty": "1", "buy_price": "100000", "sell_price": "105000",
         "realized_pnl": "5000"}
    ]  # gross 5000, fees 100 + 525 = 625
    rows = [experiment("churn", ["btc_idr"]), experiment("steady", ["btc_idr"])]
    reports = {"churn": {**report([]), "closed_trades": churn},
               "steady": {**report([]), "closed_trades": steady}}
    rates = {"buy_rate": "0.001", "sell_rate": "0.005", "schedule_id": "s"}
    data = arenas(client(FakeExperiments(rows, reports), fee_resolver=lambda: rates))["experiment"]
    entries = data["boards"][0]["entries"]
    assert [e["experiment_id"] for e in entries] == ["steady", "churn"]
    assert Decimal(entries[1]["net_pnl"]) == Decimal("-30")
    assert data["fee_status"] == "ESTIMATED_TAKER:s"


def test_a_run_with_no_closed_trades_is_listed_with_zero_and_no_win_rate() -> None:
    rows = [experiment("e1", ["btc_idr"])]
    [entry] = arenas(client(FakeExperiments(rows, {"e1": report([], open_remnants=1)})))[
        "experiment"
    ]["boards"][0]["entries"]
    assert Decimal(entry["realized_pnl"]) == 0 and entry["win_rate"] is None
    assert entry["closed_trades"] == 0 and entry["open_remnants"] == 1


# ---- shadow arena -------------------------------------------------------------------------


def test_shadow_cohorts_are_grouped_by_pair_with_their_leaderboards() -> None:
    tournament = FakeTournament(
        [cohort("c-btc", "btc_idr"), cohort("c-eth", "eth_idr"), cohort("c-mix", None)],
        {"c-btc": board("a1", "a2"), "c-eth": board("a3"), "c-mix": board("a4")},
    )
    data = arenas(client(tournament=tournament))["shadow"]

    assert data["status"] == "AVAILABLE"
    pairs = {p["pair"]: p for p in data["pairs"]}
    assert set(pairs) == {"btc_idr", "eth_idr"}
    [btc_cohort] = pairs["btc_idr"]["cohorts"]
    assert btc_cohort["cohort_id"] == "c-btc"
    assert [e["agent_id"] for e in btc_cohort["entries"]] == ["a1", "a2"]
    assert [c["cohort_id"] for c in data["unpaired"]] == ["c-mix"]
    assert "per-pair" in data["unpaired"][0]["reason"].lower()


def test_a_cohort_whose_leaderboard_fails_is_reported_not_dropped() -> None:
    tournament = FakeTournament([cohort("c-btc", "btc_idr")], {})
    data = arenas(client(tournament=tournament))["shadow"]
    [row] = data["pairs"][0]["cohorts"]
    assert row["status"] == "UNAVAILABLE" and row["entries"] == []


# ---- availability -------------------------------------------------------------------------


def test_each_arena_reports_unavailable_independently() -> None:
    rows = [experiment("e1", ["btc_idr"])]
    data = arenas(client(experiments=FakeExperiments(rows, {"e1": report(["1"])})))
    assert data["experiment"]["status"] == "AVAILABLE"
    assert data["shadow"]["status"] == "UNAVAILABLE"
    assert data["shadow"]["reason"] == "TOURNAMENT_SOURCE_UNAVAILABLE"

    data = arenas(client(tournament=FakeTournament([], {})))
    assert data["experiment"]["status"] == "UNAVAILABLE"
    assert data["experiment"]["reason"] == "EXPERIMENT_SOURCE_UNAVAILABLE"
