# CR — Complete active local application integration

Status: ACCEPTED for non-trading local implementation by owner /goal 2026-09-30. Owner separately approved guarded-control code/UI/tests on isolated sandbox runtime/database only. Live Production activation remains prohibited.

## Problem and evidence

LOCAL-APP-COMPLETION inventories real local gaps at 147197f. Active shell has six Research and four System placeholders. Existing domain services and detached editor are not connected; HTTP drafts/experiments are memory-only; missing draft accepted; run only relabels RUNNING; catalog/coverage/pair-batch/details are not fully wired. Production controls show guessed role/revision/IDs and have separate persistence/adoption defects. These justify corrective integration work, not rebuilding DONE domain services.

## Approved scope and impact

Reuse existing canonical services and JSON contracts; complete the active local UI, flows, isolated backend composition and evidence. Begin independently reviewable APP-01 catalog/durable pipeline API, APP-02 Research read UI and APP-03 System local read vertical slice. Later integration/lifecycle/detail units follow the same active goal and actual dependencies; admit before implementation. No DONE claim from placeholders or seeded qualification. Unknown source/time/cost/coverage remains explicit.

## Boundaries / architecture

No frozen authority change: Production app stays read-only; Research API executes only Research-owned domain operations in a separate process/root. Browser /research navigation is distinct from same-origin API /api/v1/research, proxied to isolated Research service. System local service reports only owned local diagnostics/injected source evidence; it never labels unknown ASUS/venue/backup state healthy. No source imports legacy live runtime, no writer credentials or unsafe deserialization.

Use isolated worktrees with exclusive owned paths for parallel workers. Root alone owns shared manifest/projections and shell/runtime integration. No git merge, push or deploy; reviewed local changes integrate only through explicit owned patches, preserving dirty user files.

Owner's subsequent live-data permission adds public, unauthenticated Indodax market/pair reads and existing-strategy shadow trials in isolated local Research state. This does not authorize real-money orders, private keys, modifying the running host, or adopting Research state into Production. Admit the bounded public-data/shadow slice with provider/rate/resource checks before starting long-running work; fetch all listed pairs does not mean concurrently activate all pairs/models. Keep actual source/time/cost eligibility and shadow-versus-live labels explicit.

At owner's request an independent session-bound review is scheduled for 2026-09-30 23:50 WITA (15:50 UTC). It checks remaining manifest entries and available local soak artifacts; no scheduler capability beyond the current session is claimed. Owner's claimed soak deadline is not verified PASS: duration, budgets, failures, isolation and recovery evidence remain required.

## Validation and completion

Behavior RED/GREEN, focused/affected integration gates, exact committed source and independent review; full release checkpoint after integrated flows. Platform skips and governance failures remain visible. Local run/user checklist and route/E2E matrix required. This CR does not certify external qualification or entire application completion.

## ADR assessment

Existing ADR-009/010/011/012 and frozen process/authority boundaries retained. Existing Research HTTP paths remain compatible; local development proxy uses a non-colliding browser API prefix. Any genuinely new identity/authority, worker resource budget, source-of-truth/schema or deployment change is escalated for a separate impact/ADR before implementation.
