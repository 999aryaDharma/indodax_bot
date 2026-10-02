# Production backend↔frontend integration handoff

Status: **IMPLEMENTED, NOT REVIEWED.** No independent review, no manifest change, no commit, no push, no deploy. Not a registered sprint: it closes gaps found by an integration audit of API-04/UI-03/APP-10 evidence. The coordinator decides sprint admission and owns the manifest.

Base: `46bd7d4` on `dev`, working tree uncommitted. No live keys, runtime databases, account sources or network were used; every test uses fakes and temp SQLite.

## What the audit found

| # | Finding | Evidence |
|---|---|---|
| 1 | `OperationsPage` passed `currentRevision={1}` and defaulted `role="operator"`; every UI command used a constant fence and assumed operator rights | `pages.tsx` before |
| 2 | Frontend client called `/adoption/propose` and `/adoption/decide`; backend had no such routes (contracts and `adoption_store` existed unused) | route list |
| 3 | `GuardedCommandPanel` fabricated "ACTIVE ENFORCED", "dual approval", `prop-active`, `strat-candidate-1`, constant reasons, no `policy_draft` | `commands.tsx` before |
| 4 | `propose_allocation` hard-coded `adjusted_peak_equity = 1,250,000` and derived floor/distance from it | `production_commands.py` before |
| 5 | `AdoptionStore.get_proposal` read the JSON blob status, so approved proposals still read `PROPOSED` | RED test |
| 6 | No Fills page although `/fills` and `/fills/page` exist | nav, client |
| 7 | `approve_adoption` does not check the proposal revision or re-read the account | code |
| 8 | Hooks were called after a conditional `return` in the panel | code |

## What changed

Backend (`src/indodax_lab`)
- `api/routers/production_commands.py`: `POST /adoption/propose` and `/adoption/decide`. Fail-closed on missing adoption store, venue authority or open-order reader (`BLOCKED` receipts with codes). Propose reads the account, queries open orders for assigned pairs and any pair implied by a held balance, and blocks on unattributable held quote funds. Decide enforces: proposal exists (404), proposal and store revision match (409), status still `PROPOSED`, `proposal_hash` required for approval and exact (409), optional `release_ref` equals the verified release, and the account and open orders are re-read at approval. Idempotent per `request_id`; audited. `propose_allocation` defaults no longer fabricate equity values (`null` plus `valuation_authority: UNAVAILABLE`, allowance labelled `PRODUCT_DEFAULT` or `ACTIVE_RISK_PERIOD`).
- `api/routers/production.py`: `GET /command-state` (command revision, entries paused, adoption revision, `command_store_durable`, `can_control` for the caller only) and `GET /adoption` (revision, owned assets, pending proposals with their binding hash).
- `portfolio/adoption.py`: `proposal_binding_hash`, `list_proposals`, `latest_adoption_record`, `list_owned_assets`; `get_proposal` now honours the status column.
- `api/contracts/production.py`, `api/app.py` (`commands_enabled`).

Frontend (`frontend/src`)
- Typed client, guards and getters for command-state, adoption and fills; Fills page, route and nav; `PRODUCTION_CONTROL_FORBIDDEN` is a denied state.
- `GuardedCommandPanel` rewritten around backend state: revision and adoption fences from the API, controls hidden unless `can_control`, notice when commands are disabled, operator-written reason (≥8 chars), kill switch needs typing `HALT`, resume gate failures from the receipt, drain by named strategy, allocation propose/approve/reject bound to hash and revision, adoption propose/approve/reject, stale detection. Fabricated values removed; performance and active policy show `UNAVAILABLE`.
- `controlState.ts` loads the control state for Operations only; adoption or balance failure degrades without hiding the rest.

Tests
- Backend: `test_production_adoption_commands.py` (24), `test_production_adoption_reads.py` (10), `test_production_allocation_defaults.py` (3), `test_frontend_contract_fixtures.py` (2). Behavioral RED was observed before each implementation (404s, fabricated `1250000`, missing fields).
- Contract: `frontend/src/api/__fixtures__/production/*.json` are generated from real backend responses (`UPDATE_FRONTEND_CONTRACT_FIXTURES=1 pytest tests/integration/lab/api/test_frontend_contract_fixtures.py`). Pytest fails on shape drift (this fired once during the work); `contract.test.ts` and `operations.integration.test.tsx` feed the same files through the real client guards and pages.
- Frontend: 185 tests (was 131).

