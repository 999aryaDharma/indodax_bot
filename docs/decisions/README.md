# Architecture decisions

ADR required for process boundaries, source-of-truth, major dependencies, data identity, security, public interfaces, persistence, deployment topology or accepted major residual risk. Ordinary implementation naming/refactors do not need ADR.

Statuses: PROPOSED → ACCEPTED → SUPERSEDED (with replacement ID), or REJECTED. Planning decisions below codify existing scope or resolve explicitly identified specification inconsistencies; they do not assert runtime already implements them. A material scope expansion still needs owner approval.

- [ADR-001 Scope and source precedence](ADR-001-scope-and-precedence.md)
- [ADR-002 Temporal and accounting semantics](ADR-002-temporal-and-accounting-semantics.md)
- [ADR-003 State and research budgets](ADR-003-state-and-budgets.md)
- [ADR-004 Host isolation and evidence migration](ADR-004-hosts-and-status-migration.md)
- [Template](../templates/ADR-template.md)

- [ADR-005 Shared runtime kernel](ADR-005-shared-runtime-kernel.md)
- [ADR-006 Immutable Workbench identity](ADR-006-immutable-workbench-identity.md)
- [ADR-007 Execution transaction boundary](ADR-007-execution-transaction-boundary.md)
- [ADR-008 Shared market runtime and ASUS Research Edge](ADR-008-shared-market-runtime-and-asus-edge.md)
- [CR-20260923 Shared market runtime impact and scope](CR-20260923-shared-market-runtime.md)
- [ADR-009 ASUS Production Main and Research Runtime](ADR-009-asus-production-and-research-runtime.md)
- [CR-20260924 ASUS Production and Research host allocation](CR-20260924-asus-production-and-research-host.md)
- [CR-LABEL-01 Candidate-sized execution labels](CR-LABEL-01-candidate-sized-execution-labels.md)
- [CR-C11 Simulator cash context](CR-C11-simulator-cash-context.md)
- [CR-EVAL-03 Candidate/run/exposure split lineage](CR-EVAL-03-run-exposure-lineage.md)
- [CR-EVAL-04 Leaderboard metric exclusion audit](CR-EVAL-04-leaderboard-exclusion-audit.md)
- [ADR-014 Experiment run/split lineage](ADR-014-experiment-run-split-lineage.md)
- [ADR-013 Simulator cash context in DecisionFrame](ADR-013-simulator-cash-context.md)
- [ADR-015 Model veto gate and artifact formats](ADR-015-model-veto-gate-and-artifact-formats.md) (ACCEPTED)
- [ADR-016 Multi-pair Research runtime](ADR-016-multi-pair-research-runtime.md) (DRAFT)
- [ADR-017 Spindle-level disk reserve](ADR-017-spindle-level-disk-reserve.md) (DRAFT)
- [CR-20261211 Risk Policy v2: vol-target sizing, drawdown budget, BTC-relative objective](CR-20261211-risk-policy-v2-sizing-and-objective.md) (OWNER DECIDED IN PRINCIPLE, numbers OPEN)
- [ADR-018 Standing mandate](ADR-018-standing-mandate.md) (PROPOSED) · [CR-20261211 Standing mandate](CR-20261211-standing-mandate.md)
- [ADR-019 Qualification v2 for daily candidates](ADR-019-qualification-v2-low-frequency.md) (PROPOSED) · [CR-20261211 Qualification v2](CR-20261211-qualification-v2-daily-candidates.md)
- [CR-20261211 BTC DCA core sleeve](CR-20261211-btc-dca-sleeve.md) (APPROVED IN PRINCIPLE, parameters OPEN)
- [CR-20261219 Izin malam](CR-20261219-night-permission.md) (owner approved building it; not for real money before independent review)
- [CR-20261219 Resume otomatis setelah deploy](CR-20261219-auto-resume.md) (owner approved building it; not for real money before independent review)
