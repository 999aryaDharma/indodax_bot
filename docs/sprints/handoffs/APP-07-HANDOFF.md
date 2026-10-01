# APP-07 handoff — durable experiment dispatch seams

Status: DONE for scoped dispatch foundation. `/root/app07_independent_review` R1 delta PASS at `e2bb257` with12 focused checks;95 affected PASS. Joint exact `d2b2f25` independently PASS,2163 Python PASS6 explicit platform skips. Canonical runtime composition, durable HTTP/UI remain following units; no execution/fee qualification or whole-app completion. Earlier pending statements below are historical worker evidence.

## Consolidated R1 fix cycle

The comprehensive review at `3ec4fda89c9c5fb2287e21c49b7c90fab2a8998c`
accepted one Important blocker, APP07-R1. The frozen blocking set contains only R1.
Reviewer: `/root/app07_independent_review`; delta verification remains pending.

Corrected source/tests: `53bd61ac6bf936fd46a072e6c8393ac2e1c4c188`.
The minimal source change removes the two-line early return for an existing
same-experiment cancellation key. The key grants replay permission; the existing
cancellation loop verifies terminal truth or resumes queue fencing/catalog writes.
Completed cancellation remains idempotent, cross-experiment reuse conflicts, and
published SUCCESS remains uncancellable, including a published job whose catalog
has not yet finalized. No schema, queue API or framework changes were added.

R1 behavior RED at reviewed source `3ec4fda`:

`rtk pytest tests/integration/lab/test_experiment_dispatch.py -q --tb=short -k cancel_same_key`

Exit 1, **5 failed, 1 passed**. Four failures demonstrate reopen/same-key replay
after queue-fence or catalog-write interruption for PENDING and live RUNNING jobs;
the fifth demonstrates same-key replay bypassing terminal SUCCESS refusal. The
cross-experiment conflict case already passed. An additional adjacent case covers
queue-published SUCCESS before terminal catalog persistence.

Exact corrected-source affected GREEN (same ML Python/BLAS1 environment as below):

`rtk pytest tests/integration/lab/test_experiment_dispatch.py tests/integration/lab/test_experiment_lifecycle.py tests/unit/lab/orchestration/test_queue.py tests/integration/lab/test_execution_transaction_recovery.py tests/integration/lab/test_operational_recovery.py -q --tb=short`

Exit 0, **95 passed, no skips**, on committed source
`53bd61ac6bf936fd46a072e6c8393ac2e1c4c188`. The seven added cases verify resumed
cancellation, one catalog CANCELLED history event, unchanged attempt count, one
generation bump for a cancelled RUNNING lease, no extra generation bump on replay,
refused post-cancel execution, cross-experiment request conflict and published
SUCCESS refusal before/after catalog finalization.

`rtk ruff check src/indodax_lab/evaluation/experiment_service.py tests/integration/lab/test_experiment_dispatch.py` and `rtk git diff --check`: exit 0.
The initial evidence below remains provenance for the comprehensive review;
`53bd61ac6bf936fd46a072e6c8393ac2e1c4c188` supersedes its source verdict for delta
review only. Shared planning diagnostics, canonical composition/fees and the
coordinator-owned repository checkpoint remain pending and unchanged.

## Identity and scope

- Owner: `/root/app07_experiment_dispatch`.
- Worktree: `D:/bot-trading/.worktrees/local-app-experiment-dispatch`.
- Branch: `feat/app-07-experiment-dispatch`.
- Base: `0561694268d0cef08908954dbaa010489745dfa0`.
- Source/test SHA: `0cc192d99a6e6697f8d4fa7cdb9ac1561dd4ed29`.
- Dependencies RW3-01, JOB-01, RP-04 and DATA-07 were DONE at coordinator admission.
- Owned source: `src/indodax_lab/evaluation/experiment_service.py`.
- New evidence: `tests/integration/lab/test_experiment_dispatch.py`.
- Existing lifecycle tests, queue/kernel, schemas, HTTP/UI/startup and coordinator files remain unchanged.

## Changes and contracts

`queue_backtest` submits the deterministic existing LOW job and records QUEUED only
after durable submission. It never claims, resolves events/candidates or creates
trial state. Duplicate requests and a reopened service retain the job and attempt
budget. Interrupted submission/catalog publication is recoverable. A cancellation
that wins publication fences the submitted job, including the interval before the
catalog has recorded its job ID.

`run_queued_backtest` requires the existing owned job and queued lineage. It verifies
job type, experiment ID, payload identity and LOW class, then uses the existing
`rw3-runner` claim/fence and trial/publication implementation. It never submits.
Foreign live leases remain unchanged. Result bytes still precede fenced queue
publication and terminal catalog writes; a published result recovers without
reexecution. FAILED retries retain the same child IDs and prior attempts.
`run_backtest` composes these boundaries for existing callers.

The optional constructor `event_resolver(manifest, pair)` receives each trial's
persisted immutable evaluation ExperimentManifest. It takes precedence over the
legacy pair-only `event_source`. No HTTP/global-closure swapping was introduced.

