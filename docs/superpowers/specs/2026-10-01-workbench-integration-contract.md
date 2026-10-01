# Active Workbench integration contract

Approved under CR-20260930-local-application-completion and the owner's full local completion goal. This corrective bridge reuses DONE RW2-03/RW8-02 owners; no execution identity, persistence engine, authority, resource budget or deployment change. Existing manifest fields and ArtifactRef remain normative. No new ADR needed for these presentation/adaptor seams. Experiments and historical-runtime composition remain separate following tasks, not silently dropped.

## Parallel ownership

APP-05 owns new active frontend Workbench/client/tests/scoped CSS only. APP-06 owns research_api.py/research_services.py and dedicated backend tests only. Root owns App/context/startup/manifest/integration, and integrates only independent code PASS. Legacy web/research/src editor is read for reuse, not modified or directly mounted with fabricated defaults. No overlapping writers.

## Sources and editing

Use actual catalog collection/detail/coverage interfaces for datasets, strategies, models and pipelines. Opaque row lookup IDs are not ArtifactRef IDs. Require exact returned ArtifactRef including schema_version; no zero hashes, guessed versions, BTC defaults or invented verified/coverage/fee labels. Empty/unavailable registry is explicit. Draft structure validation does not prove runtime eligibility, policy bytes, deploy qualification or profitability.

One PipelineManifest state drives native forms, YAML and accessible typed SVG graph. Reuse existing form/node/edge algorithms where correct, not a new graph library. Graph x/y layout stays local, never submitted in extra-forbid PipelineNode. User supplies missing immutable policy refs, or imports an existing manifest; don't make an executable template with fictional refs. The server's existing safe YAML import/export and canonical digest are authoritative. Unparsed YAML text can remain local unsaved input but must not be called saved/validated form state. Rejection preserves edits. Node-specific server issues are displayed where available, not guessed.

## HTTP contract

Browser prefix `/api/v1/research`; direct backend prefix `/research`. Existing POST `/pipelines/drafts`, PATCH `/pipelines/drafts/{id}?expected_revision=N`, GET `/pipelines/drafts/{id}` keep their envelopes and errors. A durable draft is `{draft_id,revision,digest,manifest}`; timestamps optional, never invented.

Add these owning-service seams in APP-06:

- POST `/pipelines/validate`, body `{manifest}` or `{yaml:string}`. Read-only validation, no new draft/revision. For a structurally parsed PipelineManifest return `{status:"AVAILABLE",data:{valid:boolean,errors:[{code,node_id,port,message}],resolved_refs:[ArtifactRef],evaluation_order:[string],manifest:PipelineManifest,digest:string}}`, using existing ValidationReport and canonicalizer/digest. `valid:false` is rejection evidence, not current runtime readiness. Syntax/schema failure returns400 with sanitized existing-style detail; missing durable owner503. Never execute/train/fetch.
- GET `/pipelines/drafts/{id}/yaml`: `{status:"AVAILABLE",data:{draft_id,revision,digest,yaml:string}}` from owning service export; unknown404, absent owner503.
- POST `/pipelines/drafts/{id}/clone`, body `{expected_revision:positive integer}`: compare current revision, then owning PipelineService.clone; return standard new draft envelope. Stale409, missing404; original preserved. A new draft identity is mandatory; draft version semantics remain owning-service behavior.
- POST `/pipelines/drafts/{id}/publish`, same body: PipelineService.publish with expected revision; return `{status:"AVAILABLE",data:{artifact_ref:ArtifactRef}}`. Immutable conflict409; stale409; invalid input400; owner failures503. Published pipeline is not a verified RuntimePlan or Production authority.

Current create/PATCH semantic validation failures retain compatibility detail `PIPELINE_MANIFEST_INVALID`; optionally add top-level `validation` with the owning report (`valid`, `errors`, `resolved_refs`, `evaluation_order`) using JSONResponse. Don't expose exception/private payload text. New UI must work with legacy generic400 as well as optional structured report. Reuse the existing durable adapter and catalog, no second storage or in-memory fallback for these new seams.

## UI actions

Export `WorkbenchPage` from the new feature; root mounts it after code PASS. Select/load actual pipeline drafts or import supplied YAML, edit identity/components/typed nodes/edges and view real dataset coverage. Validate calls the read-only endpoint. Save uses returned draft ID/revision, not guessed revision1. Conflict retains local edits and offers explicit Reload saved or Clone saved; no silent overwrite. YAML export/load preserves canonical form/graph identity. Clone/publish show actual returned identity; publication labels never imply qualification. No experiment Run button until its separately durable workflow is integrated.

## Required evidence and safety

RED/GREEN through real component/HTTP boundaries with fake network and temp stores; registry refs/unknowns, YAML/form/graph roundtrip, no layout in semantic payload, node errors, revision race/reload/clone, immutable publish/reopen, abort/late response fencing and failed mutations retaining edits. Focused plus affected subsystem/type/build/lint/diff; root integrates both accepted slices and executes actual browser save/reload/conflict/validation before final scoped DONE.

No live keys/private account/orders/ledger/state/host, arbitrary external pickle/code or filesystem paths from HTTP clients; no push/merge/deploy. Production/Research isolated. DESIGN.md and both themes/readable16px body maintained; dashboard.pen MCP read-only. Workers do not spawn reviewers or edit shared coordinator files.
