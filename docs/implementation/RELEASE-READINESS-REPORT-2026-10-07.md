# Laporan kesiapan rilis — 2026-10-07

Status: laporan teknis agent, **bukan sign-off**. Manifest sprint tetap otoritas status, dan AGENTS.md mewajibkan review independen sebelum merge. Semua angka di bawah berasal dari perintah yang dijalankan pada working tree `dev` hari ini.

## 1. Kesimpulan

- **Siap untuk L1 (console read-only di homelab)** dari sisi kode dan test. Yang belum ada hanyalah hal yang hanya pemilik bisa berikan (kunci view-only, secrets, nama unit ASUS) dan verifikasi di host nyata (image container belum pernah dibangun).
- **Tidak siap untuk uang nyata (L4)**, dan tidak boleh dideploy sebagai itu. Tidak ada runtime agen Production yang terhubung ke venue nyata (sengaja: `REAL_VENUE_FORBIDDEN`), dan belum ada satu pun kandidat dengan bukti forward ≥ 90 hari dan ≥ 100 trade (G3).
- "Deploy ke production" yang aman saat ini berarti **Phase 1: console read-only**, bukan trading.

## 2. Bukti verifikasi (hari ini)

| Pemeriksaan | Hasil |
|---|---|
| Backend `pytest` penuh (Windows, Python 3.12) | **3129 passed, 7 skipped, 0 failed**. Tujuh skip = hak symlink Windows dan `/proc` Linux; bukan PASS |
| Frontend `typecheck`, `npm test`, `npm run build` | bersih; 323 passed, 38 skipped; build berhasil (peringatan ukuran bundle 1 MB saja) |
| `ruff --select=E9,F63,F7,F82` seluruh repo | bersih |
| Semua 16 langkah lint ketat CI | bersih (satu pelanggaran urutan import di `production_commands.py` ditemukan dan diperbaiki hari ini) |
| `validate_planning.py` | 44 diagnostik lama, tidak bertambah |
| Docker / Linux Python 3.11 | **tidak diverifikasi** (tidak ada Docker di mesin ini; CI Linux belum dijalankan untuk 150+ commit terakhir) |

## 3. Fitur yang SUDAH READY (kode + test lulus)

Arti "ready": diimplementasikan, diuji, dan fail-closed. Tidak berarti terbukti menguntungkan atau sudah berjalan di host.

| Area | Yang sudah ada |
|---|---|
| Data pasar | wire bytes sebelum parse, partisi immutable, quality PASS/WARN/FAIL/QUARANTINED, universe point-in-time, bar kausal, collector stream WebSocket (termasuk order book) |
| Fitur, label, split | registry fitur versi, label time-horizon 1.1.0 (tahan data hole), split chronological ter-seal |
| Biaya dan backtest | skema biaya berwaktu (tanpa tebakan), ledger Decimal, simulator konservatif, replay deterministik |
| Strategi (12 runnable) | C01, C02, C03, C05, C06, C07, **C08 1.1.0, C10, S03, S06 (baru hari ini)**, C09, S02. Konteks tidak ada = abstain, tidak pernah default |
| Model | loader M01/M02/M03/M05/M06/D01–D04 dengan hash terverifikasi, sandbox worker, gate veto (hanya mengurangi entry) |
| Evaluasi dan governance | run registry immutable, outcome bernama, DSR/PBO NOT_ESTIMABLE bila data kurang, lifecycle kandidat append-only |
| Research Workbench | registry, pipeline DAG, eksperimen, kandidat beku, dispatcher MCP read-only, fee binding (net hanya bila jadwal biaya terverifikasi) |
| Shadow dan tournament | agen shadow terisolasi, dompet virtual, ranking deterministik, producer bukti kualifikasi |
| Inti Production | OMS, ledger atomik satu transaksi, rekonsiliasi, approval ter-bind hash, kill switch, command store durable, mode machine, RECOVERY saat restart |
| **Risk Policy v1.2** | batas per-trade/global/cluster, daily-stop latch (reset hanya manual), arus kas eksternal, sisa risiko dengan floor 0,8%, TTL entry 15 mnt, gate pergeseran harga 0,3%, gate likuiditas, allowance drawdown per agen, kebijakan disk, syarat fase-1 |
| Control plane | API read-only dengan provenance dan freshness, UNAVAILABLE tidak dipalsukan, pembaca rekonsiliasi/rilis/audit/risiko/equity, UI lengkap (323 test) |
| Operasi | backup konsisten + restore ke root baru, retensi aman, worker entry point + scheduler CLI, unit systemd diperbaiki, runbook, skrip smoke G5 |
| Notifikasi | bridge approval Telegram (first decision wins), eskalasi insiden — **diuji dengan transport palsu saja** |
| Deploy | `deploy.yml` baru (hanya console read-only, fail-closed, butuh `ASUS_DEPLOY_ARMED=true`), file container Phase 1 |

## 4. Fitur yang BELUM READY

