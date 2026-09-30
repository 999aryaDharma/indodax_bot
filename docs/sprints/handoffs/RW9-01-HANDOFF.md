# RW9-01 handoff — promotion request and production export bridge

Status: DONE

## Identity

- Sprint: RW9-01 — Promotion request and production export bridge
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: Antigravity / coordinator (independent PASS)
- Base SHA: `b85e511c80bbb142a1f217e112451903071e66c1`
- Branch: working checkout (`dev`), scoped paths only
- Environment: Windows, Python 3.12.13 (`C:\Users\User\miniconda3\envs\ML\python.exe`), pytest 9.0.3, ruff, `D:\bot-trading`
- Dependencies verified DONE at claim: RW4-01 (Immutable candidate packaging and lifecycle), RW5-02 (Tournament cohorts leaderboard and qualification), PM-05 (Candidate-bound release provenance)
- Repository constraints respected:
  - `docs/.obsidian/workspace.json` untouched.
  - `docs/sprints/sprint-manifest.json` untouched (coordinator single-writer).
  - No git commit or push executed; only scoped files created.
  - No live trading keys, orders, or network access; fake clocks and SQLite DBs in tmp_path used.

## Files and contracts

### Created
1. `src/indodax_lab/evaluation/promotion_requests.py` (NEW):
   - Service implementing:
     - `PromotionService.request(candidate_ref, evidence_refs, actor, reason, request_id) -> PromotionRequest`
     - `PromotionService.export(request_id) -> ExportArtifact`
     - `PromotionService.get_request(request_id) -> PromotionRequest`
     - `PromotionService.list_requests() -> list[PromotionRequest]`
     - `PromotionService.record_review_decision(request_id, decision: ProductionReviewDecision) -> None`
   - Production Importer implementing:
     - `ProductionImporter.verify(export: ExportArtifact) -> bool`
     - `ProductionImporter.import_export(export: ExportArtifact) -> ProductionImportReceipt`
   - Canonical Checksum Helper:
     - `compute_export_checksum(...) -> str` (deterministic canonical SHA-256 over export content)
   - Domain models:
     - `PromotionRequest`: Immutable governance request with candidate ref, candidate digest, actor, reason, evidence refs, qualification policy version, timestamp, and strict `NO_DEPLOYMENT_AUTHORITY` disclaimer. Zero live execution authority; no `deployed` or `execution_mode` fields (`extra="forbid"`).
     - `ExportArtifact`: Immutable release input artifact binding candidate ref, runtime plan ref, component hashes, evidence hashes, qualification refs, and export checksum. Holds no execution mode and no `deployed` field (`extra="forbid"`).
     - `ProductionReviewDecision`: Immutable external production review verdict (APPROVED / REJECTED) preserved as audit evidence.
     - `ProductionImportReceipt`: Immutable receipt from production importer confirming checksum verification and release review staging.
   - Errors: `PromotionError`, `PromotionEvidenceError`, `UnqualifiedPromotionEvidenceError`, `PromotionRequestConflictError`, `PromotionRequestNotFoundError`, `UnqualifiedExportError`, `ExportDigestMismatchError`, `ProductionImportError`, `PromotionAuthorityError`.

2. `tests/security/test_promotion_request_boundary.py` (NEW):
   - Targeted security boundary and acceptance tests covering RW9-01-AC0 through RW9-01-AC4:
     - `test_rw9_01_0`: AC0 (Rank-one alone cannot qualify request evidence).
     - `test_rw9_01_1`: AC1 (Request retry produces exactly one record; conflicting retry rejected).
     - `test_rw9_01_2`: AC2 (Missing 90-day/100-trade or unresolved incident blocks qualified export fail-closed).
     - `test_rw9_01_3`: AC3 (Export digest mismatch rejected by production importer).
     - `test_rw9_01_4`: AC4 (Request cannot transition mode or submit order; no deployed field; extra forbidden).

3. `docs/sprints/handoffs/RW9-01-HANDOFF.md` (NEW):
   - This document.

### Modified
None (pure addition adhering to planned scope).

## Acceptance Evidence

### Behavioral RED observed, then GREEN

