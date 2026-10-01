# APP-09 — Causal dataset reader handoff

Status: DONE for scoped causal reader. Independent `/root/app09_independent_review` comprehensive SPEC/QUALITY PASS at `d4ee8f984d182ce3c169f55ba43b324e12f92ebc`,111 tests4 explicit Windows symlink skips,Ruff/diff0. Coordinator canonical source/test matches and affected117PASS4skips1existing warning; exact integrated `30f33d1` full safe repository gate2213PASS6explicitplatformskips20warnings123.17s,exit0. Root implementation `5acedb7` preserves shared user WIP. This closes reader scope only, not runtime/fees/whole-app readiness. Earlier pending statements below are historical worker evidence.

Coordinator full command: ML Python3.12.13 `-m pytest -q -ra -p no:cacheprovider -p reviewed_slice_socket_deny --basetemp D:/bot-trading/.worktrees/local-app-integration/.pytest-causal-30f33d1-temp`,cwd isolated integration,PYTHONPATH isolatedsrc+ignored evidence workspace,BLAS/OMP/MKL/NUMEXPR1 and test-only credential placeholders. Fresh basetemp absence checked. No excluded tests or ordinary socket connections. Six skips: four byte-reader symlink cases and snapshot loop require unavailable Windows privilege1314; VmHWM smoke needs Linux/proc. Twenty warnings:1multipart,13sklearniprint,6intentionally malformed-input Pydantic serializer warnings. Exact raw log is retained in ignored evidence workspace `causal-30f33d1-pytest.log`; source unchanged during gate. Frontend unchanged since d2b2f25 131PASS/type/build, not claimed freshly rerun here.

Owner: `/root/app09_causal_dataset`. Branch: `feat/app-09-causal-dataset`.
Worktree: `D:/bot-trading/.worktrees/local-app-causal-dataset`.
Base: `d2b2f25ab562e8c6b9d1a80401f361fa66033442`.
Tested source: `3af77173e0d79fb057e2ac522b973a11335d6b5f`.
Admission: coordinator-owned APP-09 specification and exclusive task-7 brief; APP-08 and DATA-07 are DONE prerequisites. Shared specifications, manifest and projections remain coordinator-owned.

## Delivered scope

- `src/indodax_lab/data/selectable_collection.py`: new JSON array rows retain all existing event/open/close/o/h/l/c/v keys. The explicit `selectable-candle-v2` encoding adds the full actual CandleRecord JSON dump, original wire metadata and original row index. Event identity comes from actual ParseBatch.items/ParsedCandle rather than the CandleRecord, which has no source_event_id.
- `src/indodax_lab/data/dataset_candles.py`: additive `read_dataset_candles(registry, ref) -> tuple[ParsedCandle, ...]`. APP-08 verifies every exact partition byte before decoding; the reader validates the entire dataset before returning. Returned metadata binds exact dataset and partition ArtifactRefs.
- `tests/integration/lab/test_dataset_candles.py`: real collector, parser, registry and reopen evidence through fake public transport and temporary SQLite/files only.

The reader accepts complete v2 evidence for the existing Indodax source v1, candle schema 1.0.0 and dataset schema v1. It rejects duplicate JSON keys, unknown/missing encoding or fields, nonfinite/invalid Decimal values, non-UTC times, unclosed/low-quality candles, conflicting redundant fields, fabricated/duplicate event identity, incompatible source/epoch evidence, count/pair/timeframe/boundary disagreements, gaps and unordered/overlapping bars across partitions. Existing global CandleRecord validators are unchanged. Invalid decoder evidence raises a stable DatasetQualityError diagnostic without including raw payload values in the exception traceback.

## Verification evidence

Environment: Windows PowerShell, `C:/Users/User/miniconda3/envs/ML/python.exe`, `PYTHONPATH=src`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`. RTK was available; `rtk proxy` preserves exact evidence from the specified interpreter. No installations were required. Caveman, Ponytail, migration and TDD instructions were used. Repository risk-based gates and coordinator serialization override repeated full-suite work.

Baseline at base SHA, before owned code edits:

```text
python -m pytest tests/integration/lab/test_selectable_collection.py tests/integration/lab/test_dataset_partition_bytes.py tests/integration/lab/test_dataset_registry_versions.py -q
exit 0: 61 passed, 4 explicit platform skips
```

Behavior RED before writer changes:

```text
python -m pytest tests/integration/lab/test_dataset_candles.py -q
exit 1: 2 assertion failures
```

The actual fake-transport collector persisted an empty event and omitted actual available_at (`None` instead of `2026-04-11T00:00:00Z`). The event expectation was subsequently corrected to the existing parser's content-derived SHA identity before GREEN. This RED did not depend on an absent decoder import. A separate source-identity RED showed two expected no-rejection failures for fabricated event/epoch evidence before adding validation using the existing source identity helper.

Final gate at exact tested source `3af77173e0d79fb057e2ac522b973a11335d6b5f`:

```text
rtk proxy C:/Users/User/miniconda3/envs/ML/python.exe -m pytest tests/integration/lab/test_dataset_candles.py tests/integration/lab/test_selectable_collection.py tests/integration/lab/test_dataset_partition_bytes.py tests/integration/lab/test_dataset_registry_versions.py -q
exit 0: 111 passed, 4 explicit platform skips, 9.29 seconds

rtk proxy C:/Users/User/miniconda3/envs/ML/python.exe -m ruff check src/indodax_lab/data/dataset_candles.py src/indodax_lab/data/selectable_collection.py tests/integration/lab/test_dataset_candles.py
exit 0: All checks passed

rtk git diff --check
exit 0
```

All four skips are existing APP-08 symlink checks: three redirected-read cases and redirected-publication. Windows returned WinError 1314 because symlink privilege is unavailable. These checks are not claimed PASS. Existing Windows directory fsync is a documented no-op; no POSIX directory durability or multiprocess promise is introduced. The coordinator owns the serialized joint full-suite checkpoint after independent review; this handoff claims only the recorded focused/affected gate.

## Persistence and compatibility proof

The reopen test compares every returned CandleRecord with the actual collector batch, preserving Decimal values, actual UTC ingestion/availability, source, nullable quote volume/trade count and quality. Availability remains 100 days after candle time; it never becomes historical close-time availability. Returned identity and original epoch/row index remain exact. Repeating the v2 collection request performs no extra fetch and changes no partition bytes.

Legacy arrays remain immutable. A fresh collector resumes an existing legacy dataset with zero fetches and unchanged exact bytes. This reader explicitly rejects its absent v2 evidence. Reading or resuming legacy metadata never migrates, repairs or republishes it. Recollection requires an explicitly new registry version; no same-version overwrite is implemented. Later corrupt partition bytes reject before any decoded result returns. Existing APP-08 publication, path, manifest-integrity and registry recovery tests remain in the affected gate.

Forward path is additive new encoded rows. Rollback selects earlier compatible reader/code while retaining both old and new artifacts. Existing legacy readers still see their old array/keys. No contraction, data rewrite or destructive repair is part of APP-09.

## Boundaries and remaining review

No DatasetRegistry, shared contract, runtime, API, UI, startup, manifest or production-state edits. No network, private keys, running host, real orders/ledger/database changes. No invented quote volume, regime, liquidity, historical readiness or market/runtime qualification. The reader verifies evidence; it does not compile or execute experiments or confer eligibility.

The independent reviewer should inspect the entire owned diff once against APP-09 and its brief, report all observable blocking findings together, then use the repository's consolidated fix/delta-review policy. The coordinator records review identity, verdict, joint checkpoint and final status. No merge, push or deploy is authorized or performed.
