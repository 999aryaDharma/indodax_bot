import sys
import tempfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import uvicorn
from fastapi import Request

# Automatically add src directory to python search path
_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.api.app import create_app  # noqa: E402
from indodax_lab.api.auth import ActorClass, Principal  # noqa: E402
from indodax_lab.api.capabilities import Capability  # noqa: E402
from indodax_lab.control.mode import ExecutionMode  # noqa: E402
from indodax_lab.execution.indodax_readonly import VenueAccountSnapshot, VenueBalance  # noqa: E402
from indodax_lab.web.research_api import (  # noqa: E402
    LeaderboardStore,
    PaperAgentStore,
    ResearchAgent,
    ResearchReadRepository,
    TournamentRankItem,
    create_research_app,
)


class LocalDevAccountProvider:
    authority = "production.indodax.account"

    def get_account_snapshot(self) -> VenueAccountSnapshot:
        return VenueAccountSnapshot(
            server_time=datetime.now(UTC),
            balances={
                "idr": VenueBalance("idr", Decimal("50000000"), Decimal("0")),
                "btc": VenueBalance("btc", Decimal("0.05"), Decimal("0.001")),
                "eth": VenueBalance("eth", Decimal("1.25"), Decimal("0")),
            },
        )


class LocalDevModeStore:
    def get_effective_mode(self) -> ExecutionMode:
        return ExecutionMode.SHADOW

    def get_requested_mode(self) -> ExecutionMode:
        return ExecutionMode.SHADOW

    def verify_journal_integrity(self) -> bool:
        return True

    def get_journal(self) -> tuple[dict[str, str | int], ...]:
        return (
            {
                "sequence": 1,
                "entry_hash": "genesis-hash",
                "timestamp_utc": datetime.now(UTC).isoformat(),
            },
        )


def dev_principal_resolver(_request: Request) -> Principal:
    # Grant local developer full operator & command capabilities
    return Principal(
        subject="local-operator",
        actor_class=ActorClass.OPERATOR,
        capabilities=frozenset(
            {
                Capability.PRODUCTION_READ,
                Capability.PRODUCTION_CONTROL,
                Capability.RESEARCH_READ,
                Capability.RESEARCH_MUTATE,
            }
        ),
    )


def create_local_dev_app():
    temp_dir = Path(tempfile.gettempdir()) / "indodax_local_dev"
    temp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Build Production Control Plane API
    prod_app = create_app(
        production_namespace="production_main",
        production_state_root=temp_dir.resolve(),
        venue_account_source=LocalDevAccountProvider(),
        mode_store=LocalDevModeStore(),
        enable_commands=True,
        principal_resolver=dev_principal_resolver,
    )

    # 2. Build Research Workbench API & Stores
    agent_store = PaperAgentStore(temp_dir / "agents.db")
    leaderboard_store = LeaderboardStore(temp_dir / "leaderboard.db")
    # Seed sample agent & rank item
    agent_store.create_agent(
        ResearchAgent(
            agent_id="agent-c07-demo",
            candidate_id="cand-demo-01",
            candidate_digest="sha256-demo-digest-12345678",
            namespace="research.agent-c07",
            strategy_id="C07",
            pair="btc_idr",
            status="ACTIVE",
            created_at_utc=datetime.now(UTC),
            updated_at_utc=datetime.now(UTC),
        )
    )
    leaderboard_store.record_rankings(
        cohort_id="cohort-q3-2026",
        items=[
            TournamentRankItem(
                rank=1,
                candidate_id="cand-demo-01",
                agent_id="agent-c07-demo",
                score=Decimal("88.4"),
                sharpe_ratio=Decimal("1.85"),
                max_drawdown=Decimal("0.038"),
                win_rate=Decimal("0.62"),
                is_qualified=True,
            )
        ],
        as_of=datetime.now(UTC),
    )
    read_repo = ResearchReadRepository(
        agent_store=agent_store,
        shadow_service=None,
        leaderboard_store=leaderboard_store,
        db_root=temp_dir,
    )
    research_app = create_research_app(read_repo)

    # Include research endpoints on prod_app
    prod_app.include_router(research_app.router)

    return prod_app


if __name__ == "__main__":
    print("Starting local development server on http://127.0.0.1:8000 ...")
    print("Control Plane: http://127.0.0.1:8000/api/v1/production/overview")
    print("Research API:  http://127.0.0.1:8000/research/tournament")
    app = create_local_dev_app()
    uvicorn.run(app, host="127.0.0.1", port=8000)
