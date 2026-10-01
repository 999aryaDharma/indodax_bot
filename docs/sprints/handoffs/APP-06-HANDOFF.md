# APP-06 Workbench HTTP handoff

Base: `0561694268d0cef08908954dbaa010489745dfa0`.
Status: DONE for scoped draft operations. Owner: `/root/app06_workbench_api`; independent `/root/app06_independent_review` delta PASS at `ac1c7a8923133d734ba839a9aa8dbba80b6cf0aa`. Joint `d2b2f25` independently PASS,131 frontend/2163 Python PASS6 explicit platform skips,typecheck/build PASS and actual browser persistence/YAML/conflict/clone/publication/process-recovery. No runtime/whole-app/deploy qualification. Earlier pending statements below are historical worker evidence.

Coordinator integration: all five owned files copied from exact accepted ac1c7a8, canonical Git blob equality verified before this coordinator note. Root affected64 tests passed, zero skips, one existing multipart warning, exit0 in9.57s. Root preserves unrelated frontend/user WIP. Independent reviewer /root/app06_independent_review verified23 new regression cases; F1/F2 resolved in one batch, Minor operation fallback backlog. No whole-app/runtime/deploy qualification.

Added durable-owner-only validation, saved YAML export, exact-revision clone and immutable publication routes. Existing create/PATCH and legacy repositories remain unchanged. Validation returns actual owning report, canonical manifest and digest without saving. Resolver exception-bearing messages are replaced with their stable issue codes. New mutations reject booleans, strings, fractions and nonpositive revisions.

Actual paths: `src/indodax_lab/web/research_api.py`, `research_services.py`, `src/indodax_lab/pipelines/registry.py`, `tests/integration/lab/test_active_workbench_api.py`. The admitted registry seam compares revision and digest and inserts the clone inside its existing SQLite BEGIN IMMEDIATE transaction and RLock. Existing service publication and YAML parser are reused; no schema or dependency added.

Verification environment: Windows PowerShell, `C:/Users/User/miniconda3/envs/ML/python.exe`, OPENBLAS_NUM_THREADS=1 and OMP_NUM_THREADS=1. All evidence uses temporary owners; no network or runtime state.

- RED: ML python `-m pytest tests/integration/lab/test_active_workbench_api.py -q`; exit 1, three behavioral failures (missing routes returned 405/404).
- Initial GREEN: same command; exit 0, three passed.
- Final focused/affected: `rtk test <ML python> -m pytest tests/integration/lab/test_active_workbench_api.py tests/unit/lab/pipelines/test_pipeline_validation.py tests/unit/lab/web/test_research_services.py tests/integration/lab/test_local_research_services.py -q`; exit 0, 32 passed, no skipped tests.
- Legacy/integration: `rtk test <ML python> -m pytest tests/integration/lab/test_workbench_drafts.py tests/integration/lab/test_local_stack.py -q`; exit 0, nine passed, no skipped tests.
- `rtk test <ML python> -m ruff check` all four owned Python paths; exit 0. `rtk git diff --check`; exit 0.

Tests prove validation does not create drafts, YAML semantic identity, actual clone identity, stale same-digest fencing, cross-connection update between adapter read and clone, transaction rollback on insert failure, publication conflict preservation and reopening immutable publication. Absent owner, unknown draft, unsafe YAML and sanitized owner exceptions fail closed.

One attempted `rtk python -m pytest` accidentally selected system Python 3.14 and failed collection because yaml was absent; it is environment evidence only, not RED. Corrected to `rtk test` with explicit ML interpreter. Existing Starlette python_multipart deprecation warning appears on successful runs.

Optional structured create/PATCH errors were not added; legacy generic errors remain supported by the frozen contract. Full repository/release checkpoint and browser save/reload/conflict/validation remain root-owned integration gates. No self-DONE, frontend/startup/manifest/ExperimentService changes or push/merge/deploy.

## Consolidated review fix cycle — F1/F2

Reviewed source: `c240870e6c8e227c7a5182cfaf44b1174e2b0103`. Frozen Important findings F1/F2 are addressed in one batch; independent delta verification remains pending.

F1 moves canonical digest computation inside the existing sanitized input guard. Nonfinite JSON parameters (`NaN`, `Infinity`, `-Infinity`, `1e309`) now return HTTP400 `PIPELINE_MANIFEST_INVALID` without draft persistence. F2 uses one request-body dependency only for the new validate/clone/publish routes. Missing, malformed and nonobject bodies return the same sanitized400 without private payload reflection. Existing create/PATCH framework validation remains compatible; legacy string-body422 is explicitly checked.

Regression RED at reviewed SHA plus new tests: `rtk test <ML python> -m pytest tests/integration/lab/test_active_workbench_api.py -q`, exit1, 22 failed and six passed. Focused GREEN: same command, exit0, 28 passed. Final affected command adds pipeline validation, research services, local research services, workbench drafts and local stack test files; exit0, 64 passed, no skips. ML interpreter and BLAS thread limits remain as recorded above. Ruff on all three changed Python paths and diff-check pass. Existing python_multipart deprecation warning remains.

Nonblocking Minor operation fallback stays backlog; no unrelated capability added. Full repository checkpoint and browser gate remain root-owned; no full suite run in this cycle.