| Butir | Alasan | Siapa/apa yang membukanya |
|---|---|---|
| Trading uang nyata (L4) | Tidak ada runtime agen Production → venue nyata; komposer hanya venue palsu; G0–G7 belum terpenuhi | Keputusan pemilik + program L3/L4 + review independen |
| Bukti forward kandidat (G3) | Butuh ≥ 90 hari dan ≥ 100 trade tertutup per kandidat tak berubah; belum ada feed yang menghasilkannya | Waktu + shadow berjalan di host |
| Edge strategi | AUC sealed-2025 hanya 0,50–0,61; C02 rata-rata return negatif; C07 belum di-backtest ulang dengan regime baru; C08/C10/S03/S06 belum dievaluasi sama sekali | Riset (evaluasi, bukan kode) |
| Host ASUS | Kosong (tidak ada unit/container/proses); belum pernah ada deploy; image Phase 1 belum pernah dibangun | Pemilik: kunci view-only, env file, secrets GitHub, nama unit |
| Verifikasi venue nyata | Smoke G5 view-only belum pernah dijalankan; Deadman, perlindungan venue, likuiditas live tidak terbukti | Kunci view-only dari pemilik |
| Sumber order book live untuk gate | Gate likuiditas dan drift sudah ada di jalur tulis, tapi belum ada feed book yang memasoknya | Deploy collector + program feed |
| Strategi S01/S04/S05/S07/S08 | Butuh ≥ 90 hari data order book forward (candle bukan pengganti). Kolektor sudah ada, **belum dijalankan** | Aksi deploy + waktu |
| Strategi C04/C11/C12 | Butuh runtime multi-pair (ADR-011 Opsi B, ADR-013 `available_cash_idr`); runtime sekarang satu pair per child | Program desain + implementasi besar |
| Biaya terverifikasi | Semua jadwal biaya masih `evidence_verified: false`, jadi net PnL dan rank eksperimen UNAVAILABLE | Bukti fee dari venue |
| Layanan shadow berjalan terus | `cli shadow run` terbatas (86400 dtk, Restart=always); belum ada bukti supervisi | Host |
| Telegram nyata | Terverifikasi hanya dengan transport palsu | Tes delivery + ack (syarat fase-1) |
| Fitur UI tanpa backend | Settings email/alert feed/API key (K3), workflow sign-off G0–G7 (K4), event stream (K5), transport MCP (K6, perlu CR), email (M2) | Pekerjaan produk terpisah |
| Lain-lain | USDT FX (B5), registry faktor (C3), konversi d03/d04 (F2), decommission bot lama (J10), budget per mount (L2), kontrak publish registry dataset lintas proses (A12), retrain model dengan label 1.1.0 | Backlog tercatat di GAP-REGISTER |

## 5. Risiko yang harus kamu ketahui sebelum deploy

1. **Tidak ada review independen** atas pekerjaan sesi ini maupun sesi sebelumnya (AGENTS.md: pemilik tidak boleh menyetujui sendiri). 846 commit di `dev` belum pernah digabung ke `main`; 152 di antaranya belum di-push.
2. **`deploy.yml` berjalan saat push ke `main`.** Sudah dibuat fail-closed dan dijaga variabel `ASUS_DEPLOY_ARMED`; biarkan `false` sampai environment `asus-production` punya reviewer dan secrets. Jangan merge `dev` ke `main` tanpa keputusan eksplisit.
3. **Container belum pernah dibangun** dan belum ada CI Linux/Python 3.11 untuk kode terbaru. Anggap hasil build pertama sebagai uji pertama, bukan konfirmasi.
4. **Edge belum terbukti.** Rilis perangkat lunak bukan bukti keuntungan (aturan G3).

## 6. Langkah deploy Phase 1 (console read-only), berurutan

1. Pemilik: buat kunci Indodax view-only (tanpa trade/withdraw); isi `/etc/indodax/production-api.env` di ASUS (root, chmod 600): `INDODAX_VIEW_API_KEY`, `INDODAX_VIEW_SECRET_KEY`, `PRODUCTION_OPERATOR_ALLOWLIST`.
2. Pemilik: jalankan `! ssh asus-server "systemctl list-units --type=service --no-pager; docker ps --format '{{.Names}}'"` dan tempel hasilnya (nama unit/kontainer yang sudah ada).
3. Pemilik: isi secrets GitHub (`ASUS_REPO_URL`, `ASUS_SSH_PRIVATE_KEY`, `ASUS_SSH_KNOWN_HOSTS`, `ASUS_DEPLOY_USER`, `ASUS_TAILSCALE_HOST`, `ASUS_DEPLOY_PATH`, `TAILSCALE_OAUTH_CLIENT_ID`, `TAILSCALE_OAUTH_SECRET`), pasang reviewer di environment `asus-production`.
4. Review independen atas range commit, lalu keputusan pemilik soal merge `dev` → `main`.
5. Jalankan pertama lewat `workflow_dispatch` dengan `ASUS_DEPLOY_ARMED=true` sementara, ikuti `docs/runbooks/PHASE1-HOMELAB-RUNBOOK.md`.
6. Jalankan `scripts/g5_view_only_smoke.py` (runbook `G5-VIEW-ONLY-SMOKE.md`), lalu amati 24–48 jam.
7. Sebelum fase-1 micro-live nanti: tes Telegram CRITICAL + ack dan drill restore ke root baru (syarat v1.2).

## 7. Yang dikerjakan sesi ini

| Commit | Isi |
|---|---|
| `592f05b` | Risk Policy v1.2: TTL 15 mnt, drift 0,3%, gate likuiditas, floor risiko trailing (memperbaiki bug risiko negatif), syarat bukti fase-1 |
| `9cc965b` | Gate likuiditas dan drift dipasang di jalur tulis Production (venue palsu) |
| `9041961` | Sumber regime harian untuk C07 |
| `335725b` | Test penjaga: rank ESTIMATED tidak masuk promosi/G1 |
| `9586e74` | C08 1.1.0, C10, S03, S06 runnable dengan konteks kausal |
| (commit berikut) | Perbaikan lint CI, koreksi baris GAP-REGISTER yang basi (C2, K1), laporan ini |
