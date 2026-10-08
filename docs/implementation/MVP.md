# MVP: definisi, bukti, dan batas

Tanggal: 2026-10-09. Laporan teknis agen, **bukan sign-off** (AGENTS.md: perlu review independen).
Manifest sprint tetap otoritas status.

## 1. Apa arti "MVP" di proyek ini

Uang nyata (L4) sengaja di luar MVP: aturan beku mewajibkan G0–G7, termasuk ≥ 90 hari DAN ≥ 100
trade forward per kandidat, dan itu hanya bisa dihasilkan oleh waktu, bukan kode. MVP di sini
adalah semua yang bisa dibangun dan dibuktikan dengan kode, di mesin lokal:

| # | Kriteria MVP | Status |
|---|---|---|
| M1 | Data nyata Indodax → dataset terdaftar, immutable, berkualitas | Siap (bootstrap first-launch) |
| M2 | Tiga kandidat pemilik (BTC-C07, ETH-C02, SOL-C02) dibacktest di data nyata lewat API yang sama dengan konsol, dengan konteks kausal penuh | **Siap (MVP-01)**, bukti §3 |
| M3 | Eksperimen → kandidat immutable, bukti diambil server, bukan klien | **Siap (MVP-01)** |
| M4 | Kandidat → agen shadow forward dengan perilaku strategi aslinya + kohort tournament per pair, tanpa bukti karangan | **Siap (MVP-01)** |
| M5 | Feed publik live terbatas menjalankan agen-agen itu, konteks regime ikut tumbuh | **Siap (MVP-01)**, bukti §3 |
| M6 | Console read-only Production (L1) + jalur venue palsu L3 (approval, gate, ledger atomik) | Siap sebelumnya (laporan 2026-10-07) |
| M7 | Satu perintah yang mengulang M1–M5 dari nol | `scripts/mvp_flow.py` |

## 2. Cara menjalankan

```bash
python scripts/mvp_flow.py --state-root .local-app/mvp-research          # M1–M4, ~15 menit
python -m indodax_lab.cli.shadow --research-root .local-app/mvp-research run \
    --pairs btc_idr,eth_idr,sol_idr --interval 1h --max-cycles 1          # M5 (API publik)
python scripts/dev_stack.py --state-root .local-app/mvp-research --no-seed  # lihat di konsol
```

Untuk berjalan terus di host: unit `lab-shadow.service` (bounded 86400 dtk, Restart=always) dengan
`--research-root` yang sama. Bukti forward hanya terkumpul dari sini, seiring waktu.

## 3. Bukti (2026-10-09, Windows, Python 3.12)

**M1–M4** (`scripts/mvp_flow.py`, data `lab-data-*`, jendela 1h 2024-01-01 → 2026-01-01, ~15 menit):

| Kandidat | Dataset | Eksperimen | Order backtest | Kandidat (digest) | Agen |
|---|---|---|---|---|---|
| BTC-C07 | `ds_indodax_btc_idr_1h_597df5cf0dfc` | `exp_812f218ef0ce` | 9 | `cand_exp_812f218ef0ce` (`7b5891e6…`) | `agent-mvp-btc-c07` RUNNING |
| ETH-C02 | `ds_indodax_eth_idr_1h_fc8bbb6c1bd9` | `exp_49af86ab283e` | 1470 | `cand_exp_49af86ab283e` (`f47457d9…`) | `agent-mvp-eth-c02` RUNNING |
| SOL-C02 | `ds_indodax_sol_idr_1h_347bf811b08e` | `exp_875c88558e33` | 1507 | `cand_exp_875c88558e33` (`62882dc9…`) | `agent-mvp-sol-c02` RUNNING |

Sebelum MVP-01, BTC-C07 menghasilkan 0 order di setiap jalur konsol (konteks regime dibuang) dan
SOL-C02 tidak bisa dibuat sama sekali. Jumlah order bukan bukti edge: net PnL tetap UNAVAILABLE
selama jadwal biaya belum terverifikasi, dan C02 sebelumnya terukur rata-rata return negatif.
Kohort `cohort-mvp-{pair}` dibuat tanpa bukti apa pun (tidak ada evidence karangan).

**M5** (API publik Indodax, 2026-10-08 UTC): run pertama 27 request, 300 event (warmup 100 bar per
pair), 0 fault agen; ETH-C02 menempatkan 13 order virtual. Run itu menunjukkan bahwa `history_v2`
memotong respons di 649 dari 720 bar (bar terbaru dikembalikan), sehingga chunk 30 hari
meninggalkan lubang 3 hari dan regime harian tidak pernah lewat warmup (0 dari 192 observasi
diketahui). Setelah chunk diubah ke 500 bar: 39 request, **5760 bar per pair, 0 lubang, 40 regime
harian diketahui, terbaru `bull` (TREND_ABOVE_EMA200)** untuk BTC/ETH/SOL. BTC-C07 kini abstain
karena aturannya sendiri (reversion di regime tren), bukan karena konteks hilang.

**Test**: full backend suite final **3176 passed, 7 skipped, 0 failed** (skip = symlink Windows dan
`/proc` Linux; bukan PASS). Run sebelumnya menangkap 1 kegagalan (kontrak RW8-01-AC4: app read-only
harus 405 untuk `POST /research/agents`), diperbaiki sebelum run final. Lint: `E9,F63,F7,F82` seluruh repo
bersih; strict CI untuk file yang disentuh bersih. `validate_planning.py`: 44 diagnostik lama,
tidak bertambah. Docker / Linux Python 3.11: tidak diverifikasi di mesin ini.

## 4. Di luar MVP (tercatat di GAP-REGISTER)

Uang nyata dan semua gate G0–G7; deploy ke ASUS dan kualifikasi host; kunci view-only dan smoke
G5; jadwal biaya terverifikasi (net PnL tetap UNAVAILABLE); Portfolio Shadow historis atas set
kandidat (H3, butuh evaluator dengan exit-state); C04/C11/C12 (runtime multi-pair slice 2–4);
strategi order book S01/S04/S05/S07/S08 (butuh ≥ 90 hari data book); review independen.
