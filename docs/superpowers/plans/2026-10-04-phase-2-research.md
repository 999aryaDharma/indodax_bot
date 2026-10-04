# Rencana TDD Fase 2 — Research: feed, unit, biaya, koreksi (AGENT)

Master: `docs/superpowers/plans/2026-10-04-gap-closure-master-plan.md` Fase 2.
Semua nama fungsi/path diverifikasi dari kode (eksplorasi 2026-10-04).

## 2.1 Entry point & unit yang benar (B2, H1, L4)

Fakta awal: `cli/shadow.py:69 _argument_parser`, `:85 run`
(`--poll-seconds :91`, `--max-cycles :92`, `--max-seconds :93`,
`--max-requests :94`; tanpa bound → `FEED_UNBOUNDED` exit 2 di `:183-199`;
dispatch `:177-178`; Research-only `:1,241-248`);
`cli/collect_market_stream.py:80 main`, `:116 _run`, `:122 PublicMarketCollector`
(public WS, `--dry-run`, append-only);
`orchestration/worker.py:63 ResearchWorker`, `:84 execute_steps`
(checkpoint pause pre/post `:130-146`, heartbeat `:104-121`),
`:228 resume_from_checkpoint`, `:184 _load_verified_checkpoint` —
TANPA `if __name__ == "__main__"` (file berakhir `:256`).
`deploy/lab-shadow.service:10` sudah cocok (`cli.shadow … run … --max-seconds 86400`);
`deploy/lab-collector.service:10` SALAH (`cli.collector` tidak ada);
`deploy/lab-worker.service:10` no-op (modul tanpa `__main__`/CLI).
`cli/schedule_research.py` (JOB-03) TIDAK ADA.

- RED test 1 (`tests/unit/lab/orchestration/test_worker_main.py`, baru):
  `python -m indodax_lab.orchestration.worker --help` exit 0 (ada `__main__`
  yang mem-parsing arg dan keluar bersih); kirim SIGTERM ke worker fiktif →
  berhenti di batas step, artefak parsial tidak pernah SUCCESS
  (status FAILED_RETRYABLE/BLOCKED_*, bukan SUCCESS).
- RED test 2 (`tests/unit/lab/cli/test_shadow_supervisor.py`, baru):
  loop `cli.shadow run` terbatas yang di-restart supervisor dengan backoff;
  satu writer via lease (instans kedua ditolak dengan alasan bernama);
  secret hilang → exit non-nol TANPA secret di stdout/stderr (assert redaksi).
- GREEN minimal: tambah `__main__.py`/guard + CLI tipis di
  `orchestration/worker.py` (reuse `ResearchWorker` + `resume_from_checkpoint`,
  tanpa logika baru); perbaiki `lab-collector.service` → `collect_market_stream`;
  perbaiki/konfirmasi `lab-shadow.service` (sudah benar — verifikasi via test
  statis path modul); `lab-worker.service` → entry point baru. Unit TIDAK
  di-deploy (tidak ada akses host tulis).
- JOB-03: buat `cli/schedule_research.py` tipis (parse jadwal → enqueue DAG
  via `orchestration/dag.py` yang ADA) ATAU ubah manifest + catat di Task 1.3.
  Putuskan satu; jangan dua-duanya.
- Gate: test baru RED→GREEN, `ruff check` path tersentuh,
  `E9,F63,F7,F82`, `compileall`, `git diff --check`.

## 2.2 Binding fee eksperimen (D1, H4)

Fakta awal: `backtest/costs.py:43 CostScheduleInterval`
(`:60 evidence_verified`), `:156 load_cost_schedule_table`,
`:165 lookup_cost` (point-in-time `:190`; unverified → `:193 UnverifiedCostScheduleError`);
`backtest/engine.py:93 lookup_cost` (maker = decision_ts else execution ts;
`:258 cost_schedule_set_id`); `contracts/workbench.py:199 ExperimentManifest`
(`:208 cost_policy_ref:ArtifactRef`); `backtest/result.py:53`;
`ledger.py:222 total_net_pnl`; `evaluation/trade_metrics.py:92 compute_gross_metrics`
(net hanya bila `fees={buy_rate,sell_rate,schedule_id}` else `GROSS` +
`UNAVAILABLE FEES_UNKNOWN`; `:139-154` satu schedule per trial, ESTIMATED).

