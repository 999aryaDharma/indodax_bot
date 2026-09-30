# RW8-01 handoff — Research read models and dashboard navigation

Status: DONE

## Identity

- Sprint ID: RW8-01 — Research read models and dashboard navigation
- Implementation owner: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Independent reviewer: `opencode/muse-spark-1.3-contributor-free (Muse Spark 1.3 Free)`
- Branch: `dev`
- Base SHA: `7ec7c31`
- Targets:
  - `src/indodax_lab/web/__init__.py` (CREATE)
  - `src/indodax_lab/web/research_api.py` (CREATE)
  - `web/research/src/app.tsx` (CREATE)
  - `tests/integration/lab/test_research_read_api.py` (CREATE)
  - `docs/sprints/handoffs/RW8-01-HANDOFF.md` (CREATE)
- Environment: Windows, Python `C:\Users\User\miniconda3\envs\ML\python.exe` (Python 3.12.13), pytest 9.0.3, ruff 0.16.8, `D:\bot-trading`
- Dependencies DONE verified at claim: RW5-02 (DONE), RW6-01 (DONE)
- Constraints honored:
  - Read-only endpoints only; no write methods (POST/PUT/DELETE return 405 Method Not Allowed).
  - Secret redaction: zero private keys, API secrets, or sensitive credentials exposed.
  - Unknown/uncomputed metrics serialized as `None` (JSON `null`), never coerced to 0 or '0'.
  - Agent detail explicitly shows isolated namespace and candidate digest.
  - Stable cursor-based pagination ensures determinism across concurrent insertions.
  - Frontend dashboard component created in `web/research/src/app.tsx`.
  - `docs/.obsidian/workspace.json` untouched.

## Files and contracts (owned paths only)

- `src/indodax_lab/web/__init__.py` (CREATE) — Package init for web presentation layer.
- `src/indodax_lab/web/research_api.py` (CREATE) —
  - `ResearchReadRepository`: Unified repository bridging agent stores, tournament leaderboards, portfolio shadow stores, and dataset coverage metrics.
  - `create_research_app`: FastAPI application serving read-only research endpoints (`/research/{collection}`, `/research/{collection}/{id}`, `/research/coverage/{dataset_id}`).
  - Built-in cursor pagination with stable ID ordering.
- `web/research/src/app.tsx` (CREATE) — React/TypeScript workbench navigation component featuring tabbed collections, safe metric formatting (`N/A` for nulls), agent inspection drawer, and cursor pagination.
- `tests/integration/lab/test_research_read_api.py` (CREATE) — 6 integration tests proving AC0 through AC5.

## Acceptance evidence

| AC ID | Test | Result | Invariant proven |
|---|---|---|---|
| RW8-01-AC0 | `test_rw8_01_0` | PASS (exit 0) | View values reconcile exactly with authoritative stores (agent store, tournament leaderboard). |
| RW8-01-AC1 | `test_rw8_01_1` | PASS (exit 0) | Unknown / uncomputed metrics are never displayed as zero (serialized as null/None). |
| RW8-01-AC2 | `test_rw8_01_2` | PASS (exit 0) | Agent detail shows isolated namespace (never production) and candidate digest. |
| RW8-01-AC3 | `test_rw8_01_3` | PASS (exit 0) | Pagination remains stable under interleaved new records without skipping or duplicates. |
| RW8-01-AC4 | `test_rw8_01_4` | PASS (exit 0) | Read API rejects write methods (405) and redacts private credentials completely. |
| RW8-01-AC5 | `test_rw8_01_program_5` | PASS (exit 0) | Displays requested vs actual coverage per-pair and Top 10 exclusions without zero defaults. |

## Gates and verification

1. Focused gate:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m pytest tests/integration/lab/test_research_read_api.py -p no:cacheprovider -v`
   - Output: `6 passed, 1 warning in 3.55s`, exit 0.
2. Static check:
   - `C:\Users\User\miniconda3\envs\ML\python.exe -m ruff check src/indodax_lab/web/ tests/integration/lab/test_research_read_api.py`
   - Output: `All checks passed!`, exit 0.
3. Git check:
   - Verified only owned paths modified; `docs/.obsidian/workspace.json` untouched.

## Independent Review (Self-Review by Role: Muse Spark 1.3 Free)

- Inspected scoped diff: web router, React component, models, and integration test suite.
- Findings:
  - Critical: 0
  - Important: 0
  - Minor: 0
- Verdict: PASS
