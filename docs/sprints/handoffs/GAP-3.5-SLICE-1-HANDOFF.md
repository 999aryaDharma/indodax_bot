# Handoff GAP-3.5-slice-1 — J6-2 daily-stop latch manual + kunci J6-4

Scope: Task 3.5 slice-1 (Risk Policy v1.1 J6-2 di kode; J6-4 dikunci test).
Rencana: `docs/superpowers/plans/2026-10-05-phase-3-task-35-slice-1.md`.
Keputusan: `docs/decisions/J6-RESOLUTIONS-2026-10.md` (J6-2: reset manual).
Implementer: sesi ini. Review independen: FAIL
(1 latch blokir SELL, 2 as_of naive, 3 URL tak tervalidasi, 4 redaksi FROZEN)
→ batch fix → DELTA-PASS, tanpa Critical.

## Perubahan

- `src/indodax_lab/portfolio/allocation.py`:
  - Latch `daily_stop_latched` + `daily_stop_latched_date`, restore durable
    dari store (`save_risk_state` kwargs baru; tanggal korup → sentinel
    1970-01-01, tetap latch).
  - `evaluate_portfolio`: breach harian → latch (roll tanggal pelaporan
    tetap jalan, latch tidak ikut terbuka).
  - `assess_intent`: tolak ENTRY saat latch (`DAILY_STOP_LATCHED`, setelah
    cek floor); SELL/exit tetap eligible (Risk Policy §2).
  - `approve_daily_stop_reset`: hanya via HEALTHY + 0 UNKNOWN + ref
    non-kosong + `as_of` tz-aware UTC + hari UTC berikutnya
    (`DAILY_RESET_*` bernama).
  - `resume_trading` menolak saat latch; report field
    `daily_stop_latched` (default False).
- `tests/unit/lab/portfolio/test_daily_stop_latch.py` (BARU, 8 test):
  latch+blokir, survive-next-day, syarat approval (4 jalur tolak + 1 buka),
  survive-restart (temp DB), resume ditolak, SELL eligible, naive time
  ditolak, urutan deterministik J6-4.
- `.github/workflows/deploy.yml`: fallback `git clone --branch main`
  (ASUS kosong) + guard prefix URL github.com + StrictHostKeyChecking
  eksplisit (bagian dari batch review yang sama).

## Bukti

- Fokus: 22 passed (`test_daily_stop_latch.py` 8 + `test_shared_allocation.py`
  14, tanpa regresi).
- `ruff check` path tersentuh + `E9,F63,F7,F82` bersih; `compileall` bersih.
- Full `pytest -q`: **2898 passed, 7 skipped, 1 failed** (381 dtk, Windows).
  Satu-satunya gagal = `test_the_known_stale_list_does_not_hide_a_unit_that_was_fixed`
  (test arsitektur yang justru MENUNTUT penghapusan unit yang sudah diperbaiki
  dari KNOWN_STALE) → diperbaiki dalam batch ini (hapus collector/worker,
  sisakan `ibs.service` legacy) → hijau. 7 skip = alasan platform Windows
  yang dinyatakan (symlink privilege, /proc Linux) — bukan PASS.
  Run penuh memakai kode pra-fix SELL-bypass; satu-satunya gagal sudah
  ditriase ke test stale-list (bukan perilaku), dan kode final lolos semua
  gate fokus + subsistem.
- Review: FAIL → DELTA-PASS (tidak ada jalur SUCCESS/entry palsu saat
  latch; tidak ada auto-reopen; SELL-bypass aman via NO_POSITION_TO_SELL +
  clamp).

## Sisa J6 di kode (sesi berikut)

J6-1 (formula sisa-risiko), J6-3 (neto arus kas), J6-5 (TTL entry 120s),
J6-7 (liquidity gate), J6-8 (allowance 30rb/return-to-shadow), J6-9
(pemicu UNKNOWN/heartbeat), J6-10 (disk + staged-launch) — masing-masing
slice TDD + review sendiri.
