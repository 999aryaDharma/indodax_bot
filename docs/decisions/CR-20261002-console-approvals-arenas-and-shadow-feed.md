# CR: console approvals, per-pair arenas, venue health, kill-switch reset and live shadow feed

Status: **implemented on `dev`, admission pending independent review.** AGENTS.md requires a CR for new capabilities and independent review before they count as done. This record exists so that review has a defined scope; it does not approve itself.

## Authority

Owner direction in session (2026-10-02): two apps behind an environment toggle; Main lists agents per pair and gets order approvals from the dashboard and Telegram; Research has shadow agents with virtual wallets, experiments with results, and per-pair tournaments; test locally against the live account before any deploy. The frozen boundary is unchanged: Research never receives Production authority, Production API/UI work grants no order authority, and nothing here places a real order.

## Capabilities introduced

| Capability | Where | Authority and limits |
|---|---|---|
| `TradePlan` on approval proposals; approvals read + `approvals/decide` | `control/approval.py`, `api/routers/production*.py` | Needs `production.control`. Decision is bound to a hash of order+plan+expiry; first decision wins; kill switch engaged or entries paused block approvals (never rejections); intent is audited before acting, refusals are audited, revision fence enforced |
| Telegram approval bridge | `control/approval_telegram.py` | Dedicated bot only (`INDODAX_APPROVAL_*`), user+chat allow-lists fail closed, same store as the dashboard, token redacted, dedupe persisted. Not composed into any Production process yet |
| Proposal emitter | `control/proposal_emitter.py` | Entries with a stop only; exits and stop-less entries are skipped and reported; dedupe from the store |
| Kill-switch reset | `POST /production/commands/kill-switch/reset` | Fresh healthy reconciliation, zero UNKNOWN orders, verified mode journal and risk state, single-use token, never resumes; intent audited first |
| Venue health | `GET /production/venue-health`, `api/services/venue_health.py` | Observations by this process only, no probing, errors keep the exception type only, permission scope UNAVAILABLE |
| Agents read model | `GET /production/agents` | Read-only; exposes whatever the registry reports (see ADR-011 draft) |
| Per-pair arenas | `GET /research/arenas`, `web/research_arenas.py` | Read-only. Experiments share a board only on the same single pair and dataset; PnL is gross (fees unbound) and never a promotion decision |
| Live shadow feed | `paper/live_feed.py`, `cli.shadow run` | Public closed candles only; bounded runs; durable cursor; no credentials, no orders |
| Candidate behavior composition | `paper/research_composition.py` | Agent behavior resolved from its candidate; any missing link halts the agent (`AGENT_BEHAVIOR_UNRESOLVED`) |
| Read-only Production composition additions | `runtimes/production/control_plane.py`, `read_sources.py` | Execution store and mode journal opened read-only, sentinel-based kill switch, trading keys refused |
| Local stack | `scripts/dev_stack.py` and sandbox modes | Local only; sandbox signal injection is not importable from `src/` (guarded by a test) |

## Exclusions (unchanged, still required)

Real-order execution from approvals, the Production agent runtime, durable command store and audit, qualification gates G0–G7 (90 days forward and 100 closed trades with clean operations), promotion to Production, and any deploy. A DONE claim for any of these needs its own sprint.

## Evidence

Backend 2522 passed / 6 skipped, frontend 305 passed, `tsc` and build clean, 32-route smoke against a live read-only stack, a fresh-context review whose findings are recorded in `docs/sprints/handoffs/PROD-FE-BE-INTEGRATION-HANDOFF.md` (fixed or listed). That review was spawned from the same session and is **not** the independent review AGENTS.md requires.

## Required before admission

1. Independent reviewer (not the implementer, not this session) over the table above, starting with approvals/decide, kill-switch/reset, the Telegram bridge and the read-only composition.
2. Manifest repair for APP-12/13 and admission of this CR into the manifest and planning graph (`validate_planning.py` currently reports 44 older diagnostics).
3. Owner decisions listed in `docs/implementation/PRODUCTION-READINESS.md`.
