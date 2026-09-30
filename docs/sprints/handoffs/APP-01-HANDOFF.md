# APP-01 — Research catalog and durable pipeline API

Status: REVIEW — implementation complete; independent review and serialized repository checkpoint pending.

## Identity and ownership

- Owner: Codex implementation worker `/root/app01_research_services`.
- Branch/worktree: `feat/app-01-research-services`, `D:/bot-trading/.worktrees/local-app-api`.
- Base: `0fe5ea212bf3c4f5939966ff159591c11b208485`.
- Code/test SHA: `832c267fc30b4f181d03cfcf1ac045cba5e2b1a5`.
- Reviewer: coordinator assigns independent reviewer; no self-approval claimed.
- Environment: Windows PowerShell 7, `C:/Users/User/miniconda3/envs/ML/python.exe`, Python 3.12, existing dependencies.
- Verified source: worker `src` through explicit `PYTHONPATH`, never root source. All fixtures use private temporary Research roots. No live account, credentials, runtime databases, network, ASUS, orders, merge, push or deployment.

## Delivered paths and composition

Owned implementation paths: `src/indodax_lab/web/research_api.py`, new `src/indodax_lab/web/research_services.py`, minimal public read additions in `data/dataset_registry.py`, `strategies/store.py`, `pipelines/registry.py`; dedicated `tests/integration/lab/test_local_research_services.py`, `tests/unit/lab/web/test_research_services.py`; this handoff. No shared manifest, shell, Production or engine edits.

Canonical local composition must explicitly inject its isolated owners:

```python
reader = ResearchReadRepository(
    dataset_registry=datasets,
    strategy_service=strategies,
    model_registry=models,
    pipeline_service=pipelines,
    service_backed=True,
)
app = create_research_app(reader, draft_repo=PipelineDraftRepository(service=pipelines))
```

Existing constructors remain usable. Omitting durable draft injection intentionally retains legacy in-memory behavior; startup/stack wiring is coordinator-owned follow-on work. Non-catalog collection readers retain their existing behavior. Experiment execution remains outside APP-01; no actual runner is supplied here.

Dataset reads use public exact `list_datasets`/`get`. Strategies use public `list_published`/verified `get` and component metadata. Models use `list_models` with independent registration, verification, compatibility and runtime eligibility flags; reads never call model loaders/predictors. Pipelines list verified published manifests and editable durable drafts, without executing or validating models on a read. Pipeline mutations use existing `PipelineService.create/update` validation and SQLite transactions; no additional persistence or schema.

## Frozen transport contract

- Published row lookup `id`: `artifact@<base64url(UTF-8 ArtifactRef.id)>@<base64url(UTF-8 ArtifactRef.version)>@<sha256>`, with base64 padding omitted. This is an opaque transport lookup only; `artifact_ref` preserves the original complete domain ref. `artifact_id` and `version` retain actual values. No immutable bytes or domain IDs are rewritten.
- Unregistered model objects use prefix `object@` with the same encoded ID/version/hash fields and `artifact_ref=null`; no fabricated published ref.
- Editable pipeline rows use `id=draft@<draft_id>`, actual `draft_id`, `revision`, `digest`, `manifest`, `pipeline_id`, `version`, `status=DRAFT`, `artifact_ref=null`. Published rows have `status=PUBLISHED`; published draft rows are omitted from the editable list. List/detail and reopen retain durable IDs.
- Clients treat `id` and cursor as opaque and URL-encode normally. Exact selected dataset lookup ID goes to both detail and coverage; coverage returns actual `dataset_id`, matching its exact `artifact_ref.id`. No latest-version alias is used.
- Dataset status is `REGISTERED`, with `verified=null` and `runtime_eligible=null`: catalog membership is not independent partition verification or runtime qualification. Actual lineage/quality report ref and timestamps remain inside `manifest`.
- Dataset coverage: actual requested start/end, `per_pair[pair]` actual start/end, bar count, duplicate count, missing intervals, quality report ref; `top_exclusions=null` and `untracked_error_rate=null` because these aggregates are not supplied by this owner. No invented zero, observation time or qualification.
- Absent/throwing/corrupt configured sources produce HTTP 503 `RESEARCH_SOURCE_UNAVAILABLE`; genuinely configured empty sources return AVAILABLE with an empty collection. Catalog-load error evidence is retained at the dataset owner and refused by its new public list method; legacy `get/find` behavior is unchanged.
- Draft create/get/update records preserve owner `draft_id/revision/digest/manifest`. Missing draft is HTTP 404; stale update is HTTP 409 `STALE_DRAFT_REVISION`. Invalid references or malformed JSON/YAML return safe HTTP 400 errors. A supplied nonexistent experiment draft reference rejects before creating an experiment even if another manifest is supplied.