## Verification (Windows, conda `ML`, Python 3.12.13, not CI's 3.11)

- Frontend: `tsc -b` clean, `vitest` 185/185, `vite build` OK.
- Backend: all CI ruff gates green, `compileall` OK, API/portfolio suites green. Full-suite result is recorded in the final report of the session, not here.
- Visual: real stack (fake sources) rendered in Edge headless: Operations (adoption proposal, hash, UNKNOWN BASIS, UNAVAILABLE MARK), Fills, and the 500px layout. The integrated pen.dev browser timed out, so no 390px capture exists. `dashboard.pen` was only read.

## What this does NOT do (read before deploying)

1. **No production composition root exists in this repository.** `create_app(` has one non-test caller, `scripts/dev_server.py`, which wires no fills reader, adoption store or commands. On ASUS today: Fills shows UNAVAILABLE, adoption shows "Adoption authority unavailable", commands show "not enabled". Wiring real sources is a separate, explicitly scoped production task.
2. The production Tailscale resolver grants only `production.read`; the control surface is unreachable by design. Enabling it needs its own scoped decision.
3. **Resume is still blocked** with `RISK_VALUATION_AUTHORITY_UNAVAILABLE`. No fresh risk-valuation authority was invented.
4. `ProductionCommandStore` is in-memory (revision and idempotency reset on restart) and command audit is a logger call, not a durable record. The UI says so. Receipt durability and cross-store atomicity remain open, as recorded in the APP-10 handoff.
5. Mark prices in adoption are operator-entered (existing contract); they become the baseline.
6. Open-order discovery is a conservative heuristic (assigned pairs plus pairs implied by held balances); the venue adapter has no list-all-open-orders call.
7. Active policy and the monthly 5% / rolling 90-day performance have no read model; the UI shows them unavailable.
8. Fills rows are a free-form dict in the backend contract; the frontend guard types the known fields and shows `UNAVAILABLE` for the rest.
9. The header badge still says `READ ONLY` on Production pages, including Operations when controls are granted.
10. `validate_planning.py` still exits 1 with the same 44 pre-existing diagnostics (APP-12/13, several DONE-without-evidence). Not touched.
11. Another uncommitted workstream (`scripts/dev_research_server.py`, `seed_local_research.py`, `.local-app/`) currently breaks collection of `test_local_stack.py` and `test_seed_local_research.py` (`DurableAgentAdapter` missing). Not mine and untouched.

## Review focus

`production_commands.py` adoption block (authority ordering, hash binding, re-verification at approval), `adoption.py` status fix, and `commands.tsx` gating (`can_control`, reason, `HALT`). Per AGENTS.md, safety-adjacent changes should get the independent comprehensive review before any deploy.

---

## Addendum 2026-10-01 (second pass): local stack that works end to end

Triggered by a failed local test (`ECONNREFUSED` proxy errors to 8121/8122, 500s in the browser).

### Root causes found

| # | Cause | Fix |
|---|---|---|
| 1 | `dev_research_server.py` imports `DurableAgentAdapter` & co.; they existed only on branches `feat/app-12-…`/`feat/app-13-…` (worktrees), never in `dev`, although the manifest says APP-12/13 are DONE | restored from `feat/app-13-research-lifecycle`: `web/research_api.py`, `web/research_services.py`, five small domain files, two test files, and a 3-way merge of `research.ts`, `ReadPages.tsx` (+ tests) plus the Promotions route. Server import crash gone; `test_local_stack.py` and `test_seed_local_research.py` collect and pass |
| 2 | `--seed` failed (`No module named 'scripts'`): `python scripts/x.py` puts `scripts/` on `sys.path`, not the repo root | `dev_research_server.py` and `dev_server.py` add the root |
| 3 | The frontend proxy and the backends were started on different ports by hand (Vite → 8121/8122, a server on 8101, System not started at all) | `scripts/dev_stack.py` starts all four with one consistent port plan, refuses busy ports, waits for health, stops only its own processes |
| 4 | `/research/backtests` always returned 503 | read-only projection of experiments that finished `SUCCESS` with a stored result (tests first) |
| 5 | Fills for the real account failed: reader asked for a 30-day window, Indodax allows 7 | window is now < 7 days; the test fake enforces the client's own validation |

