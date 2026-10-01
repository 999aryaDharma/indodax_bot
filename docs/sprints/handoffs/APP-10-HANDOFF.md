# APP-10 handoff — fail-closed guarded command authority

Status: DONE for scoped fail-closed guarded command authority. Independent `/root/app10_independent_review` comprehensive SPEC/QUALITY PASS at `94291d27ca77d7a8ae1b293d21e4437c5b77259e`, 67 focused tests PASS, 257 affected tests PASS, Ruff/diff 0. No blocking findings.

## Identity and scope

- Owner: `/root/app10_guarded_authority`.
- Branch/worktree: `fix/app-10-guarded-authority`, `D:/bot-trading/.worktrees/local-app-guarded-authority`.
- Base SHA: `d2b2f25ab562e8c6b9d1a80401f361fa66033442`.
- Source SHA: `566d33fc7541367fa22f02421396a9520b7f3add`.
- Root coordinator admitted APP-10 with API-04 and PM-09 DONE in the authoritative root manifest. Historical handoffs were inspected as provenance, not independent proof of these corrections.
- Approved sandbox code/tests only. No account source calls, network, live keys, host changes, order/ledger writes, runtime database access, install, merge, push or deploy.
- Exclusive paths: `src/indodax_lab/api/routers/production_commands.py`, `tests/integration/lab/api/test_production_command_missing_authority.py`, narrowly corrected `tests/integration/lab/api/test_production_commands.py`, this handoff.
- No shared contracts, app wiring, lifecycle, allocation store, UI, runtime, dependencies or manifest edits.

## Result and canonical contracts

Resume no longer clears pause or increments revision on absent/malformed authority. Callable journal/mode and canonical risk-integrity/kill-switch interfaces, canonical release and reconciliation readers, complete execution-state restoration and zero UNKNOWN are checked with sanitized failures. Auth, stale-revision and cached receipt handling remain before these checks.

**Resume remains blocked with `RISK_VALUATION_AUTHORITY_UNAVAILABLE`.** Current public wiring cannot provide fresh authoritative floor and daily-loss valuation. `RiskEngine.is_kill_switch_active == False` alone does not prove entry safety. `ProductionReadService` has no risk reader; its RiskView cannot express verified healthy valuation. Allocation risk-state loading lacks full current daily valuation/time evidence; calling portfolio evaluation would mutate peak/breach. No speculative port or fake-only positive resume was introduced. Root coordinator explicitly confirmed this boundary and clarified the admission. Canonical risk-source wiring remains an active application gap, not a completed resume capability.

NEW_RISK_PERIOD approval requires the existing `StrategyLifecycleManager.renew_risk_period` and its actual allocation owner. Current period/policy identity comes from `get_active_risk_period` / `get_active_policy`; policy must be qualified and cash-flow reviewed. The proposal draft must exactly match that qualified policy, and release reference must equal the verified current release reader. Missing lifecycle binding cannot invoke AllocationStore directly or create a synthetic period.

Financial inputs come from the existing public `ProductionReadService.execution_store.restore(read_only=True)` contract. The canonical ExecutionSnapshot must have matching Production namespace, non-halted state and explicit position/order/reservation dictionaries. Every order state is recognized and UNKNOWN rejects. Position quantity/cost are finite nonnegative Decimal values; real positions reach the lifecycle owner. All nonterminal orders and any reservations reject before renewal; only explicitly verified empty sets are passed to the owner. Requested positive new equity must equal actual restored cash exactly; the lifecycle owner additionally matches completed closeout terminal equity and preserves prior history.

The canonical reconciliation reader is `Callable[[], ReconciliationView]`. The previous `get_latest_report` contract occurs only in the old router/fakes, so it no longer authorizes commands. Translation to the lifecycle's ReconciliationReport occurs only after actual AVAILABLE/FRESH source evidence, explicit `healthy is True`, integer mismatch count zero, exact `production.reconciliation` source, nonempty source revision and fresh aware UTC `as_of` / `source_updated_at`. The translated report uses the actual source update time; it never substitutes request time or health for missing evidence. Complete namespace-matching execution restoration independently proves zero UNKNOWN. Release evidence uses the equivalent `production.release_registry` reader and explicit verified release identity. Reader contracts remain trusted owning composition inputs; this unit does not implement or qualify live reader wiring.

