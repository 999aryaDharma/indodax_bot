# Active local application integration design

Owner intent: complete all active local application flows before deploy, preserve safety and existing design, reuse DONE services, expose truthful states and produce test/review evidence. Scope and gaps are in LOCAL-APP-COMPLETION and accepted local-completion CR. This is architecture integration of existing subsystems, not permission to replace frozen architecture.

## Approach and alternatives

Chosen: thin adapters over canonical durable Research services, retained HTTP routes, active React shell and separate local service processes. This preserves identities and tests while exposing working flows. Rebuilding Research persistence/engines duplicates verified services and is rejected. Embedding Production and Research into one authority-bearing runtime conflicts with isolation and is rejected. Detached workbench behavior is reused selectively; its fake coverage/hash/default qualification shortcuts are not.

## First parallel wave

- APP-01: bind dataset/strategy/model/pipeline catalogs and durable pipeline draft validation to existing Research HTTP repository. Domain APIs gain only necessary read/list methods, not execution engines. Existing service validation resolves exact registry references; create/update/reload/restart retain revision/digest. Missing draft requests reject, never silently create default experiment. Experiment real lifecycle work is a later unit; no relabel-only runner is exposed as actual execution by canonical composition.
- APP-02: implement Research collection/detail/coverage reading in active frontend as dedicated feature/client files. Consume existing status/data collection shape. Handle loading, empty, unavailable, malformed/error/retry, abort/generation fencing, bounded cursor navigation and selected immutable ID detail. All registry identities/metrics/qualification flags come from backend. Shell route stitching belongs to coordinator integration, so parallel workers do not edit App/context/global CSS/Vite.
- APP-03: local System reader/backend and pure UI vertical slice in dedicated files. Diagnostics describe only the actual local API process and explicit injected feed/log/audit/config sources. Unknown Production/Research feed/ASUS/backup/clock qualification is UNAVAILABLE, not inferred. APIs remain GET-only, bounded, redacted, no arbitrary file reads or process management. UI reads these contracts and offers filters/retry/navigation, no fake monitors or dead actions.

## Shared transport contract

Research browser navigation /research/* is never proxied as API. Maintained frontend requests /api/v1/research/*; local Vite maps that prefix to isolated Research /research/*. Existing direct Research API consumers remain compatible. Collection success remains `{status, data: {collection, items, next_cursor, total_count}}`; detail/coverage success `{status, data}`. IDs/refs and specific metadata remain domain-owned. Unknown-source or read/validation errors use stable unavailable/HTTP error codes, not fake empty/verified data. Additive evidence fields can identify actual observations/revisions; market freshness is never inferred from registry read time.

System frontend prefix /api/v1/system/* goes to isolated local System API. It uses current API envelope/provenance vocabulary; local process identity is explicit and never Production trading authority. No new trading capability is introduced. Canonical Production /api/v1/production/* behavior/auth unchanged.

## Follow-on completion waves

After first wave reviews: integrate processes/proxies/shell; complete Workbench form/YAML/graph and real experiment execution/results/cancel/restart/clone/compare; bind candidate/agent/tournament/portfolio/promotion-request flows; complete Production read detail/history/approval/incident inspection; complete System owned-source evidence. Owner approved guarded Production control code/UI/tests in isolated sandbox only; live activation remains prohibited. Public Indodax reads and existing-strategy local shadow trials are separately permitted with bounded provider/resource admission and truthful costs/qualification. QuantOps transport needs a separate admitted CR, not arbitrary external execution.

Every follow-on slice receives spec/DAG ownership before code and independent review. The first-wave read pages are intermediate progress, not acceptance of the whole goal.

## Safety, source truth and UI

Separate processes/roots/databases and no Production credentials in Research/System. Tests use fake networks and temporary roots; synthetic sample data is visibly synthetic, never real-account authority or qualified strategy evidence. Optional EXTENSION/EXPERIMENTAL modules stay unactivated. No market fetch, heavy training, parameter sweep or scheduler admission from this first wave. Unknown resource/fees/provider state prevents qualification.

Impeccable Operate mode, existing DESIGN.md and read-only dashboard.pen visual authority. Reuse TablePage/evidence/error/facts/status components, local Geist and tokens. Both themes, normal-zoom readable rem type, keyboard and mobile states. No change to unrelated user WIP or replacement of design documents.

## Acceptance and review

Each slice proves its own behavior with RED/GREEN and relevant failure/restart/contract tests. Root integrates only reviewed owned changes without git merge/push/deploy. Cross-flow/browser tests verify direct routes/nav/back/forward, identity separation, rapid response races, stale/unavailable/recovery, artifact bytes and user workflows. Current full app is incomplete until all checklist rows and required evidence close. External gates and legacy governance evidence cannot be generated from local fixtures.