### New local modes (`python scripts/dev_stack.py --production …`)

- `preview` (default): unchanged, read-only, no commands.
- `demo`: fake Production sources, every workflow usable, `X-Indodax-Demo` header.
- `live`: **real read-only account** (balances, open orders, fills of the last ~7 days) plus a **local sandbox** for commands. The Indodax client has no write method. Credentials: process environment first, then `.env`; only the four `INDODAX_*` names, only into the Production process, never printed. API field `command_scope: LOCAL_SANDBOX`, response header `X-Indodax-Local-Sandbox`, and a UI banner (also in each confirmation dialog) say the controls do not reach the exchange or live trading.

### Evidence

- Launcher stack on alternate ports: all 28 routes render with no error text (`live-smoke.test.tsx`, opt-in via `LIVE_STACK_URL`); negative control against the previously mis-ported stack failed 8 pages.
- `live` mode with the real `.env` key: portfolio `AVAILABLE`/`FRESH` (563 currency rows, 2 with a positive balance), fills `AVAILABLE`, adoption propose → `ACCEPTED` then reject → `REJECTED` against the real snapshot and open orders; nothing pending afterwards. Only status and counts were inspected, not amounts.
- Frontend: 194 passed, 28 skipped (live smoke). Vitest workers can crash under memory pressure on this machine (about 3 GB free); run with fewer processes running.

### Still open

- The restored APP-12/13 code and everything above is **uncommitted and unreviewed**. Two of the five domain files differ from `dev` only by the branch's version (`candidates.py`, `promotion_requests.py`, `agents.py`, `portfolio_shadow.py`, `tournament_service.py`); review as a unit with `research_api.py`/`research_services.py`.
- The header badge still says `READ ONLY` on Production pages.
- In `live` mode the mode store and risk engine are sandbox objects, so Risk/Mode pages describe the sandbox, not the real system (banner says so).
- Homelab: see `docs/runbooks/HOMELAB-DEPLOYMENT-PLAN.md`. Observed on `asus-server`: 3.8 GB RAM with swap in use, Python 3.10, Node 12, shared with other workloads, and **no trading process found**. Nothing was deployed.


---

## Addendum (third pass): design slicing and API readiness

Question: are all `dashboard.pen` frames sliced and are all endpoints ready? **No.** The full frame-by-frame audit is in [`docs/implementation/DESIGN-COVERAGE.md`](../../implementation/DESIGN-COVERAGE.md). Seven frames need backend capabilities that do not exist (Manual Approval, Readiness Gates, Incidents, Live Operations, Indodax health, Factors, Kill Switch Reset) and need a CR first; building them over invented data would break the repo's rules.

### Built in this pass (tests first, real data only)

- **Command Palette (38) and Global Search (41):** Ctrl/Cmd+K and a header button; navigation over all routes; entity lookup across Orders, Agents, Candidates, Releases, Experiments, Datasets through the existing read endpoints, every hit typed, Incidents reported *unavailable* (not "0"), truncation stated. `?selected=` and `?order=` deep links land on the record.
- **Order Detail (02b):** drawer with the fields the OMS snapshot has (`client_order_id` newly exposed), the order's own fills, and `UNAVAILABLE` for price/average fill/age.
- **Experiment Compare (23):** select 2–4 finished experiments, reproducibility checks on the existing endpoint, "NO AUTOMATIC WINNER", performance metrics explicitly unavailable (the backend does not compute them).
- **Settings (32–36):** Console preferences are real (density, reduced motion, sidebar, landing page, default pair scope; stored in this browser, failure to store is reported). Operator profile reads the new `GET /production/session` (identity and capabilities only). Notifications, API access and Security state what is not provided; no keys, no secrets, nothing revealable.
- **First Run (30):** empty-workspace guide whose steps derive from real dataset/pipeline counts.
- **Security fix:** experiment API responses no longer contain the server-side `artifact_path` (host filesystem path); results are addressed by checksum.