Freshness is evaluated after each reader returns. A regression proves a valid current result published during the read is accepted; future/stale/naive source timestamps still reject. The lifecycle receives a current evaluation time after reading sources, retaining its existing 120-second freshness guard.

## Behavior evidence

Environment: Windows, `C:/Users/User/miniconda3/envs/ML/python.exe`, Python 3.12.13; PYTHONPATH is this worktree's `src`; OPENBLAS_NUM_THREADS, OMP_NUM_THREADS and MKL_NUM_THREADS are 1. Fake account adapter only; temporary SQLite/mode files. Native interpreter commands preserve exact environment and unfiltered evidence; RTK used for supported Git/search/diff operations. Caveman, Ponytail and TDD used; no tooling installed.

1. Baseline at base SHA: `python -m pytest tests/integration/lab/api/test_production_commands.py -q` — exit 0, **9 passed**, one existing python_multipart PendingDeprecationWarning.
2. Initial behavioral RED before router edits: new missing-authority tests — exit 1, **5 failed**. Four absent resume owners returned HTTP 200 instead of 409; missing renewal owners returned APPLIED instead of BLOCKED. These were behavior assertions, not import/environment failures.
3. Additional targeted RED: `-k draft-mismatch`, `-k equity-mismatch`, `-k published_during` — each exit 1 with APPLIED/BLOCKED mismatch exposing the named guard/chronology defect. The last case was then fixed by evaluating freshness after reading source evidence.
4. Final focused source: `python -m pytest tests/integration/lab/api/test_production_commands.py tests/integration/lab/api/test_production_command_missing_authority.py -q --tb=short` — exit 0, **67 passed**, one python_multipart PendingDeprecationWarning, zero skips.
5. Final affected source: command below — exit 0, **257 passed**, one python_multipart PendingDeprecationWarning, zero skips.
6. `python -m ruff check src/indodax_lab/api/routers/production_commands.py tests/integration/lab/api/test_production_commands.py tests/integration/lab/api/test_production_command_missing_authority.py` — exit 0, All checks passed.
7. `rtk git diff --check` — exit 0.
8. `python docs/quality/validate_planning.py` in this base-derived worktree — exit 1: inherited status metadata mismatches and the seven legacy DONE-evidence diagnostics. The authoritative root manifest/projections have newer coordinator updates; no planning authority/projection path was edited in this worktree. This is not a planning PASS, and the coordinator must validate its own integrated planning tree.

```text
python -m pytest tests/integration/lab/api tests/unit/lab/api tests/integration/lab/test_strategy_draining.py tests/integration/lab/test_control_recovery_authority.py tests/unit/lab/control tests/unit/lab/risk tests/unit/lab/portfolio/test_shared_allocation.py tests/unit/lab/execution/test_reconciliation.py tests/unit/lab/execution/test_reconciliation_store.py tests/unit/lab/execution/test_reconciliation_coordinator.py tests/security tests/unit/lab/security -q --tb=short
```

The final runs tested the exact bytes committed as Source SHA. Negative tests verify pause/revision and actual allocation active-period/terminal-record preservation. Cases cover missing/noncallable/throwing/malformed gates; stale, future, naive, UNKNOWN or wrong source; healthy reconciliation with unresolved UNKNOWN; absent order/position fields; wrong namespace/halted snapshot; residual positions/orders/reservations; allocation-only fallback; unqualified/different policy; exact actual equity; private exception redaction. Positive tests use real temporary lifecycle/allocation/execution owners for renewal, verify actual policy/predecessor/equity, immutable terminal peak, no automatic resume, and existing idempotent retry/stale revision contracts. Existing capability/revision/proposal binding tests remain passing.

## Limits and next work

- This is a safety correction, not operational Production control completion. Fresh risk valuation/source integration must precede functional resume; no guessed healthy state is permitted meanwhile.
- Receipt durability, cross-store command CAS/audit atomicity, partial owning-service persistence recovery, adoption endpoints/UI, live qualification and deployment remain outside this unit. In particular, the existing lifecycle may persist its idempotent terminal tail before an internal storage error; this router does not claim new transactional rollback guarantees for that existing owner.
- Existing draft defaults and other command routes retain their prior behavior; this unit does not claim to repair all APP/API-04 inventory gaps.
- Coordinator owns planning projections, independent comprehensive review and the full safe integration checkpoint. No independent verdict or full-suite result for an integrated SHA is claimed here.
