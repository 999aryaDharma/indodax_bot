# MCP-01 — QuantOps MCP stdio transport

## Metadata

Status: REVIEW

Priority: P2 | Type: integration | Domain: research-workbench | Portfolio: CORE

Implementation Owner: agent sessions (see handoff/evidence) | Independent Reviewer: UNASSIGNED (pending independent merge review)

Recommended Branch: `feat/mcp-01-quantops-mcp-stdio-transport`

Requirements: FR-21 | Legacy tasks: none

External gates: No activation implied; data/policy validity and G0-G7 still apply.

Implemented; not independently merge-reviewed. REVIEW means: the code and tests exist in the repository (paths below), nothing here is DONE until an independent reviewer passes it and the owner authorizes the merge.

## Goal

An MCP client can call the existing allowlisted QuantOps read tools over stdio.

## Why This Sprint Exists

CR-20261007 required a separate transport decision; CR-20261022 §5 approved stdio and it shipped with PM-10 without its own sprint.

Recorded after the fact (audit 2026-12-10, finding I3): the manifest did not describe this work.

## Depends On

- RW7-01 — Read-only QuantOps MCP boundary

## Unlocks

No mandatory dependent sprint.

## Required Reading

- `AGENTS.md`
- `docs/production/FROZEN-SYSTEMS.md`
- `docs/production/research-workbench/QUANTOPS-MCP.md`
- `docs/decisions/CR-20261007-quantops-mcp-transport-and-console-gaps.md`

## Current Context

Committed with the PM-10 batch; read tools only. `mcp/mutation_tools.py` (RW7-02) is not exposed over this transport.

## In Scope

- `mcp/stdio_server.py`

## Out of Scope

- network transports
- mutation tools
- any Production capability

## User / Actor Behavior

The owner/operator uses the capability through the entry points and pages named in Planned Files; no agent action beyond what the contract states.

## Functional Requirements

Newline-delimited JSON-RPC 2.0 on stdin/stdout; tools/list and tools/call map onto the read dispatcher; no new tool, no mutation, no Production reach; every call audited (redacted) to <research_root>/mcp/audit.jsonl; 256 KiB cap.

## Domain Rules / Invariants

- Decimal money, UTC timestamps, closed bars only; unknown is never zero.
- Fail closed with a named reason; no silent default.
- Research never acquires Production credentials or write capability.

## Architecture / Design Contract

Keeps the existing layering (`data -> features -> strategy/model -> portfolio -> risk -> OMS -> venue`); architecture tests in `tests/architecture` must pass.

## Planned Files / Artifacts

- `src/indodax_lab/mcp/stdio_server.py`
- `tests/unit/lab/research/test_mcp_stdio_server.py`

## Interfaces & Contracts

Newline-delimited JSON-RPC 2.0 on stdin/stdout; tools/list and tools/call map onto the read dispatcher; no new tool, no mutation, no Production reach; every call audited (redacted) to <research_root>/mcp/audit.jsonl; 256 KiB cap.

## Data / Persistence Impact

Only the stores named by the contract; no migration of live state; tests use temporary roots.

## API / External Contract Impact

As named in Planned Files; no new venue write path beyond the contract.

## UI / UX Behavior

UI changes only where Planned Files name frontend files; otherwise none.

## Implementation Steps

Already implemented. Reviewer: read the contract, run the Required Tests, then check the invariants against the code in Planned Files.

## Required Tests

| Criterion | Test | Behavior |
|---|---|---|
| MCP-01-AC0 | `tests/unit/lab/research/test_mcp_stdio_server.py::test_initialize_list_and_call_map_onto_the_read_dispatcher` | initialize, tools/list and tools/call map onto the read dispatcher |
| MCP-01-AC1 | `tests/unit/lab/research/test_mcp_stdio_server.py::test_forbidden_and_unknown_tools_are_errors_not_actions` | Forbidden and unknown tools are errors, not actions |
| MCP-01-AC2 | `tests/unit/lab/research/test_mcp_stdio_server.py::test_unwired_services_answer_unavailable_never_invented` | Unwired services answer UNAVAILABLE, never invented data |

## Failure / Edge Cases

Missing or stale input, partial data, restart and replay: each must fail closed with a named reason (see tests).

## Security / Privacy / Safety

No credentials in Research, logs or artifacts; no withdrawal capability. Security-critical: touches the real-money path; independent review is mandatory.

## Concurrency / Idempotency

One writer per store; retries never duplicate a financial effect.

## Performance Constraints

Must fit the ASUS co-tenant budget; no unbounded loops, queues or retries.

## Observability

Named reasons in logs/evidence; nothing reported as zero when it is unknown.

## Migration / Backward Compatibility

Logic changes are new versions; old evidence is not relabelled.

## Rollback / Recovery

Revert the listed files; stores written by this work are append-only or versioned, so a rollback leaves evidence intact.

## Acceptance Criteria

| Criterion | Behavior |
|---|---|
| MCP-01-AC0 | initialize, tools/list and tools/call map onto the read dispatcher |
| MCP-01-AC1 | Forbidden and unknown tools are errors, not actions |
| MCP-01-AC2 | Unwired services answer UNAVAILABLE, never invented data |

## Definition of Done

Independent merge review PASS recorded in a handoff/evidence entry, Required Tests green on CI (Python 3.11 Linux), strict ruff on touched modules, owner authorization to merge.

## Reviewer Checklist

- Contract matches the code in Planned Files.
- Required Tests exist and pass.
- No Production credential or write capability reachable from Research.
- No REVIEW item is reported as DONE or production ready.

## Commit Guidance

Stage explicit paths only (never `git add -A`; `dashboard.pen` is external). Do not push to `main`.

## Handoff Requirements

The reviewer records the verdict, commit SHA and test commands in `docs/sprints/handoffs/MCP-01-HANDOFF.md` before any status change.

## Ready-to-Run Implementation Prompt

Review MCP-01 (QuantOps MCP stdio transport): read the Required Reading, run the Required Tests, verify each Acceptance Criterion against Planned Files, and report Critical / Important / Minor findings per AGENTS.md. Do not implement new scope.