### Evidence

Backend 2382 passed, 6 skipped. Frontend 259 passed, 29 skipped (live smoke). `tsc`, `vite build` clean. Live hybrid stack (real read-only account): all 29 routes render without error text; session, sandbox scope, portfolio, fills, backtests projection, compare and the path-leak fix verified against the running stack.

### Still open

`DESIGN-COVERAGE.md` lists every LIMITED/BLOCKED frame and the contract each one needs. The production composition root remains the gating item for real Production data on any host.


---

## Addendum (fourth pass): two environments, agents, approvals, arenas

Owner direction: Production Main and Research Workbench are two apps with a toggle (Research unreachable from the Main sidebar); Main lists agents with their pair and analysis stack, agents work 24/7 and approvals come from the dashboard **and** Telegram with an informative message; Research has shadow agents with virtual wallets, experiments with results, and tournaments with per-pair leaderboards.

### Built (tests first)

- **Environment toggle** in the sidebar (`Main | Research`): only the active environment's menu is shown, System stays shared, last page per environment is remembered.
- **Approvals:** `TradePlan` (strategy, stack, entry, stop loss, target, rationale) is stored on the proposal in `ManualApprovalStore` (additive, optional, validated against the order: stop and target on the right side, entry equals limit price). `GET /production/approvals`, `POST /production/commands/approvals/decide` (idempotent, bound to a hash of order+plan+expiry, first decision wins, buy blocked while entries are paused, audited). Approvals page with countdown, plan, risk, reward:risk and a menu badge.
- **Telegram:** `control/approval_telegram.py` formats the Indonesian message (pair, action, entry, qty, notional, SL/TP with distance %, risk, R:R, rationale, expiry in WITA), sends it with ✅/❌ buttons to an **allow-listed** chat/user set, decides through the same store (HMAC token with a per-callback nonce when the store is signed), redacts the bot token, replays are harmless. It uses a **dedicated** bot (`INDODAX_APPROVAL_BOT_TOKEN`, `INDODAX_APPROVAL_CHAT_IDS`); the legacy `TELEGRAM_*` variables and `.env` are never read because two pollers on one bot would break the legacy bot.
- **Live Agents** (`GET /production/agents`): grouped by pair, stack kind, status, holding, pending approvals.
- **Tournament arenas** (`GET /research/arenas`): `Live shadow` cohorts grouped by pair (pairless cohorts listed as not fairly comparable) and `Experiments` ranked per pair and dataset by return on capital from the experiment trade report; multi-pair and unreadable runs excluded with reasons. Experiment PnL is **gross** (no fee schedule is bound to trials). Also fixed a latent mismatch: the cohort drawer read `leaderboard`/`exclusions` while the durable backend returns `entries`/`excluded_entries`, so it always showed "No agents ranked".
- **Indodax health** (`GET /production/venue-health`): counts, errors, latency, last success/error as observed by this process through an instrumented read-only client; empty windows say `NO OBSERVATIONS`; permission scope `UNAVAILABLE`.
- **Kill-switch reset** (`POST /production/commands/kill-switch/reset`): fresh healthy reconciliation, zero UNKNOWN orders, verified mode journal and risk state, single-use token, never resumes. Typed `RESET` in Operations.
- **Production composition root** (read-only): `api/production_runtime.py` and `python -m indodax_lab.cli.production_api`: view-only key only (a trading key is never read), mandatory Tailscale allow-list, loopback bind, commands off, execution store/mode journal/kill-switch sentinel wired only when they already exist (starting never writes Production state), venue health instrumented. `VenueFillsReader` moved from `scripts/` to `src/`.
- **Local stack:** `demo` ships ready agents and proposals; `live` has a sandbox `POST /production/sandbox/simulate-signal` (control capability, sandbox only) and a sandbox agent registry that allows several agents per pair.

### Decision needed (not changed)

ADR-010 forbids overlapping pair ownership ("requires sub-position/fill arbitration"), but the owner wants several agents on one pair. The console already shows them (demo and sandbox), and `StrategyLifecycleManager.register_strategy` still refuses a second owner. Allowing it needs a new ADR (arbitration, per-agent accounting, risk caps) before any code change.

