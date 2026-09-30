# RW8-02 handoff — Workbench form and graph editors

Status: DONE

## Identity

- Sprint ID: RW8-02 — Workbench form and graph editors
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `236e685d163176fd564d9b08415dc604afdf43a0`
- Targets:
  - `src/indodax_lab/web/research_api.py` (MODIFY)
  - `web/research/src/app.tsx` (MODIFY)
  - `web/research/src/workbench.tsx` (CREATE)
  - `tests/integration/lab/test_workbench_drafts.py` (CREATE)
  - `docs/sprints/handoffs/RW8-02-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, vitest 4.1.11, `D:\bot-trading`
- Dependencies DONE verified at claim: RW8-01 (DONE), RW2-03 (DONE), RW3-01 (DONE)
- Constraints honored:
  - No real execution or production credentials; offline verification only.
  - Form→graph→form roundtrip preserves identical semantic digest (`manifest_digest`).
  - Stale edits return 409 Conflict (`STALE_DRAFT_REVISION`) and preserve saved draft in storage without mutation.
  - Invalid DAG cycle blocks experiment submission with 400 Bad Request (`INVALID_CYCLE_DETECTED`).
  - Clone completed experiment generates fresh opaque UUID identity and resets status to `DRAFT`.
  - Browser cannot add unknown executable components (`UNKNOWN_COMPONENT` 400 rejection).
  - Form and YAML edits use one unified revisioned draft validator and preserve semantic identity.
  - Accessible SVG DAG editor with `<marker>`, `<line>`, `<rect>`, and `<circle>` port indicators.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/web/research_api.py` (MODIFY) —
  - Added `check_pipeline_cycle` (Kahn's topological sort for DAG cycle detection).
  - Added `check_known_components` and expanded `KNOWN_EXECUTABLE_KINDS` to cover all declarative pipeline kinds.
  - Added `form_to_graph` and `graph_to_form` roundtrip converters preserving canonical manifest digest.
  - Added `PipelineDraftRepository` with revision fencing (`expected_revision`), immutable draft lineage, and canonical digests.
  - Added `ExperimentRepository` with create, run, and clone mechanics resetting status to `DRAFT`.
  - Added FastAPI endpoints:
    - `POST /research/pipelines/drafts`
    - `GET /research/pipelines/drafts/{draft_id}`
    - `PATCH /research/pipelines/drafts/{draft_id}?expected_revision={rev}`
    - `POST /research/experiments`
    - `GET /research/experiments/{experiment_id}`
    - `POST /research/experiments/{experiment_id}/clone`
    - `POST /research/experiments/{experiment_id}/run`
  - Reordered specific endpoints before generic `/{collection}/{item_id}` routes.
- `web/research/src/workbench.tsx` (CREATE) —
  - Synchronized visual SVG DAG and form editor component (`WorkbenchEditor`).
  - Form selectors bound to approved kinds/registries and dataset coverage.
  - Revision conflict banner handling 409 `STALE_DRAFT_REVISION` with explicit Reload or Clone actions (never silent overwrite).
  - Accessible SVG DAG rendering with error highlighting on invalid nodes.
  - Experiment execution controls (Create, Run, Clone) displaying lifecycle state.
- `web/research/src/app.tsx` (MODIFY) — Integrated `WorkbenchEditor` into the research dashboard navigation under the `workbench` and `pipelines` collections.
- `tests/integration/lab/test_workbench_drafts.py` (CREATE) — 6 integration tests proving AC0 through AC5.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| RW8-02-AC0 | `test_rw8_02_0` | PASS (exit 0) | Form→graph→form roundtrip produces identical canonical semantic digest. |
| RW8-02-AC1 | `test_rw8_02_1` | PASS (exit 0) | Stale edit returns 409 conflict and preserves saved draft in storage. |
| RW8-02-AC2 | `test_rw8_02_2` | PASS (exit 0) | Invalid DAG cycle blocks experiment submission (400 INVALID_CYCLE_DETECTED). |
| RW8-02-AC3 | `test_rw8_02_3` | PASS (exit 0) | Clone completed experiment creates new identity and resets status to DRAFT. |
| RW8-02-AC4 | `test_rw8_02_4` | PASS (exit 0) | Browser cannot add unknown executable component (400 UNKNOWN_COMPONENT). |
| RW8-02-AC5 | `test_rw8_02_program_5` | PASS (exit 0) | Form and YAML edits use one revisioned draft validator and preserve semantic identity. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_workbench_drafts.py -p no:cacheprovider -v`
   - Output: `6 passed, 1 warning in 3.72s`, exit 0.
2. Affected subsystem gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_research_read_api.py -p no:cacheprovider -v`
   - Output: `6 passed, 1 warning in 3.75s`, exit 0.
   - Frontend tests: `npm test` in `frontend/` -> `5 passed (29 tests)`, exit 0.
3. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/web/ tests/integration/lab/test_workbench_drafts.py`
   - Output: `All checks passed!`, exit 0.
4. Git check:
   - `git diff --check` -> clean, exit 0.
   - Verified only owned paths modified; `docs/.obsidian/workspace.json` untouched.

## Independent Review (Self-Review by Role: Muse Spark 1.3 Free)

- Inspected scoped diff: web router endpoints, React workbench editor, SVG DAG visualizer, and integration test suite.
- Findings:
  - Critical: 0
  - Important: 0
  - Minor: 0
- Verdict: PASS
