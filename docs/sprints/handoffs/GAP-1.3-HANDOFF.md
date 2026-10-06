# Handoff GAP-1.3 — Manifest repair (A2)

Scope: Task 1.3 — perbaiki pointer file yang tidak ada di
`docs/sprints/sprint-manifest.json` tanpa menghapus bukti (handoff
menjadi provenance). Status sprint TIDAK diubah (otoritas koordinator).

## Perbaikan (9 sprint, semua path pengganti terverifikasi ADA)

- M03-01..M06-01: `m0X.py`/`test_m0X.py` → `m03_rf_regime.py`,
  `m04_quantile_risk.py`, `m05_meta_label.py`, `m06_anomaly_gate.py` +
  test pasangannya.
- ML-04: `trainer.py`/`cli/train_model.py`/`test_ml_walk_forward.py` →
  `models/artifacts.py`, `models/__init__.py`,
  `test_ml04_bundle_loader.py` (sesuai deviation note ML-04-HANDOFF).
- JOB-03: `orchestration/policies.py` → `evaluation/gates.py`
  (repeat-policy diuji terhadap dag + gates); `cli/schedule_research.py`
  kini ADA (dibuat sesi ini).
- SHADOW-01: `paper/runner.py`/`test_shadow_replay.py` →
  `paper/__init__.py`, `paper/contracts.py`,
  `test_forward_decisions.py` (sesuai SHADOW-01-HANDOFF).
- SHADOW-02: `paper/reconciliation.py`/`test_shadow_restart.py` →
  `paper/portfolio.py`, `paper/__init__.py`,
  `test_shared_reconciliation.py` (sesuai SHADOW-02-HANDOFF).
- UI-01: 5 file tak ada → `App.tsx`, `context.ts`, `context.test.ts`,
  `styles/tokens.css` (sesuai UI-01-HANDOFF baris 8).
- APP-12/13: tanpa key `files` → `web/research_services.py` +
  `test_research_services.py` (seluruh Durable*Adapter di satu modul;
  bukti review menyebut klaim 62py+113/137fe; handoff hilang —
  frontend tidak diklaim).
- PM-06 (PLANNED): dibiarkan (file rencana boleh belum ada).

## Bukti

- Pra-perbaikan: 10 sprint menunjuk file tak ada (8 DONE + PM-06 PLANNED
  + APP-12/13 tanpa files). Pasca: hanya PM-06 yang wajar.
- `validate_planning.py`: 44 diagnostik (baseline, tidak bertambah).
- JSON valid (parse OK); `git diff --check` bersih.

## Sisa A2

Diagnostik ~44 lama (APP-13 heading, DONE-tanpa-evidence, dsb.) tetap ada —
turun hanya bila handoff/evidence dilengkapi (butuh pemilik/koordinator).
Self-review oleh implementer; perubahan JSON mekanis + terverifikasi.
