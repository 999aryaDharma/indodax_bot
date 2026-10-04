# Rencana TDD Fase 1 — Tata kelola & review (AGENT)

Master: `docs/superpowers/plans/2026-10-04-gap-closure-master-plan.md` Fase 1.
Tujuan: A1, A2, J8, N2, N3, A5 (sebagian). Semua nama fungsi/path di bawah
sudah diverifikasi dari kode (eksplorasi 2026-10-04), bukan tebakan.

## 1.1 Commit register + CLAUDE.md (docs-only)

Lingkup: `docs/implementation/GAP-REGISTER.md` (baru, untracked),
`CLAUDE.md` (modifikasi), `docs/superpowers/plans/2026-10-04-gap-closure-master-plan.md`
(baru), `docs/decisions/OWNER-DECISIONS-2026-10.md` (baru, dari Fase 0).
JANGAN sentuh `dashboard.pen` (modifikasi eksternal, biarkan).

- Gate: `C:/Users/User/miniconda3/envs/ML/python.exe docs/quality/validate_planning.py`
  (ekspektasi: diagnostik lama ±44 tetap, tidak bertambah dari file baru) +
  `git diff --check`. Stage eksplisit per path. Tidak push.

## 1.2 Review independen rentang dev (A1, J8)

Aturan: reviewer ≠ implementer; review komprehensif pertama (AGENTS.md);
Critical/Important memblokir; Minor → backlog; satu batch perbaikan lalu
re-review delta.

- Daftar: `git log main..dev --oneline` (~40 commit; ekor `f1e76bc`).
  Kelompok: approvals/arenas/feed CR-20261002, ADR-015 gate
  (`control/model_gate.py` + `runtime/candidate.py:274-276 CANDIDATE_DIGEST_MISMATCH`),
  sandbox (`runtime/model_sandbox.py`), escalation
  (`control/incident_escalation.py`, `control/approval_telegram.py:34-35,405`),
  strategi Phase 5 (`strategies/c01.py:33`, `c05.py:24`, `c09.py:24,48,55`,
  `store.py:133`, `backtest/feature_replay.py:624,693`),
  model M03/M05 (`models/m03_rf_regime.py:107`, `labels/forward_regime.py:1`,
  `labels/base_trades.py:1,11`), fix `f1e76bc`.
- J8: verifikasi ulang A01–A16 `CURRENT-STATE.md:48-64` terhadap:
  A01 `control/pipeline.py:230-252,684-686,891-895`; A02 `cli/reconcile.py:114,232`;
  A03–A04 `execution/fill_ingestion.py:25,35,171-176` + `execution/state_store.py:925`
  + `execution/oms_store.py:307,316`; A05 `execution/ledger_store.py:129,244`;
  A06 `control/mode.py:27,29` + `control/pipeline.py:80,900-901`;
  A07 `cli/kill_switch.py` + `risk/engine.py:118-122`;
  A08 `risk/engine.py:127-141`; A09 `execution/order_router.py:50,74,194`;
  A10 `portfolio/constructor.py:5,397,417`; A11 `paper/live_shadow_engine.py` +
  `paper/live_feed.py:98 BoundedShadowFeed`; A12 tabel registry Tabel:14;
  A13 `strategies/base.py:126`; A14 `deploy/release-lab.sh`;
  A15 `deploy/lab-shadow.service` + workflow deploy; A16 manifest `:1-6`.
  Tiap butir: `CLOSED(bukti file:line/test)` atau `OPEN`.
- Output: `docs/sprints/handoffs/REVIEW-dev-range-HANDOFF.md`.
- Perbaikan satu batch → gate: test fokus → subsistem → penuh
  `python -m pytest -q` + `ruff check` path tersentuh +
  `ruff check src tests --select=E9,F63,F7,F82` + `compileall`.

## 1.3 Perbaiki manifest (A2; single-writer)

File: `docs/sprints/sprint-manifest.json` (klaim via protocol bila ada
pemegang lain; satu penulis).

- APP-12 (`:14037-14101`) & APP-13 (`:14104-14185`): status DONE tanpa key
  `files`, tanpa AC mapping (APP-13), evidence handoff ada
  (`docs/sprints/handoffs/APP-12-HANDOFF.md`, `APP-13-HANDOFF.md` klaim
  62py+113/137fe PASS). Perbaikan: tambah `files` aktual dari handoff
  (verifikasi tiap path ADA), atau turunkan status dengan alasan + jaga bukti.
- Sprint file-tak-ada (ganti dengan file nyata atau tandai ulang, jangan
  hapus bukti): UI-01 (`frontend/src/app/Shell.tsx`, `ContextSwitcher.tsx`
  TIDAK ADA; dir hanya `App.tsx`/`status.tsx`); ML-04 (`models/trainer.py`
  TIDAK ADA — yang ada `training_service.py`/`registry.py`;
  `cli/train_model.py` TIDAK ADA); JOB-03 (`orchestration/policies.py` dan
  `cli/schedule_research.py` TIDAK ADA — yang ada `orchestration/dag.py`,
  `curator_policy.py`, `jobs.py`, `queue.py`, `resources.py`, `worker.py`,
  `maintenance.py`); SHADOW-01 (`paper/runner.py` TIDAK ADA — yang ada
  `contracts.py` + `live_feed.py` + `live_shadow_engine.py` + `shadow_store.py`
  + `tournament_service.py` + …); SHADOW-02 (`paper/reconciliation.py` TIDAK
  ADA — yang ada `execution/reconciliation.py` + `portfolio.py`).
- Gate: `validate_planning.py`; catat diagnostik sebelum/sesudah (target
  turun, bukan 0). Commit eksplisit manifest saja.

## 1.4 Refresh dokumen basi (N2, N3; docs-only)

- FEATURE-AUDIT: koreksi klaim "shadow CLI tanpa live run" —
  `cli/shadow.py:85-98` subcommand `run` ADA (bounded: `:183-199` wajib
  `--max-cycles/--max-seconds/--max-requests` else `FEED_UNBOUNDED`, exit 2;
  Research-only `:1,241-248` public-only/no-credentials). Tandai teks
  historis N3 (crosswalk 35-task, Task15 WIP, wording host lama) sebagai
  historis, bukan instruksi aktif.
- Update `GAP-REGISTER.md` untuk butir tertutup (bukti file:line/test).

## 1.5 Lint debt terarah (A5; kecil)

- CI fatal: `.github/workflows/ci.yml:41` (`E9,F63,F7,F82`); strict
  `:43-59` sudah mencakup paper/shadow_store, backtest/cost_boundaries,
  execution, control, risk, cli kill_switch/reconcile/approval, cli-wide,
  verification, api+runtimes, paper live_feed/research_composition,
  cli/shadow.py. Perluas daftar strict hanya untuk modul yang
  `ruff check <path>`-nya sudah hijau. Jalur CI = single-writer.
- Ukur debt sebelum/sesudah (`ruff check src tests | tail`); catat angka,
  bukan klaim nol.

## DoD Fase 1

validate_planning + diff-check; handoff review rentang-dev oleh reviewer
independen (Critical/Important selesai, delta re-review); manifest +
diagnostik membaik; GAP-REGISTER terupdate; commit eksplisit, tidak push.
