# Handoff GAP-2.4 — Qualification evidence producers (D2/G3)

- Owner: Task 2.4 agent, branch `dev`, date 2026-10-05.
- Scope: NEW module + tests only. No existing API redesigned; forbidden paths untouched
  (no GAP-REGISTER.md, sprint-manifest.json, dashboard.pen, main, .github/workflows edits;
  no git add/commit/push).

## Files

- `src/indodax_lab/evaluation/qualification_producers.py` (NEW) — producers from real
  forward data, never seeds:
  - `fee_slippage_samples(candidate_id, trades)` — per-trade buy_fee+sell_fee samples (Decimal).
  - `slippage_samples(candidate_id, trades)` — needs intended/limit price; without it UNAVAILABLE.
  - `regime_coverage(candidate_id, trades)` — counts per regime label; no labels → UNAVAILABLE.
  - `forward_window_stats(candidate_id, trades)` — elapsed_days + closed_forward_trades from
    entry/exit timestamps.
  - `candidate_incident_history(candidate_id, store)` — links `IncidentStore` incidents whose
    event payload names the candidate (`candidate_id`/`strategy_id`/`candidate`); unresolved =
    `resolved_at IS NULL` → `incident_refs` (`INC-xxxx`). Empty store → UNAVAILABLE
    `INCIDENT_HISTORY_UNKNOWN:no_observations`.
  - `load_forward_trades(store_path, candidate_id)` — reuses hash-verified `ShadowStateStore`;
    missing checkpoint → UNAVAILABLE; corruption raises fail-closed.
  - `build_qualification_evidence(...)` — aggregates the sections; missing input stays
    UNAVAILABLE with a named reason, never zeros.
  - `as_qualification_fields(evidence)` — projects onto the existing reader shape
    (`elapsed_days`, `closed_forward_trades`, `incident_refs`); `qualified` deliberately unset.
  - `check_qualification_with_evidence(decision, evidence)` — reuses
    `paper.promotion.check_qualification_decision`, plus fail-closed cross-check: unresolved
    linked incidents missing from the decision block qualification.
- `tests/unit/lab/evaluation/test_qualification_producers.py` (NEW) — 16 tests, temp DB/data
  only (`IncidentStore` on tmp_path, `ShadowStateStore` on tmp_path), no network.

## Evidence

- RED: `pytest tests/.../test_qualification_producers.py` → collection ImportError (module absent).
- GREEN: 16 passed.
- Related: `tests/unit/lab/evaluation` + `test_incidents.py` + `tests/unit/lab/paper`
  (minus 2 xgboost-dependent modules, pre-existing env gap: no `xgboost` in system python) →
  227 passed.
- `ruff check` on both touched paths: clean. `ruff check src tests --select=E9,F63,F7,F82`:
  clean. `compileall`: clean. `git diff --check`: clean (only pre-existing CRLF warnings).

## Findings / follow-ups

- `ClosedTrade` (live_shadow_engine) carries no `regime` or intended-price fields, so slippage
  and regime sections are UNAVAILABLE until forward writers record them — by design, not a defect.
- Incident linking relies on candidate naming inside incident payloads; convention
  (`candidate_id`/`strategy_id` keys) documented in module docstring.
- Env note: `tests/unit/lab/paper/test_live_shadow_engine*.py` uncollectable here (no xgboost);
  rerun in conda ML env or CI.
## Deferral (delta review 2026-10-06)

`bind_experiment_cost_policy` rejects schedule changes without a version
bump but does not order versions (a "smaller" version string is not
refused). Direction stays safe (change-without-bump rejected). Full
version-ordering enforcement deferred to the evaluator-policy (G1) work.
