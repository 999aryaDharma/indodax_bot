# Handoff GAP-5-G5 — Smoke view-only G5 disiapkan (J3 tetap BLOCKED)

Scope: Fase 5 prep (skrip + runbook, dites lokal; TIDAK dijalankan ke venue
nyata). Implementer: sesi ini. Review independen: FAIL (2 blocking: pairs
kosong → ok palsu; ValueError/OSError → traceback) → batch fix + 3 test
regresi → DELTA-FAIL (mkdir di luar try) → 1 baris fix → DELTA-PASS.

## Perubahan

- `scripts/g5_view_only_smoke.py` (BARU): smoke read-only —
  `get_account_snapshot` (skew jam, recvWindow), `get_open_orders` per pair,
  `get_trade_fills` (kemunculan komisi per fill). Kunci hanya dari env
  (`INDODAX_VIEW_API_KEY/SECRET_KEY`); kunci trading
  (`TRADING_CREDENTIAL_NAMES` dari `read_sources.py:17`) ditolak sebelum
  client dibangun; pairs divalidasi (`PAIRS_REQUIRED`); semua kegagalan
  ber-envelope JSON (auth → exit 2, baca → exit 1); secret tak pernah
  dicetak/disimpan (hanya `key_present: true` + count).
- `tests/unit/lab/cli/test_g5_smoke.py` (BARU, 8 passed): transport palsu,
  tanpa network. Meliputi: kredensial hilang, trading key ditolak tanpa
  echo, happy path + evidence tanpa secret, auth 401 → exit 2, pairs
  kosong/malformed tanpa venue call, write failure ber-envelope, client
  tanpa metode tulis.
- `docs/runbooks/G5-VIEW-ONLY-SMOKE.md` (BARU): prasyarat, perintah run,
  isi evidence, tabel exit.

## Bukti

- 8 passed (`test_g5_smoke.py`); `ruff check` bersih pada skrip + test.
- Review: FAIL → DELTA-FAIL → DELTA-PASS (3 putaran, tanpa Critical).

## Status GAP

- J3 tetap `BLOCKED(owner:view-key)`: skrip SIAP dijalankan dalam satu
  perintah saat kunci view-only + allow-list tiba; belum ada bukti venue
  nyata. D1 (fee evidence dari fill real) ikut menunggu hasil smoke ini.
