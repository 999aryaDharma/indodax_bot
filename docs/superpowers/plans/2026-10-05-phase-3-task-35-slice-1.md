# Rencana TDD Task 3.5 slice-1 — J6-2 daily-stop latch manual (J6-RESOLUTIONS)

Alasan slice: kode (`allocation.py:876`) me-roll periode harian otomatis dan
TIDAK ada latch — bertentangan dengan keputusan J6-2 (tolak auto-reset;
latch dibuka hanya via approval eksplisit). Defect vs policy → perbaiki kini.
J6-4 (urutan deterministik) sudah cocok — kunci dengan test saja.

## Kontrak

1. `evaluate_portfolio` yang melihat `daily_loss >= max_daily_loss`
   mengunci `daily_stop_latched=true` + tanggal latch (durable via store
   bila ada). Roll tanggal pengukuran boleh jalan (pelaporan), latch tetap.
2. `assess_intent` menolak ENTRY saat latch: `approved=False`,
   `reason_code="DAILY_STOP_LATCHED"` (setelah cek floor breach).
   Latch = no-new-entry: EXIT (SELL) tetap eligible agar posisi selalu bisa
   dikurangi (Risk Policy §2). SELL tanpa posisi ditangani sizing biasa.
3. `approve_daily_stop_reset(*, reconciliation_healthy, unknown_count,
   approval_ref, as_of)` membuka latch HANYA bila: healthy True,
   unknown==0, `as_of` tz-aware UTC, `as_of.date() > latched_date` (hari UTC
   berikutnya atau lebih), approval_ref non-kosong. Selain itu raise
   `AllocationError` bernama (`DAILY_RESET_*`).
4. `resume_trading` menolak saat latch (`DAILY_STOP_LATCHED`).
5. Latch restore dari store saat restart (kunci `daily_stop_latched`,
   `daily_stop_latched_date` via `save_risk_state` kwargs baru).
6. J6-4: test mengunci urutan `(-priority, strategy_id, intent_id)`
   (`allocation.py:1376,1387` + `paper/portfolio_shadow.py:511`).

## Test (RED dulu)

- `test_daily_breach_latches_and_blocks_entries`: breach → latch true;
  assess intent → DAILY_STOP_LATCHED; roll hari berikut (tanpa approval) →
  latch TETAP; entries tetap ditolak.
- `test_daily_reset_requires_explicit_approval`: tanpa healthy / unknown>0 /
  hari sama / ref kosong → raise; dengan syarat lengkap → latch terbuka,
  entries boleh lagi.
- `test_daily_latch_survives_restart`: manager baru dengan store sama →
  latch tetap (temp DB).
- `test_resume_refused_while_daily_latched`.
- `test_deterministic_contention_order_locked` (J6-4).
- Regression: suite portfolio + paper terkait tetap hijau (perilaku lama
  yang sah dipertahankan; test yang mengunci auto-reset diam-diam = RED
  yang benar → perbarui dengan alasan J6-2 bila ada).

## Gate

Fokus → subsistem portfolio → `python -m pytest -q` PENUH (skema bersama/
ledger/risk/OMS tersentuh) + ruff strict + compileall + review independen.
