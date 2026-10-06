# Handoff GAP-2.3-C1 + GAP-2.5 — ADX runtime parity + Compare evidence

## C1 (ADX window parity)

- `backtest/feature_replay.py`: `adx_14`/`adx_14_1h`/`di_spread_14` dihitung
  per bar lewat trailing window 51 yang sama dengan runtime
  (`_windowed_adx_family`; full-window tervektorisasi ekuivalen bit-eksak
  dengan scalar, fallback skalar untuk tricky; short rows skalar).
  `runtime_adx_1h`, `ADX_MIN_BARS=27`, `ADX_PARITY_TOLERANCE=0.10`
  (maks terukur 0.059; characterization bound), `RUNTIME_ADX_WINDOW_BARS=51`.
  Replay row vs runtime: definisi sama, toleransi ≤1e-9 (noise op-order).
- Test: `test_adx_runtime_parity.py` (6).
- Dampak: SEMUA nilai adx replay bergeser ⇒ digest evidence berubah
  (dicatat di sini). Builder C07 terpisah tidak disentuh. Perf: 5000 bar
  ~0,1 dtk (bukan 22 dtk versi loop).
- Review: FAIL→? (lihat delta). Temuan reviewer (docstring exact, 3× pass)
  diperbaiki (dokumen ≤1 ULP + single-pass `_ADX_FAMILY_COLUMNS`).

## 2.5 Compare (D3/D6)

- `web/research_api.py::compare_evidence`: adapter atas
  `compute_gross_metrics` + `realized_equity_curve` (satu implementasi) +
  gate ketat (window tak dikenal / trade tanpa waktu → UNAVAILABLE).
  Sharpe tetap gross.
- Adapter `DurableExperimentAdapter.compare_evidence` (agen Fase-6) +
  panel `ExperimentCompare.tsx` (typecheck + vitest file hijau; build
  penuh didelegasikan ke CI).
- Test: `test_compare_evidence.py` (5) + `test_compare_wiring.py`.