## Acceptance and evidence

Commands below ran in the worker worktree; tests used the exact source bytes committed in code SHA above. `PYTHONPATH=D:/bot-trading/.worktrees/local-app-api/src`. `P` denotes the exact Python executable listed above, not an alternate interpreter.

| Gate | Command / result | Exit |
|---|---|---|
| Clean focused baseline | `P -m pytest tests/integration/lab/test_workbench_drafts.py tests/integration/lab/test_research_read_api.py tests/unit/lab/pipelines/test_pipeline_validation.py -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-baseline-escalated -q`: 21 passed, 1 warning | 0 |
| Initial RED | `P -m pytest tests/integration/lab/test_local_research_services.py tests/unit/lab/web/test_research_services.py -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-red -q`: 7 failed; missing-draft cases returned 200 rather than 404; service injection missing at public constructors | 1 |
| Draft navigation RED | `P -m pytest tests/integration/lab/test_local_research_services.py -k survives -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-draftlist-red -q`: 1 failed, 4 deselected; durable editable draft absent from catalogue | 1 |
| Malformed payload RED | Initial focused command: 3 failed, 7 passed; malformed YAML/list/node escaped safe HTTP validation | 1 |
| Catalog/encoding RED | Initial focused command: 2 failed, 9 passed; corrupt catalog falsely AVAILABLE empty, embedded percent encoding failed detail roundtrip | 1 |
| Final focused GREEN | Initial focused command with `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `OMP_NUM_THREADS=1`: 13 passed, 1 warning, 7.96s | 0 |
| Affected subsystem | `P -m pytest tests/integration/lab/test_local_research_services.py tests/unit/lab/web/test_research_services.py tests/integration/lab/test_workbench_drafts.py tests/integration/lab/test_research_read_api.py tests/integration/lab/test_dataset_registry_versions.py tests/unit/lab/pipelines tests/unit/lab/strategies/test_versioned_registry.py tests/unit/lab/models/test_model_registry.py -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-affected -q`: 69 passed, 1 warning, 11.99s; two later tests only extend corrupt-version and configured-empty evidence | 0 |
| Ruff | `P -m ruff check src/indodax_lab/web/research_api.py src/indodax_lab/web/research_services.py src/indodax_lab/data/dataset_registry.py src/indodax_lab/strategies/store.py src/indodax_lab/pipelines/registry.py tests/integration/lab/test_local_research_services.py tests/unit/lab/web/test_research_services.py`: All checks passed | 0 |
| Whitespace | `rtk git diff --check`, `rtk git diff --cached --check`: clean | 0 |

Acceptance names AC0–AC5 match the spec exactly in the two owned test files. Additional cases cover unsafe parser diagnostics, corrupt/version-invalid catalog refusal, genuine empty source, UTF-8/reserved-character version roundtrip, multiple versions, model orphans and visible durable draft navigation. No focused or affected test was skipped. The warning is existing Starlette `python_multipart` PendingDeprecationWarning.

Environment failures are not behavior RED: initial sandbox baseline temp access failed (1 passed, 20 setup errors; worktree basetemp retry also denied), then approved execution produced clean baseline. One later focused collection attempt failed loading SciPy `_lbfgsb` with “The paging file is too small for this operation to complete”; low-thread rerun passed all 13 tests. An initial digest assertion mistakenly compared pre-canonical presentation order; corrected to compare owner durable record, with no production workaround. Initial digest-tamper test could replace a final `0` with itself; corrected to always change the digest. Dataset registry generates a new ID on extension, so dataset tests select actual version rows rather than assuming UUID sort order; strategy tests cover same-ID multiple versions.

## Remaining gates and self-review

Full repository public-contract checkpoint is **not run** on this slice yet. Coordinator explicitly deferred broad gates after concurrent Node/Vite memory exhaustion, and will serialize the full required repository checks. This is an outstanding gate, not a hidden skip or passing evidence. Documentation planning validator and final independent exact-SHA review are also pending coordinator integration/review. Do not mark manifest DONE before those conditions close.

Self-review inspected the full owned diff and actual service flow. No new store/engine, private UI SQLite scraping, credential access, synthetic hashes or qualification added. Domain owners retain reference validation/CAS/canonical hashes. Mutation responses use the operation's own canonical manifest and returned ref, avoiding a concurrent later revision being mixed into that operation's response. Synthetic test artifacts remain only in local temporary directories and were not staged. Existing source/provider/license/cost/runtime/host/backup qualification remains external. No whole-application or real-data readiness claim.

## First review batch fix — F1 and F2

The coordinator reported comprehensive review CHANGES_REQUESTED on `af2b88f3f697098da664c5cb1e002cdc2c75d05a`: no Critical findings; two Important findings form the frozen blocking set. This is the single normal fix batch; delta verification remains independent and pending. Existing Starlette warning is deferred Minor evidence, not a new blocker.

Fix code/test SHA: `211df8379daea799639a49736fd610eac52f20f9`. Transport lookup IDs, domain refs, payloads and eligibility flags remain unchanged.

- F1: catalog loading now requires a mapping root and a present list-valued `entries`, before reading rows. Missing `entries`, non-list `entries`, array roots, corrupt JSON and incompatible versions retain `load_failed`; adapter reads return sanitized HTTP 503 rather than fabricated available-empty data or constructor AttributeError. Genuine empty configured catalogs still succeed.
- F2: durable draft adapter now distinguishes typed domain validation, missing-draft and stale/published-state errors from unexpected owner failures. Create/update storage failures return HTTP 503 `RESEARCH_SOURCE_UNAVAILABLE` without secret text. Existing validation HTTP 400, missing draft HTTP 404 and stale revision HTTP 409 remain covered by the regression/affected gates. Failure injection replaces temporary owning store methods, verifies responses and confirms the previously saved draft remains unchanged.

Low-thread environment throughout: worker `PYTHONPATH` as above, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `OMP_NUM_THREADS=1`; existing ML Python executable. No network/live state or runtime roots accessed.

- RED on reviewed production bytes: `P -m pytest tests/integration/lab/test_local_research_services.py -k 'corrupt_dataset or storage_failure' -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-fix-red2 -q` — exit 1, **5 failed, 2 passed, 9 deselected**, 1 existing warning. Missing entries and dictionary entries returned HTTP 200; array root raised AttributeError; failed draft create/update returned HTTP 400/500. An earlier test draft accidentally used catalog version `1` rather than actual `dataset-catalog-v1`; corrected before the reported RED to isolate missing-entries behavior.
- Combined focused + affected GREEN: same affected command listed earlier, with `--basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-fix-green` and low-thread environment — exit 0, **76 passed**, 1 existing warning, 9.87s, exact bytes committed in `211df837`.
- Focused GREEN on committed `211df837`: `P -m pytest tests/integration/lab/test_local_research_services.py tests/unit/lab/web/test_research_services.py -p no:cacheprovider --basetemp=D:/bot-trading/.worktrees/local-app-api/.test-tmp-fix-focused -q` — exit 0, **18 passed**, 1 existing warning.
- `P -m ruff check src/indodax_lab/data/dataset_registry.py src/indodax_lab/web/research_services.py tests/integration/lab/test_local_research_services.py`, `rtk git diff --check`, staged diff check — exit 0, clean.

No tests skipped in GREEN. Full repository checkpoint remains coordinator-serialized and was not run again. Self-review verified both accepted findings together; no additional scoped capability or authority introduced. Independent delta review must verify F1/F2 and adjacent touched contracts before acceptance.
