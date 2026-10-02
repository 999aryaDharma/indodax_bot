# scripts/

Developer launchers. Nothing under `src/` may import from here (guarded by a test).

| File | Purpose |
|---|---|
| `dev_stack.py` | One command: Production (8120), Research (8121), System (8122) and the UI (5177) on matching ports. `--production {preview,demo,live}` |
| `dev_server.py` | Production API: read-only preview, `--demo` (fake sources) or `--live` (real read-only account + local sandbox controls) |
| `local_demo_production.py` | Fake Production sources and ready agents/proposals for `--demo` |
| `local_live_production.py` | Real read-only account adapter, sandbox command store, sandbox signal injection, optional Telegram approvals |
| `dev_research_server.py` | Research API over a durable local root; `--seed` fills it with sample data |
| `seed_local_research.py` | Deterministic sample Research data (strategies, dataset, pipelines, experiments, candidate, agent, cohort) |
| `dev_system_server.py` | GET-only local System diagnostics |
| `research/` | One-off research measurement scripts |

The real long-running entry points live in the package, not here: `python -m indodax_lab.runtimes.production.control_plane` (read-only Production API), `python -m indodax_lab.cli.shadow … run` (live shadow feed), `python -m indodax_lab.cli.collect_market_stream` (public market collector).
