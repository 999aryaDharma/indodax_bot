# Production readiness: goal, levels and what is left

Date: 2026-10-02. This is the single place that says what "ready for production" means here and how far the project is. It is not a sign-off: the manifest remains the status authority and AGENTS.md requires independent review.

> **Correction 2026-12-10 (audit).** The ladder table below is the 2026-10-02 view. Facts the
> audit proved different: L2 runs on ASUS (shadow feed, 26 agents, 1 closed forward trade, G3 not
> met); the Production agent runtime (L3/L4 row "not started") is built (PM-10, REVIEW, no
> independent merge review) and deployed in MANUAL_APPROVAL under owner override, in RECOVERY
> since 2026-12-07 at the audit; the Production backup job runs daily. The Production baseline
> excludes the owner's own holdings; the bot's pool follows Risk Policy v1. Still true: not
> production ready: no strategy has shown an edge after fees, G3 (90 days AND 100 trades) is not
> met, the venue facts (J4) are unproven without a real minimum trade, and the trader is in
> RECOVERY.

## Why there is no single "ready"

Production Main trades real money. The frozen rules (`docs/production/FROZEN-SYSTEMS.md`) require, before any real order, a candidate with at least 90 days of forward evidence and 100 closed trades with clean operations (G0–G7), an independently reviewed release, a durable ledger/command/audit path and an owner decision. None of that can be produced by writing code in a session. So readiness is staged:

| Level | Meaning | State |
|---|---|---|
| **L0 Local** | Everything runs and is tested on the dev machine against the real account, read-only | **Done**, evidence below |
| **L1 Homelab read-only** | The console runs on the homelab with a view-only key; no command route, no state writes | **Engineering done, deployment unverified**; blocked on owner decisions |
| **L2 Homelab shadow** | Live public feed drives candidate-composed shadow agents with virtual wallets; tournaments fill with real evidence | Code done (feed + composition); not deployed; needs a research root, a worker/collector entry point and real candidates |
| **L3 Guarded controls** | Pause/resume/kill switch/approvals on a real Production process with a durable command store and audit | **Not started**: needs the Production runtime and durable store |
| **L4 Real money** | Agents propose, the owner approves (dashboard or Telegram), the order pipeline places real orders | **Not started and not authorized**; needs L3, G0–G7 evidence and independent review |

## L0 evidence

Backend 2522 passed / 6 skipped, frontend 305 passed, `tsc`/build clean, 32-route smoke against a live read-only stack, scripted flows (agents, approvals, kill-switch reset, arenas, venue health) against the real account in a sandbox, a bounded live shadow feed run against the public API (5 real bars, cursor verified on restart).

## What was closed in this push toward L1/L2

Single reviewed composition root; read-only handles that cannot write Production state; trading keys refused; Phase 1 container files and runbook (unbuilt); complete dependency list for the API image, enforced by a test; CI job for the frontend and strict lint over the new modules; bounded live shadow feed with candidate-resolved strategy behavior and fail-closed unresolved agents; plan-bearing proposal emitter; audit-before-act and revision fences on the two irreversible commands; persistent Telegram dedupe.

## What remains, in order

1. **Owner decisions** (blockers for L1): confirm `asus-server` and that a view-only key may live there; create the view-only key; name the allowed logins; decide what `.github/workflows/deploy.yml` (legacy-bot auto-deploy on push to `main`) should do before `dev` is ever merged.
2. **Independent review** of the commits listed in `docs/decisions/CR-20261002-console-approvals-arenas-and-shadow-feed.md`, then manifest repair (APP-12/13) and admission.
3. **Run Phase 1 on the host** following `docs/runbooks/PHASE1-HOMELAB-RUNBOOK.md` (first real test of the container files) and observe 24–48 h.
4. **L2**: collector entry point (`lab-collector.service` is stale), worker entry point (`lab-worker.service` is stale), a real research root with candidates, and evidence that a candidate produces signals on live data (the seeded synthetic data triggers none; the parity test proves wiring, not signal production).
5. **Experiment fee binding** so the Experiments arena can rank on net PnL.
6. **ADR-011** (several agents per pair) accepted or rejected; the draft recommends a one-open-position-at-a-time step.
7. **L3 and L4**: Production agent runtime composing agents → proposals → approval → order pipeline with a durable command store and audit, then the G0–G7 programme. The four BLOCKED frames (Readiness Gates, Incidents, Live Operations, Factors) belong here.
8. PM-06 (CI security and release evidence) and the 44 older planning diagnostics.

## Known unverified things

Phase 1 container files were never built; the dependency list was checked by a test and by a clean virtualenv (Windows, Python 3.12) that installed only `requirements-production-api.txt`, imported the entry point and served it (403 without an identity header, 200 with it, command routes 404, no state created), but not by a Linux/Python 3.11 image; pages were verified by tests and a route smoke, not by eye; Telegram was verified with a fake transport only.

## Addendum 2026-10-03: models

Registered models now run in Research as entry vetoes (ADR-015) and can be shipped from Lenovo to the Research host with `scripts/package_models.py` / `scripts/install_models.py` (runbook `docs/runbooks/model-promotion-lenovo-to-asus.md`). This moves nothing up the readiness ladder: a model is evidence for a candidate, not a release. Still required before any model influences a real order: forward shadow evidence (the sealed-2025 AUC of the first models is only 0.51-0.56, so a backtest cannot justify promotion), measured latency and memory on the Research host, the G0-G7 programme and an independent review. The Research host (asus-server) was inspected read-only; it has no runtime installed yet.

## Update 2026-10-07 (what changed since this page was written)

The ladder above still holds (L0 done, L1 engineering done and unverified on a host, L3/L4 not built and not authorized). Items in "What remains" that have since moved:

- Owner decisions: host (ASUS, empty), deploy via `main` with a fail-closed armed workflow, ADR-011 accepted, Risk Policy v1.2 (J6) decided. Still owner-held: view-only key, deploy secrets, unit names.
- Collector and worker entry points exist and their units were fixed (`GAP-2.1`); the shadow unit runs the bounded `run` under Restart=always.
- Experiment fee binding exists (net PnL/rank only with a verified schedule; none is verified yet). Qualification producers (fee/slippage samples, regime coverage, incident history) exist and read only real forward data.
- PM-06 CI security/release evidence is built (manifest status not yet updated).
- Backend suite is 3129 passed / 7 skipped, frontend 323 passed; see `RELEASE-READINESS-REPORT-2026-10-07.md` for the current ready / not-ready breakdown.
