# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

`AGENTS.md` (shared with Codex/Antigravity) is authoritative for workflow, review/severity policy and safety rules; read it first. Key points are summarized here, not duplicated.

## What this is

Indodax systematic trading platform ("Indodax Research Lab"), two frozen systems (see `docs/production/FROZEN-SYSTEMS.md`):

- **Production Main** — live real-money trading on ASUS, reads the real Indodax account. Owns OMS, ledger, risk, reconciliation.
- **Research Workbench** — data, features, backtests, ML/DL (training on Lenovo), shadow agents, tournaments. Must stay isolated from Production state/credentials.

Hard rules: never touch live keys, live orders/ledger or runtime databases (use temp DB/data in tests); control-plane API/UI work is read-only unless a task explicitly scopes guarded controls; ledger math uses `Decimal`; raw data is immutable; UTC availability timestamps; no bfill; never unpickle external data.

Docs are largely in Indonesian/English mix. Entry points: `docs/README.md`, `docs/implementation/README.md`. **`docs/sprints/sprint-manifest.json` is the only status/DAG authority** — a sprint file's own text does not decide whether it is DONE/READY. Validate planning docs with `python docs/quality/validate_planning.py`.

## Commands

Python 3.11 target (CI), Windows dev box. Install: `pip install -r requirements-dev.txt -r requirements-research.txt` (+ CPU torch for DL tests; `requirements-dl.txt`, `requirements-production-api.txt` exist for specific runtimes).

```bash
python -m pytest -q                                   # full suite (pythonpath=src, strict markers)
python -m pytest tests/unit/lab/risk/test_x.py::test_name   # single test
python -m pytest -m no_network                        # tests that forbid HTTP
python -m compileall -q src
ruff check src tests --select=E9,F63,F7,F82          # CI fatal static check (whole repo)
ruff check src/indodax_lab/execution                  # strict lint — CI enforces full ruff on execution, control, risk, verification, paper/shadow_store, cli/{kill_switch,reconcile,approval} and their tests
```

Prefix with `rtk` where a wrapper exists (e.g. `rtk pytest`, `rtk git`) per global instructions.

Frontend (`frontend/`, React 19 + Vite + vitest, Kumo UI):
```bash
cd frontend && npm run dev        # port 5175
npm run typecheck | npm test | npm run build
npx vitest run path/to/file.test.tsx   # single test
```

Local dev servers (read-only/preview, in `scripts/`): `dev_server.py` (Production API preview, port 8001), `dev_research_server.py` (Research API, 8101), `dev_system_server.py` (System API, 8102). The Vite proxy routes `/api/v1/research`, `/api/v1/system`, `/api/v1` to these; ports are env-configurable (`PRODUCTION_API_PORT`, `RESEARCH_API_PORT`, `SYSTEM_API_PORT`) and must be distinct.

Prefer the one-command launcher `scripts/dev_stack.py --production {preview|demo|live}` (ports 8120/8121/8122/5177; `live` = real read-only Indodax account + local sandbox controls, see `docs/implementation/LOCAL-RUN.md`). The UI has an Environment toggle (Main | Research); Production Main has Live Agents, Approvals (dashboard + dedicated Telegram bot via `INDODAX_APPROVAL_BOT_TOKEN`/`INDODAX_APPROVAL_CHAT_IDS`, never the legacy `TELEGRAM_*`), Indodax health and a gated kill-switch reset. The read-only production entry point is `python -m indodax_lab.runtimes.production.control_plane` (env: `PRODUCTION_NAMESPACE=production`, `PRODUCTION_STATE_ROOT`, `PRODUCTION_OPERATOR_ALLOWLIST`, `INDODAX_VIEW_API_KEY`/`INDODAX_VIEW_SECRET_KEY`, `PRODUCTION_API_PORT`; refuses trading keys). Python in this repo's Windows env: `C:/Users/User/miniconda3/envs/ML/python.exe` (3.12; CI is 3.11).

`run_shadow_bot.py` is the CLI for the live shadow paper engine (`--scan`, `--watch`, `--status`, `--reset`).

## Architecture

- `src/indodax_lab/` — the current package; everything new goes here. Subpackages by domain: `data` (market stream, bars, parquet store, dataset registry, quality), `features`, `labels`, `backtest` (engine, ledger, costs, risk, metrics), `evaluation`, `models`/`pipelines` (registries, experiment service, candidates, lifecycle, promotion), `execution`/`risk`/`control`/`portfolio` (OMS, kill switch, approval, authority/mode), `paper` (shadow engine/store), `orchestration` (durable leased jobs, resource-aware admission, research DAG), `operations` (backup/restore/recovery/service lifecycle), `runtime`/`runtimes` (shared market runtime, candidate kernel/exits/regime), `api` (FastAPI app, auth principals + `Capability` gating, routers/services/contracts), `mcp` (QuantOps read/mutation tools), `cli` (entry-point scripts), `security`, `verification`, `contracts`.
- Top-level `src/*.py` (`main.py`, `signal_logic.py`, `paper_trader.py`, `telegram_bot.py`, `indodax_api.py`, …) are the **legacy** flat bot. They're excluded from ruff in `pyproject.toml`; don't extend them.
- API layering: `api/app.py` (`create_app` with injectable principal resolver) → `routers/` → `services/` → `contracts/` (shared envelope/error/provenance models). Production endpoints must surface provenance/freshness and report unknown/unavailable instead of fabricating values.
- `frontend/` is the unified control-plane dashboard (`dashboard.pen` is a read-only design reference; use the Impeccable skill for UI work). `web/` is an older stub.
- `configs/` holds versioned YAML-ish inputs (costs, strategies, splits, universe…); `deploy/` has systemd units and release/backup scripts; `lab-data*/`, `models/`, `results/`, `logs/` are data/artifact dirs, not source.
- Tests live in `tests/{unit,integration,property,regression,security,architecture,research,fixtures}`; architecture tests guard layering/boundaries.

## Workflow notes (from AGENTS.md)

- One READY sprint → one owner → isolated worktree (`.worktrees/`) → independent reviewer; owners can't self-approve. Handoffs go in `docs/sprints/handoffs/<ID>-HANDOFF.md`.
- Tests first for behavior changes (targeted RED → GREEN); use risk-based gating (focused → subsystem → full repo gate for shared schemas/ledger/risk/OMS/migrations).
- Stage explicit owned paths only; don't merge/push/deploy without authorization. Many sprint docs under `docs/sprints/` may show as modified in the working tree — leave unrelated changes alone.
