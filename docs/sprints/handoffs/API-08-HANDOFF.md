# API-08 handoff — operational read composition

Implementation code SHA: `69b040a2590c0774cfaa29bd8b00cd59c5c8aa5f`; base `8f35afba45ae547fa731b6fd3f71824834221cb0`.
Owner: /root. Independent review: /root/operational_read_reviewer; scoped delta PASS on fix SHA147197fb77386ddddaeb3ba63267b714cda8bd69. Local API-08 DONE does not complete the overall app goal.

## Scope and contracts

Canonical Production composition forwards existing mode/OMS/risk objects unchanged. Namespace-bearing non-Production owners are rejected before constructing the account client. Mode/risk objects without namespace remain trusted internal owner injections; this is not proof of actual host isolation. No writer is constructed; no automatic database paths or providers are invented.

Four optional callbacks return existing reconciliation/release/fills/audit views. Exact expected source identity, nonempty revision, aware observation timestamp and explicitly FRESH evidence are required. Observation age is recalculated after callback; future/naive/stale evidence fails closed. Unavailable payloads are stripped; errors return stable codes without raw exception details. Operational revisions participate in aggregate snapshot identity. No new HTTP schema or command authority.

ExecutionStateStore restoration reuses existing hash-chain verification under a mode=ro/query_only consistent transaction for API reads. Default restore behavior remains unchanged for existing writer callers. Missing databases fail instead of being initialized. SQLite WAL read coordination can require sidecars and must be qualified on the actual host; no immutable mode that would ignore pending WAL is used.

## Evidence

Python: `C:/Users/User/miniconda3/envs/ML/python.exe`, existing ML environment, Windows.

- RED: `-m pytest tests/unit/lab/api/test_production_read_models.py -k operational -q -p no:cacheprovider`: seven behavioral failures from ignored readers.
- RED: `test_execution_read_connection.py`: missing read_only contract; database already existed, not import/environment failure.
- RED: unknown-freshness regression: AVAILABLE incorrectly returned instead of UNAVAILABLE.
- Subsystem: `-m pytest tests/unit/lab/api tests/integration/lab/api tests/architecture -q -p no:cacheprovider`: 67 passed before additional unknown-freshness regression, exit 0.
- Repository: `-m pytest -p offline_gate -p no:cacheprovider -q --tb=line`: 2001 passed, 2 skipped, 14 warnings, exit 0. Temporary offline fixture blocks TCP connections except Windows asyncio's internal socketpair on its generating thread. Initial guard was too broad and produced 71 failures/1929 passes; traceback showed socketpair blocked. Only guard changed; repeat passed. Final source differs afterward only by formatting.
- Skips, not PASS: Linux /proc VmHWM smoke; symlink test WinError 1314. Qualification requires the corresponding target environment.
- Ruff scoped seven Python files: exit 0; `rtk git diff --check`: exit 0.
- Planning validator: exit 1 from existing status/evidence inconsistencies; API-08 introduced no validation findings. No historical evidence/status fabricated or silently repaired.

All tests use fake providers and temporary databases. No live account request, credential inspection, runtime-state mutation, deployment, merge or push.

## Deviations / rulings

- Current dev checkout retained as approved plan and coordination protocol require preserving dirty UI changes.
- Added read_only connection flag in execution/state_store.py after discovering restore configured WAL. Reuse existing restoration; no duplicate ledger reader.
- Operational source identity is exact existing per-resource identity, stricter than merely accepting any production.* label.
- Internal goal tool retains unfinished BLOCKED state and rejects replacement; user resumed work, so implementation continued without falsely marking the goal achieved.

## External gates and remaining scope

Actual ASUS composition must supply verified Production owners/callbacks; repository constructor support is not proof they are wired on the deployed system. Existing API authentication/isolation gate remains. QA-03 soak/incident evidence and PM-06 promotion gates remain incomplete. Full project readiness is NOT READY; two platform test gaps and existing governance validation failures are explicit.

UI redesign/font/single-snapshot changes remain the preserved local worktree from the earlier task. Their separate handoff records scoped UI review and captures; this backend commit does not claim to commit or certify unrelated user frontend changes.

## Comprehensive review and frozen blocking set

Reviewer `/root/operational_read_reviewer` reviewed exact range `8f35afba45ae547fa731b6fd3f71824834221cb0..c664822237937a5c90e08304499ac0125262810d`: CHANGES_REQUESTED, one Important finding, zero Critical or other blockers. F1: Python-mode auxiliary view validation permitted unserializable fills/audit objects; later router JSON serialization broke the entire snapshot. Reviewer independently ran 68 API/architecture tests, exit 0, and diff check.

F1 fix validates JSON-mode serialization inside the existing caught auxiliary boundary. Parametrized authenticated endpoint regression for fills/audit demonstrated RED: both raised PydanticSerializationError. GREEN: 70 API/architecture tests, exit 0; response HTTP 200, corrupt resource UNAVAILABLE with stable reason, fake account called once and UNKNOWN OMS order preserved. This is the single normal fix cycle; no unrelated implementation edits.

Latest UI worktree gate: 42 tests, typecheck/build exit 0 including new reconciliation contract assertions. No rendering changes. Task-2 evidence applies to preserved uncommitted frontend bytes, not a committed UI SHA.

Temporary full-suite offline guard SHA256: `d38980f78230bc3673a589d54353ee9b2a85e729017412f23d3b5df93f3a3d89`. Full-suite 2001-pass record predates F1; final fix requires scoped delta and repeat release gate before claiming current full-suite evidence.

Delta review independently PASS on `147197fb77386ddddaeb3ba63267b714cda8bd69` against c664822; 31 offline tests and scoped diff-check exit 0, no remaining frozen or fix-induced blockers. F1 closed in one batch. Actual host/WAL wiring, platform skips, QA-03/PM-06, governance failures and uncommitted UI remain outside that verdict. Root coordinator records API-08 DONE with this exact evidence; owner-expanded whole-local-app goal is tracked separately in LOCAL-APP-COMPLETION.
