# GAP-6 K1/K2 Handoff — authentic readers + compare evidence wiring (backend-first)

Branch: `dev`. No git ops performed; no forbidden paths touched
(`GAP-REGISTER.md`, `sprint-manifest.json`, `dashboard.pen`, `main`,
`.github/workflows` — the latter three were already dirty in the working
tree from other work; this change does not touch them).

## K1 — authentic readers (verified reuse, not duplication)

All six readers already exist as API read services with provenance; each
returns UNAVAILABLE with a reason when its source is absent, never a
fabricated value. Verified in code + existing temp-data tests (all green):

| Item | Reader / route | UNAVAILABLE proof (temp data) |
|---|---|---|
| Reconciliation detail | `build_detail` → `GET /api/v1/production/reconciliation/detail` | `test_detail_without_runs_is_unavailable` (NO_RUN_YET), stale-run test |
| Release lineage | `build_release_detail` (lineage.json) → `GET .../release/detail` | `test_no_bundle_means_unavailable_with_a_reason` |
| Audit history | `AuditLogStore` + `audit_log_reader` → `GET .../audit/log` | `test_reader_exposes_the_newest_entry...` (empty store → UNAVAILABLE) |
| Risk/equity/drawdown | `ProductionInsightService` → `/equity-history`, `/risk-limits`, `/valuation` | `test_history_states_why_it_is_empty`, `test_limits_unavailable_without_a_policy` |
| Order age | `OrderView.created_at` → `formatAge(...)` else `UNAVAILABLE` (`pages.tsx:765`) | frontend fallback, no backend invention |
| Backup time | `backup_reader` → System API `local.backup` | `test_backup_reader_*` (empty dir raises → SOURCE_FAILED, never guessed) |

No new K1 code was needed; adding any would have duplicated owners.

## K2 — compare_evidence wired into the Compare read path

- `src/indodax_lab/web/research_services.py`: `DurableExperimentAdapter.compare`
  now returns `evidence: {experiment_id: compare_evidence(...)}` (lazy import,
  no cycle). Capital from the experiment manifest; report via
  `service.trade_report` (pydantic or plain-dict tolerant). Any failure per
  experiment → UNAVAILABLE with reason; the comparison itself never fails
  because of evidence.
- `src/indodax_lab/web/research_api.py`: hardened `compare_evidence` (owner's
  DONE function, reused not duplicated) — real `TradeReport` shapes with
  `closed_at=None` / unknown window previously raised `TypeError`; now
  UNAVAILABLE (`EXPERIMENT_REPORT_UNREADABLE`). RED demonstrated before fix.
- Frontend (gates passed, so included): `research.ts` optional `evidence`
  type + validator; `ExperimentCompare.tsx` gross-PnL metrics table +
  per-experiment `Sparkline` equity curve (reuses `components/charts`);
  legacy "Performance metrics unavailable" notice kept when backend sends no
  `evidence`. NO AUTOMATIC WINNER banner unchanged. `scale.test.ts` green.

## Evidence

- Backend: `pytest tests/unit/lab/web tests/unit/lab/api/test_production_insight.py
  test_observed_reconciliation.py test_release_registry.py test_audit_log.py
  test_system_readers.py` → **66 passed**; `test_durable_experiment_api.py` →
  green (19 passed with web suite). New: `test_compare_wiring.py` (2),
  `test_compare_evidence.py` +2 robustness tests.
- `ruff --select E9,F63,F7,F82` → clean. Full `ruff` → only 3 pre-existing
  E501 in untouched lines of `research_services.py`.
- Frontend: `npm run typecheck` ✓, `npm test` ✓ (323 passed, 38 skipped),
  `npm run build` ✓; `src/app/scale.test.ts` ✓. New panel tests: evidence
  table + malformed-evidence rejection.

## Findings / follow-ups

- DESIGN-COVERAGE frame 23 can move from LIMITED toward DONE for the metrics
  table + equity curve (editor of that doc to confirm; not edited here).
- Net return stays UNAVAILABLE until a verified cost schedule binds (by design).
- Sharpe stays UNAVAILABLE (gross-only, 30-day gate, `MIN_SHARPE_DAYS`).
