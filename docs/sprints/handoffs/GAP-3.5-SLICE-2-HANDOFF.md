# Handoff GAP-3.5-SLICE-2 — J6-1/J6-3/J6-5 di kode + C2/D5 label & gap

Implementer: subagent (allocation/labels/strategies) + owner session
(actual_risk fix, TTL wiring, c06/c09 full-window, UNKNOWN recount,
INVALID_STOP_RISK, exit_fee cleanup, migration guard).
Review: R-composer (d) FAIL (c06/c09 adjacency-only) → diperlebar +
DELTA-PASS (second delta); no Critical.

## Perubahan

- J6-1: `remaining_risk_per_unit` (stop + 0,3% + 0,5%) murni +
  `recompute_trailing_risk`; `reserved_risk = qty × risk_per_unit`
  (sizing-vs-recording konsisten); `INVALID_STOP_RISK` bila ≤0;
  `reserved_fee` tetap reservasi kas (pool terpisah, terdokumentasi).
- J6-3: cash-flow neto-setelah-fee, valuasi non-IDR atau UNKNOWN-blokir,
  dedup, UNKNOWN dikecualikan dari total, blokir entry (exit lolos),
  recount DB otoritatif, resolve hanya geser peak.
- J6-5: `execution/entry_ttl.py` (TTL 120, CANCEL/HOLD, emergency gate) +
  wiring di `order_router.submit_order` (BUY kedaluwarsa → ENTRY_TTL_EXPIRED
  sebelum venue touch; SELL lolos).
- C2: horizon waktu (`timedelta`) untuk M03/M05 + version bump label 1.1.0;
  lubang → exclude/-1. D5: gap gates C01/C05 full-window, C06/C09
  full-window 51-bar (spec 1.2.0); skip bernama.
- Test: test_j6_remaining_risk/cash_flows/entry_ttl (19),
  test_forward_regime_time/base_trades_time (9), gap tests (24),
  test_c05/c10 fixture updates.

## Batasan

- `scripts/train_first_models.py` masih bar-count (butuh switch
  tersendiri). Retraining mengubah digest bundle M03/M05.