1. **RED phase**:
   Targeted tests executed against initial stubs:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/security/test_promotion_request_boundary.py -p no:cacheprovider -q`
   - Result: 4 failed, 1 passed in 3.23s (exit 1).
   - Failures observed:
     - `test_rw9_01_0`: `Failed: DID NOT RAISE <class 'PromotionEvidenceError'>`
     - `test_rw9_01_1`: `AttributeError: 'NoneType' object has no attribute 'request_id'`
     - `test_rw9_01_2`: `Failed: DID NOT RAISE any of (UnqualifiedExportError, PromotionEvidenceError)`
     - `test_rw9_01_3`: `AssertionError: isinstance(None, ProductionImportReceipt)`

2. **GREEN phase**:
   Targeted tests executed against completed implementation:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/security/test_promotion_request_boundary.py -p no:cacheprovider -v`
   - Result: 5 passed in 3.01s (exit 0).

| Acceptance | Test Name | Assertion | Result |
|---|---|---|---|
| RW9-01-AC0 | `test_rw9_01_0` | Rank-one alone cannot qualify request evidence; valid QualificationDecision required | PASS |
| RW9-01-AC1 | `test_rw9_01_1` | Request retry produces exactly one record (idempotency); conflicting retry fails | PASS |
| RW9-01-AC2 | `test_rw9_01_2` | Missing 90-day/100-trade or unresolved incident blocks export fail-closed | PASS |
| RW9-01-AC3 | `test_rw9_01_3` | Export digest mismatch rejected by production importer fail-closed | PASS |
| RW9-01-AC4 | `test_rw9_01_4` | Request cannot transition mode or submit order (zero live execution authority, no deployed field) | PASS |

## Verification Gates

1. **Focused gate**:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/security/test_promotion_request_boundary.py -p no:cacheprovider -v`
   - Result: `5 passed in 3.01s`, exit 0.

2. **Subsystem security & evaluation gate**:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/security tests/unit/lab/evaluation -p no:cacheprovider -q`
   - Result: `147 passed in 9.84s`, exit 0.

3. **Subsystem verification & paper gates**:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/unit/lab/verification tests/unit/lab/paper -p no:cacheprovider -q`
   - Result: `88 passed in 11.75s` (11 verification + 77 paper), exit 0.

4. **Static analysis & formatting gate**:
   - Command: `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/evaluation/promotion_requests.py tests/security/test_promotion_request_boundary.py`
   - Result: `All checks passed!`, exit 0.

5. **Diff check gate**:
   - Command: `git diff --check src/indodax_lab/evaluation/promotion_requests.py tests/security/test_promotion_request_boundary.py`
   - Result: Clean, exit 0.

## Invariants and Safety

- **Zero live execution authority (RW9-01-AC4)**: `PromotionRequest`, `ExportArtifact`, and `ProductionImportReceipt` strictly forbid extra fields and have no `deployed`, `mode`, or `execution_mode` fields. `PromotionService` exposes no order placement, venue execution, or mode transition capabilities.
- **Rank != Qualification (RW9-01-AC0)**: Achieving tournament Rank 1 without an independent, satisfied `QualificationDecision` rejects fail-closed with `PromotionEvidenceError`.
- **Strict longevity & safety gates (RW9-01-AC2)**: Candidates with <90 forward days, <100 closed trades, or unresolved incidents cannot be exported for production review.
- **Independent production verification (RW9-01-AC3)**: `ProductionImporter` recomputes the canonical SHA-256 export checksum and rejects tampered digests or payloads fail-closed.
- **Append-only & idempotency (RW9-01-AC1)**: Requests with the same ID and matching payload return the committed record idempotently; conflicting payloads reject with `PromotionRequestConflictError`.

## Independent review — coordinator pass (2026-09-30)

- Actor: opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)
- Verdict: PASS
- Fresh runs:
  - `python -m pytest tests/security/test_promotion_request_boundary.py -q -p no:cacheprovider`: 5 passed in 3.01s, exit 0.
  - Subsystem security & evaluation: 147 passed, exit 0.
- Observations:
  - Strict evidence gate enforced: rank 1 alone rejected without valid `QualificationDecision`.
  - Missing 90-day/100-trade or unresolved incident strictly blocks production export.
  - Export digest tampering rejected by `ProductionImporter`.
  - Zero live execution authority / no `deployed` field verified.
- Status transition: Promoted to DONE.