- RED test 1: eksperimen dengan schedule `evidence_verified=false` → net PnL
  dan rank arena = `UNAVAILABLE` + alasan bernama (bukan angka fee tebakan);
  dengan fixture schedule terverifikasi → net dihitung, fee tepat sekali.
- RED test 2: `cost_policy_ref` (versi biaya) masuk identity hash manifest;
  ganti schedule → versi/identitas baru (eksperimen lama immutable).
- GREEN: bind di komposer/validator (reuse `lookup_cost` + `ArtifactRef`);
  JANGAN isi fee nyata (verifikasi = Fase 5/D1, pemilik).
- Gate: subsistem backtest+evaluation; label gross vs net diuji eksplisit.

## 2.3 Koreksi data berlubang (C1, C2, D5)

Fakta awal: ADX runtime `config.py:157 adx_period=14`,
`ta_processor.py:306 df.ta.adx(length=14)`, registry
`backtest/feature_replay.py:693 adx_14_1h` (kolom `:624 C09`, `store.py:133`,
dipakai `strategies/c09.py:48`); window 50-bar untuk ADX TIDAK ADA
(50 hanya `ema_slow`). M03 `models/m03_rf_regime.py:107` +
`labels/forward_regime.py:1`; M05 `labels/base_trades.py:1,11` horizon bars
vs `labels/triple_barrier.py:30 vertical_horizon=24h` (inkonsisten satuan).
Strategi `c01.py:33`, `c05.py:24`, `c09.py:24,55` hanya fail-closed None/NaN;
grep gap/missing/stale di `strategies/` NIHIL; gap handling hanya
`triple_barrier.py:101` + `feature_replay.py:validate_no_future_leakage`.

- C1 RED: replay 50-bar window vs registry feature → `adx_14_1h` runtime
  SAMA NILAI dengan registry dalam toleransi, ATAU beri
  `INSUFFICIENT_LOOKBACK` (warmup=null). Pilih: perpanjang window warmup
  ATAU rename + samakan definisi. Test paritas nilai.
- C2 RED: lubang data sintetis (bar hilang) → horizon M03/M05 dihitung dalam
  WAKTU (jam), bukan jumlah bar; hasil lama vs baru beda → version bump label
  + catat perubahan digest evidence.
- D5 RED (per strategi C01/C05/C06/C09): bar dengan gap di atas ambang →
  TIDAK ADA entri yang melintasi lubang (skip + alasan). Version bump strategi.
- Gate: perubahan semantik = version bump; digest berubah dicatat di handoff.

## 2.4 Producer bukti Qualification (D2, G3)

Fakta awal: TIDAK ADA producer fee/slippage sample, regime coverage, incident
history per kandidat. Terdekat generik: `paper/portfolio_shadow.py:146`
`estimated_fee_rate=0.003`, `:183 is_qualified`; `paper/portfolio.py:163`
"no fee accounting"; `evaluation/promotion_requests.py:87 qualification_refs`.

- RED: dengan data forward nyata (bukan seed) → producer menulis sampel
  fee/slippage + cakupan regime + riwayat insiden per kandidat dari
  `IncidentStore`; tanpa data → `UNAVAILABLE` (bukan angka).
- GREEN: modul producer kecil reuse store yang ada; JANGAN seed bukti palsu.

## 2.5 Compare & Sharpe (D3, D6; prioritas rendah)

Fakta awal: `web/research_api.py:926 compare_experiments` →
`web/research_services.py:472 compare`; Sharpe `evaluation/trade_metrics.py:27`
`MIN_SHARPE_DAYS=30`, `:41 _sharpe` gross-of-fees, UNAVAILABLE bila
<30d/tanpa timestamp/zero-variance; gate `evaluation/gates.py:254`.

- Panel Compare: tabel metrik + kurva ekuitas dari laporan eksperimen
  (reuse `trade_metrics.py`); Sharpe tetap berlabel gross.
- Gate: `npm run typecheck && npm test && npm run build` bila sentuh frontend.

## DoD Fase 2

Test RED→GREEN per task + subsistem; gate repo penuh untuk perubahan
ledger/risk/OMS/skema bersama (`python -m pytest -q`); ruff strict path
tersentuh + `E9,F63,F7,F82`; `compileall`; handoff + review independen;
GAP-REGISTER + manifest update; commit eksplisit, tidak push.