### Evidence

Full backend suite and full frontend suite are recorded in the final report; the live hybrid stack (real read-only account, sandbox decisions) passed the 32-route smoke and the scripted flow: balances, three simulated agents on one pair, approve/reject/second-decision-blocked, arenas, venue health, kill switch + reset (BLOCKED in live as designed).

### Still BLOCKED / open

Readiness Gates (06), Incidents (07), Live Operations (11), Factors (18): no backend capability, need a CR. Real agent runtime producing proposals with a plan, durable command store and audit, production composition of approvals/Telegram, experiment fee binding, and everything in the earlier addenda. Nothing is committed or independently reviewed. Pages were verified by tests and a live API/route smoke, **not by eye** (headless browser screenshots could not be captured in this session).


---

## Review record (fresh-context reviewer, before commit)

A reviewer with no prior context read the safety-critical code (approvals, Telegram bridge, kill-switch reset, read-only composition root, sandbox boundary). This is **not** the independent sign-off AGENTS.md requires: the same session spawned it, so the owner must still assign a human/other-tool reviewer.

**Fixed after the review (tests first):**
- The read-only composition root could write Production state: `ExecutionStateStore` now has a `read_only` handle that never initializes or inserts (a mistyped namespace used to insert a row into the live DB), and `DurableModeStore(read_only=True)` never appends the boot-recovery entry or saves. A test hashes the DB and `mode.json` before and after serving.
- The mode was fabricated: the observed mode now reports the persisted *requested* mode and a `null` effective mode (only the running Production process knows it).
- The kill switch is reported only when its sentinel file exists (an in-memory trip elsewhere is unknowable from here); otherwise Risk is UNAVAILABLE.
- The CLI refuses to start while `INDODAX_API_KEY`/`INDODAX_SECRET_KEY` are in the environment.
- Telegram and the dashboard now share one approval gate (kill switch engaged or entries paused block approvals; rejections are never gated).
- Telegram long-poll HTTP timeout now exceeds the poll timeout and failures are logged by exception type; sandbox banner is forced for sandbox apps.
- Added guards: no `/sandbox` or `/commands` route in the production composition, nothing under `src/` imports `scripts`.

**Known and accepted for now (follow-ups):**
- Audit is written after the state change in `approvals/decide`, `kill-switch` and `kill-switch/reset` (a failing sink leaves the change without an audit record). Needs an intent-audit or fail-closed sink check.
- `expected_revision` is echoed but not enforced for `approvals/decide` (the proposal hash is the fence). Rejected attempts (404, hash missing/mutated, stale revision) are not audited.
- A proposal without a plan can still be approved (UI warns); consider reject-only.
- Telegram dedupe state (`_notified`, `_seen_callbacks`) is in memory: a restart re-sends pending proposals and the callback set grows unbounded; replays stay harmless because the store enforces state and nonces. The user allow-list reuses the chat allow-list (private chats only).
- Tailscale identity headers are trusted from any loopback client, so this assumes a single-user host. The sandbox principal has no Host/Origin check (DNS-rebinding on loopback).
- `scripts/dev_server.py` still falls back to `INDODAX_API_KEY`/`SECRET_KEY` for local `--live` because the owner's `.env` uses those names; the client is read-only by construction. Prefer a view key.
- Evidence freshness for agents/approvals/venue-health is hard-coded FRESH rather than derived from a TTL.


---

## Addendum (fifth pass): composition consolidation

The "read-only composition root" built in the fourth pass duplicated the reviewed one that already existed (`runtimes/production/control_plane.py`, API-07/08). The duplicate (`api/production_runtime.py`, `cli/production_api.py`) is removed. Its useful parts moved into the reviewed root: read-only observation of the execution store, mode journal and kill-switch sentinel (`runtimes/production/read_sources.py`), the instrumented venue client for `/venue-health`, the default fills reader (only when the client can read trade history), and refusal of trading credentials (`TRADING_CREDENTIALS_PRESENT`). The tests moved into `test_production_runtime_composition.py`. Env names are therefore the original `PRODUCTION_*` ones. `docs/implementation/FEATURE-AUDIT.md` has the audit that found this.
