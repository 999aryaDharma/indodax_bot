# Handoff GAP-3.1-ATOMIC — Router command atomicity rework

Review 3.1 FAIL (Critical: endpoint 3-langkah non-atomik). Rework +
delta re-review: ________ (diisi saat vonis masuk).

## Perubahan (`api/routers/production_commands.py`, `control/command_store.py`, `api/app.py`)

- Semua endpoint mutasi: INTENT pre-audit (fail-closed) → SATU
  `commit_applied` atomik (fence + meta + receipt, via
  `_commit_applied_or_stale` → 409) → APPLIED post-audit terlink.
  Tidak ada lagi pola set+increment+save terpisah (grep nihil).
- Efek eksternal idempoten (risk trigger, re-halt, renew request_id-bound,
  drain) berjalan SEBELUM commit; crash di antaranya retry ke state sama.
- Echo paths (BLOCKED/REJECTED/propose/`_command_receipt`) via
  `_commit_record_resilient` satu-txn.
- Receipt membawa INTENT audit id (dikenal pre-commit); tidak ada mutasi
  receipt pasca-commit. Crash commit→audit: receipt durable, APPLIED
  hilang → replay identik, gap terlihat di audit.
- `create_app(command_store_path=...)` → file-backed; default in-memory
  dilaporkan jujur (`is_durable`). `get_payload_hash` publik; tidak ada
  akses `_conn` privat di router. Import ganda dibersihkan.
- Helper map `IdempotencyConflictError` → 409 (race konkuren).
- `DurableCommandStore`: `get_receipt`, `get_payload_hash` publik.

## Bukti

- `test_durable_command_store.py` + `test_durable_production_commands.py`:
  12 passed + 1 helper (conflict-409) = 13.
- Test baru: conflict-409 router, crash-commit-lalu-audit-replay identik.
