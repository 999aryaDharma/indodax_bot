# QA-03 AC4 soak — preregistration (committed before soak start)

Owner-approved 2026-10-25 (sesi audit; owner: arya). Runbook:
`docs/runbooks/QA03-HOST-QUALIFICATION-RUNBOOK.md`. This commit is the preregistration
evidence: these values are locked before the first sample. Post-start edits reopen
preregistration and are recorded, never silently applied.

## Window
- Start: 2026-10-25 ~15:00Z (serentak dengan komit ini). Durasi: >= 24 jam, berakhir
  2026-10-26 ~15:00Z. Host: `asus-server` (kesawa, read-only kecuali scratch riset).

## Anggaran (abort/defer rule per langkah)
| Guard | Ambang | Aksi |
|---|---|---|
| RAM available | < 600 MiB sustained 5 menit | defer/abort step; agent pause dengan bukti gap |
| PSI memory `some avg10` | > 2.0 sustained 5 menit | defer/abort step |
| Disk `/` free | < 10 GiB | abort soak (dari ~48 GiB saat start; margin ~38 GiB) |
| Termal x86_pkg_temp | > 85 °C sustained 5 menit | abort langkah |
| CPU loadavg 1m (4 thread) | > 3.6 sustained 10 menit | defer/abort step |
| Swap-in sustained (vmstat si) | > 50 KiB/s selama 10 menit | defer/abort step (swap bukan kapasitas model) |

## Jadwal bertingkat (pair × agent) + durasi
| Step | Pair × agent (proses) | Durasi | Catatan |
|---|---|---|---|
| S1 | 1 × 1 | 4 h | beban dasar + co-tenant aktual |
| S2 | 2 × 1 | 4 h | |
| S3 | 2 × 2 | 4 h | |
| Plateau | step tertinggi yang lolos | sisa 24 h (≈12 h) | step yang ditolak admission tercatat sebagai skenario overload |

Prakiraan terukur sebelum mulai: RAM avail 1,80 GiB, load 0,58, termal 44 °C, disk `/` 48,6 GiB
free, PSI cpu some 3,4%. Batas logis pra-soak: S3 (4 proses python) diharapkan lolos;
langkah 2×4 diprakirakan ditolak guard RAM (8 proses ≈ 1,0–1,2 GiB) — yang justru jadi
bukti admission, bukan kegagalan soak.

## Beban kerja representatif
- Per agent: `python -m indodax_lab.cli shadow replay --feed-file <fixture> --root <root>`
  (fake canonical feed, tanpa jaringan, tanpa kredensial — RW5-01). Agent loop dibungkus
  driver bounded (max-cycles) agar replay berulang terukur, bukan sekali jalan.
- 1 proses backtest fixture per step (`run_backtest.py` pada dataset fixture kecil) untuk
  mewakili beban evaluasi research. Tidak ada torch/training (Lenovo punya training).
- Produksi-like fill/checkpoint rate: dipraktikkan lewat cadence replay (event per menit
  pair) + checkpoint store lokal root di `/srv/storage/qa03/<step>/`.
- Co-tenants: docker aktual ASUS (wistel prod, bimbel-staging, nextcloud, actions runners)
  dibiarkan berjalan normal — inilah co-residency yang diminta kontrak QA-03.

## Collector (per 60 s, tanpa instalasi)
`/srv/storage/qa03/collect2.sh` → `soak2.log` kolom: ts, load1/5/15, mem total/avail,
`/` avail, /var/lib/docker avail, /srv/storage avail, PSI cpu/mem/io some+full avg10,
thermal mC, vmstat si/so. Collector lama `/tmp/qa03soak/collect.sh` (26 hari data pasif)
tetap berjalan.

## Kriteria keberhasilan
- 24 h penuh selesai; setiap guard yang menyala tercatat dengan alasan; setiap step punya
  tabel terukur (CPU/RAM/PSI/disk/termal per fingerprint beban); admission decision per step.
- Output: `docs/quality/qa03-soak-2026-10-25.md` + baris UNVERIFIED di
  `docs/quality/capacity-evidence.md` diperbarui dengan angka terukur.
