# Handoff GAP-2.2 — Experiment fee binding (D1/H4)

Implementer: subagent session; fixes + rank-label decision by owner
session. Review: FAIL (zeros-default, naive-ts→not relevant here,
version-downgrade note) → N/A — those findings targeted 2.4; fee module
had no Critical. Delta (fee-qual): DELTA-PASS (rank-on-labeled-estimate
kept as conscious choice, flagged to owner).

## Perubahan

- `evaluation/experiment_fee_binding.py` (BARU): `resolve_trial_fees`
  (single fee_basis_ts, UTC-enforced, Decimal), `bind_experiment_cost_policy`
  (cost version in identity hash; change without bump rejected),
  `arena_rank_status` (no net → UNAVAILABLE; ESTIMATED net → ELIGIBLE with
  `net_status`/`net_reason` labeled — conscious choice, owner to confirm),
  `cost_table_artifact_ref`.
- `evaluation/trade_metrics.py` (+50): `realized_equity_curve` (daily
  realized-equity points, gross; missing → UNAVAILABLE, never clipped).
- Test: `test_experiment_fee_binding.py` (5+1 rank-label).

## Bukti

- Unverified → blocked named reason → gross-only, no net keys, rank
  UNAVAILABLE. Verified fixture → fees 7.4, net 92.6 exact, fee once.
- 39 passed (fee + producers + trade_metrics); ruff bersih.
- Real fees never introduced; D1 fee verification still owner/external.
- Deferral: version-downgrade ordering → G1 evaluator-policy work.
