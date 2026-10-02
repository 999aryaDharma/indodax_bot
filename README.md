# Indodax systematic trading platform

Two frozen systems (see `docs/production/FROZEN-SYSTEMS.md`): **Production Main** (real-money trading, owns OMS/ledger/risk/reconciliation) and the **Research Workbench** (data, features, backtests, ML/DL, shadow agents, tournaments), isolated from Production state and credentials. `AGENTS.md` is authoritative for workflow, review and safety rules; `docs/sprints/sprint-manifest.json` is the only status authority.

> Status in one line: the libraries are implemented and tested, the research workflow runs end to end on historical data, and the Production console reads a real account read-only. The long-running pieces (live agent runtime, approval flow into the order pipeline) are **not** assembled yet. Evidence: `docs/implementation/FEATURE-AUDIT.md`.

## Layout

| Path | What lives there |
|---|---|
| `src/indodax_lab/` | The package. Domains: `data`, `features`, `labels`, `backtest`, `evaluation`, `models`/`pipelines`, `execution`/`risk`/`control`/`portfolio` (OMS, kill switch, approval, lifecycle), `paper` (shadow agents, live feed), `orchestration`, `operations`, `runtime`/`runtimes`, `api` (FastAPI app, routers, services, contracts), `web` (Research API), `mcp`, `cli` |
| `src/*.py` | **Legacy** flat signal bot (`main.py`, `telegram_bot.py`, …). Do not extend; scheduled for decommission |
| `frontend/` | Unified control-plane dashboard (React 19 + Vite + Kumo). Environment toggle Main / Research |
| `scripts/` | Developer launchers: `dev_stack.py` (one command, three Production modes), `dev_*_server.py`, local demo/live sandbox, research seed. See `scripts/README.md` |
| `tests/` | `unit`, `integration`, `property`, `regression`, `security`, `architecture`, `research`, `fixtures` |
| `configs/` | Versioned inputs: costs, strategies, splits, universe |
| `deploy/` | systemd units and release/backup scripts (two units are known stale, see `tests/architecture/test_deploy_units_reference_real_entry_points.py`) |
| `docs/` | Specs, ADRs, sprints, runbooks, production design. Entry: `docs/README.md`. Superseded material is in `docs/archive/` |
| `models/artifacts/`, `results/` | Trained-model and research-result artifacts (tracked outputs; not source) |
| `lab-data*/`, `logs/`, `.local-app/` | Local data and runtime state, git-ignored |
| `web/` | Older Research UI stub, superseded by `frontend/` |
| `.agents/`, `.impeccable/`, `.superpowers/` | Collaboration rules and design/agent tooling |
| `dashboard.pen`, `DESIGN.md`, `design-prototype/` | Design reference (read-only; owner-managed) |

## Run it locally

Use the project interpreter (`C:/Users/User/miniconda3/envs/ML/python.exe`, Python 3.12; CI targets 3.11).

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_stack.py --production demo   # fake sources
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_stack.py --production live   # real read-only account, sandbox controls
```

Open `http://127.0.0.1:5177`. Details, ports and what each mode shows: `docs/implementation/LOCAL-RUN.md`.

## Quality gates

```bash
python -m pytest -q
ruff check src tests --select=E9,F63,F7,F82      # CI fatal static check
cd frontend && npm run typecheck && npm test && npm run build
```

## Hard rules

Never touch live keys, live orders, ledger or runtime databases in tests; ledger math uses `Decimal`; raw data is immutable; UTC availability timestamps; no backfill leakage; never unpickle external data; Research never receives Production authority. Unavailable data is shown as `UNAVAILABLE`, never invented.