Edit and clone rebuild and validate the complete merged manifest, including nested
references represented as model instances. Invalid operations preserve rows and
history. Pairs are canonical and unique. Validation publication compares both
observed status and manifest bytes; stale successful or failed validation cannot
overwrite an edit/cancel. Cancellation reloads after a competing catalog CAS,
fences the newly visible job and preserves the winning inputs.

## Behavior evidence

Environment: Windows PowerShell; installed
`C:/Users/User/miniconda3/envs/ML/python.exe` (Python 3.12.13).
All test runs set `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`,
`MKL_NUM_THREADS=1` and prepend the ML environment and Scripts directory to PATH.
RTK wrappers were available and used. Tests use temporary SQLite/data roots,
explicit fixture clocks/candidates/events and no network or runtime databases.

- Initial definitive RED on base `0561694`: `rtk pytest tests/integration/lab/test_experiment_dispatch.py -q --tb=short`, exit 1, **36 failed**. Missing public seams, invalid edit/clone persistence, stale validation publication and missing immutable event resolver were observed. An earlier 29-failure test draft was superseded by this run.
- Cancellation after INSERT regression: same focused command, exit 1, **35 passed, 2 failed** (one cancellation defect and one fixture whose static limit price did not depend on events). The fixture was corrected to make its intent price depend on the dataset event; the stale returned PENDING snapshot was corrected by reading durable job truth.
- Cancellation versus QUEUED catalog publication RED: same command, exit 1, **39 passed, 1 failed**; cancel incorrectly rejected an active queued state after losing CAS. Fixed by reloading/fencing before retrying.
- Nested forged ArtifactRef edit/clone RED: same command, exit 1, **40 passed, 2 failed**; instance validators were bypassed. Fixed by revalidating the full dumped merged manifest.
- Exact source SHA GREEN: `rtk pytest tests/integration/lab/test_experiment_dispatch.py tests/integration/lab/test_experiment_lifecycle.py tests/unit/lab/orchestration/test_queue.py tests/integration/lab/test_execution_transaction_recovery.py tests/integration/lab/test_operational_recovery.py -q --tb=short`, exit 0, **88 passed, no skips**. This was rerun after committing `0cc192d99a6e6697f8d4fa7cdb9ac1561dd4ed29`.
- `rtk ruff check src/indodax_lab/evaluation/experiment_service.py tests/integration/lab/test_experiment_dispatch.py`, exit 0.
- `rtk git diff --check`, exit 0.
- `C:/Users/User/miniconda3/envs/ML/python.exe docs/quality/validate_planning.py`, exit 1 on the source-identical handoff tree. Unchanged manifest/spec projections report status mismatches for AGENT-01, D01-01, D02-01, D03-01, D04-01, DL-01, DL-02, F01-01, F01-02, G01-01, L01-01, L02-01, R01-01, OPS-01, OPS-03, JOB-02, JOB-03, C12-01, S08-01, S09-01, QA-01, QA-02, RP-04, RP-05, RW3-01, RW4-01, RW5-01, RW5-02, RW6-01, RW7-01, RW7-02, RW8-01, PM-05, RW9-01, DATA-07, PM-07, PM-08, PM-09 and API-04. DONE-without-evidence diagnostics name RW6-01, RW7-02, RW8-01, RW8-02, PM-09, API-04 and UI-03. These are reported to the coordinator; shared projections are outside this slice's ownership and were not edited.

The new 42-case dispatch suite covers AC0–2: queue-only/reopen/duplicate execution,
missing-job refusal, malformed mutation/NaN/Infinity/capital/seed/ref/pairs,
successful and failed validation races against edit/cancel, two manifests sharing
a pair, submission interruptions on either side of INSERT, cancellation before/
after INSERT and catalog publication, foreign lease/job identity, failed retry,
execution cancellation, and artifact publication recovery. The existing nine
lifecycle cases preserve legacy execution/bootstrap/trade reporting behavior.

## Compatibility and remaining gates

- Legacy `event_source` and `run_backtest` remain supported. New canonical callers should use manifest resolution and separate dispatch/runner seams.
- Malformed pairs now reject at manifest construction/mutation rather than being persisted for a later validation report. This prevents invalid public edits/clones and duplicate child namespaces.
- Validation now rejects non-DRAFT state with `VALIDATE_REJECTED`; a concurrently changed state/input rejects publication with `VALIDATION_STATE_CHANGED`.
- Explicit execution refuses absent jobs (`RUN_JOB_MISSING`), unrecorded queue lineage (`RUN_JOB_NOT_QUEUED`) and foreign identity (`RUN_JOB_IDENTITY_MISMATCH`). Interrupted queue publication must first recover through `queue_backtest`.
- Current real dataset/component/policy byte resolution, runtime composition and fee qualification are **not proven**. Fixture resolution is test evidence only. FEES_UNKNOWN remains explicit; this slice adds no admission or execution authority.
- Full safe repository/release checkpoint is deferred to the coordinator's serialized integrated checkpoint by task instruction; it is not reported as PASS here.
- Independent comprehensive review of the committed scoped diff and this evidence remains required. No HTTP workflow, live runtime, deployment, push/merge or whole-application completion is claimed.
