# Runbook: G5 view-only smoke (J3) — OWNER ACTION REQUIRED

Status persiapan: skrip `scripts/g5_view_only_smoke.py` ditulis dan dites
lokal dengan transport palsu (8 passed,
`tests/unit/lab/cli/test_g5_smoke.py`). TIDAK PERNAH dijalankan terhadap
venue nyata di sesi ini (butuh kunci view-only pemilik). J3 tetap
`BLOCKED(owner:view-key)`.

## Prasyarat (pemilik)

1. Kunci **view-only** Indodax (tanpa izin trading/withdraw).
2. Host dengan akses HTTPS ke `indodax.com` / `tapi.indodax.com`.
3. Python repo ini (`C:/Users/User/miniconda3/envs/ML/python.exe` di dev).

## Jalankan

```bash
export INDODAX_VIEW_API_KEY='<view-key>'
export INDODAX_VIEW_SECRET_KEY='<view-secret>'
# JANGAN set INDODAX_API_KEY / INDODAX_SECRET_KEY (skrip menolak bila ada)
python scripts/g5_view_only_smoke.py \
  --pairs btc_idr,eth_idr,sol_idr \
  --fill-limit 10 \
  --out lab-data/g5-smoke-$(date -u +%Y%m%dT%H%M%SZ).json
```

## Yang dicatat (evidence JSON)

- `clock_skew_ms`: server_time venue − jam lokal (deteksi recvWindow/clock).
- `observations[]`: tiap panggilan + `elapsed_ms` + nama error bila gagal
  (retry 429/5xx ditangani client ≤3x lalu dilaporkan sebagai nama error +
  elapsed; skrip TIDAK menyimpan status HTTP — hanya klasifikasi error).
- `--fill-limit` valid 10..1000 (default 10, mengikuti batas venue); `--pairs`
  wajib non-kosong format `base_quote` (skrip menolak `PAIRS_REQUIRED`).
- `open_orders`, `fills_observed`, `fills_with_commission`,
  `commission_assets`: kemunculan fee/pajak di fill nyata (D1 memakai ini
  sebagai bukti, bukan estimasi).
- Kunci TIDAK PERNAH ada di stdout/evidence (hanya `key_present: true`).

## Tabel exit

| Exit | Arti | Tindak lanjut |
|---|---|---|
| 0 | semua read OK | lampirkan evidence ke G5 |
| 1 `VENUE_READ_FAILED` | baca gagal (network/429/5xx/protokol) | ulangi di jam lain; bila persisten → L3/insiden |
| 2 `VIEW_CREDENTIALS_ABSENT` | env kunci kosong | set env, jangan hardcode |
| 2 `TRADING_CREDENTIALS_PRESENT` | kunci trading terdeteksi | hapus dari env; skrip menolak menulis |
| 2 `VENUE_AUTH:*` | kunci ditolak venue | rotasi kunci view-only; JANGAN pakai kunci trading |
| 2 `PAIRS_REQUIRED` | `--pairs` kosong/format salah | perbaiki argumen, tanpa venue call |
| 1 `SMOKE_CLIENT_SETUP_FAILED` | konstruksi client gagal | cek argumen/env tanpa secret |
| 1 `SMOKE_EVIDENCE_WRITE_FAILED` | `--out` tak bisa ditulis | perbaiki path/izin |

## Batasan

- Smoke ini read-only (klien tak punya metode order/withdraw — dikunci test).
- Bukan bukti fee final: fee nyata per fill dicatat apa adanya untuk D1.
- Rekonsiliasi diperpanjang (extended run) = skrip terpisah (belum ditulis).
