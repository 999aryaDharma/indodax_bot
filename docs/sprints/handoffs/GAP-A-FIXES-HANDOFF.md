# Handoff GAP-A-FIXES — Review 1.2 blocking set (A01, A03) + A04/A05/A08

Review: Task 1.2 FAIL (blocking A01 fail-open recon, A03 non-atomic fill).
Batch fix + delta re-review: ________ (diisi saat vonis masuk).

## Perubahan

- `control/pipeline.py` — A01: laporan rekonsiliasi absen kini memblokir di
  3 sites (`RECONCILIATION_UNKNOWN` di step, `RECONCILIATION_UNKNOWN` di
  execute, `CANNOT_PROMOTE_WITHOUT_RECONCILIATION` di promote). A08: gate
  integritas risk-state di jalur tulis (`RISK_STATE_UNVERIFIED`; engine
  tanpa metode = unverified = blokir; lenient-load + recovery design utuh).
- `execution/fill_ingestion.py` — A04: late fill pada order terminal
  mengonvergensi qty/rata-rata (state terminal dipertahankan, version-guard).
- `execution/ledger_store.py` — A05: `load_ledger` memverifikasi hash chain,
  bukan hanya snapshot sha.
- Test: `test_safety_batch_a.py` (7: absent-report ×3, corrupt-risk,
  chain-tamper-load, terminal-converge, kill-between-persist-sync
  exactly-once). Test lama yang mengunci defect diperbarui dengan
  healthy report (A01) dan mock verify (A08).
- A03: dua SQLite terpisah ⇒ satu transaksi lintas-DB mustahil; penutup =
  crash-recovery proof (kill di antara persist & sync → redelivery
  DUPLICATE_SKIPPED, satu posting, OMS konvergen).
- A09/A11/A12: tidak dikerjakan di batch ini (by-design / program riset /
  program registry) → backlog dengan justifikasi reviewer.

## Bukti

- Fokus: 7 passed; control+execution+risk 164 passed (tanpa regresi).
- Full gate + ruff: lihat laporan sesi.
