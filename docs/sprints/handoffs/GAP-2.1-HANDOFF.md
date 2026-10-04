# Handoff GAP-2.1 — Entry point & unit yang benar (B2, H1, L4, JOB-03 CLI)

Scope: Task 2.1 master plan gap-closure. Implementer: sesi ini (owner).
Independent reviewer: subagent sesi `ses_ef934bffaffeGSYUn3cNHBdGFk`
(verdict awal FAIL R1/R2 → batch fix → DELTA-PASS, tanpa Critical baru).

## Perubahan

- `src/indodax_lab/orchestration/worker.py`: entry point `__main__` baru
  (`_parser`, `main`, `StepExecutor` Protocol, `register_step_executor`,
  `_record_failure`). Klaim satu job eksplisit (`--job-id`, `only_job_id`
  fencing); tolak tanpa mutasi: job tak dikenal (`JOB_NOT_FOUND`),
  tipe tanpa executor (`NO_EXECUTOR_FOR_JOB_TYPE`), training di ASUS
  (`ASUS_TRAINING_PROHIBITED` + guard engine); stop/SIGTERM → exit 0 tanpa
  SUCCESS (lease lapse → reclaimable); PAUSED engine dihormati; SUCCESS
  hanya via `complete_job` dengan artefak + sha256; semua kegagalan
  Tory tercatat retryable atau dilaporkan tak-tercatat (fenced).
- `src/indodax_lab/cli/schedule_research.py` (BARU): thin submitter JOB-03 —
  `derive_job_id` deterministik (window+snapshot+recipe+parameter kanonis) →
  satu baris queue; submit ulang = `ALREADY_SUBMITTED`; `--dry-run` tak
  menulis; tanpa keputusan evaluator (evaluator/admission di claim/run).
- `deploy/lab-collector.service`: `cli.collector` (tak ada) →
  `cli.collect_market_stream --data-root … --pair btc_idr` + catatan token.
- `deploy/lab-worker.service`: tambah argumen wajib entry point
  (`--queue-db/--checkpoint-dir/--worker-id/--host-profile ASUS/--job-id
  ${WORKER_JOB_ID}`) + catatan.
- `deploy/lab-shadow.service`: tak berubah secara fungsional (sudah benar:
  `shadow … run … --max-seconds 86400`); tambah catatan pola supervisi.
- Test baru: `test_worker_main.py` (14), `test_schedule_research.py` (5),
  `test_service_units.py` (3).

## Bukti

- Fokus+subsistem: 60 passed —
  `test_schedule_research.py`, `test_service_units.py`, `test_worker_main.py`,
  `test_queue.py`, `test_repeat_policy.py`, `test_shadow_run_cli.py`.
- `ruff check` path tersentuh: bersih. `ruff check src tests
  --select=E9,F63,F7,F82`: bersih. `compileall -q src`: bersih.
- Review: FAIL (R1 eksekusi tak-terbungkus, R2 fail_job tak-terjaga) → satu
  batch fix + 4 test regresi → DELTA-PASS.
- Units tidak di-deploy (validasi statis saja).

## Deviasi & risiko

- R5: jalur `ALREADY_COMPLETED` checkpoint lokal memercayai bentuk file
  tanpa ikatan recipe — keterbatasan engine pra-ada, di luar scope; dicatat,
  bukan blocking.
- Registry `_STEP_EXECUTORS` mulai kosong (fail-closed); pendaftarexecutor
  nyata = sprint dispatcher berikutnya (butuh keputusan evaluator G1 untuk
  penjadwalan berbasis evaluator).
- `dashboard.pen` (modifikasi eksternal) tidak di-stage/di-commit.

## Status GAP

- B2 CLOSED (unit menunjuk `collect_market_stream`; bukti: unit + test).
- H1 CLOSED-sebagian: unit benar + pola supervisi terdokumentasi; service
  long-running + bukti restart-supervisi tetap EXTERNAL (host).
- L4 CLOSED-sebagian: `__main__` + `schedule_research.py` ada dan dites;
  unit produksi + kualifikasi host tetap EXTERNAL.
