# Panduan pemakaian (untuk owner)

Ditulis 2026-12-08 untuk sistem yang sedang berjalan di ASUS. Dokumen ini menjelaskan cara
*memakai* sistem. Untuk instalasi/deploy lihat `docs/runbooks/`.

## 1. Dua sistem, satu konsol

| | Production Main | Research Workbench |
|---|---|---|
| Uang | **Asli** (akun Indodax, pool IDR 500.000) | Virtual (IDR 500.000 per agent) |
| Siapa yang trading | 3 agent: BTC-C07, ETH-C02, SOL-C02 | 17 agent shadow (3 TA + 14 TA+model) |
| Order | Hanya setelah **kamu setujui** (mode MANUAL_APPROVAL) | Disimulasikan, tidak pernah ke venue |
| Tujuan | Menjalankan kandidat yang sudah kamu pilih | Mengukur strategi/model sebelum dipercaya |

Buka konsol di **https://asus-server.tailc4e22b.ts.net:8449** dari perangkat yang tersambung
ke tailnet dan ada di allow-list. Saklar di atas memilih **Main | Research | System**.
Research tidak pernah bisa menyentuh uang atau kunci Production.

## 2. Rutinitas harian di Main

1. **System Overview**: lihat status paling atas. Urutan keparahan: CRITICAL > HALTED > UNKNOWN >
   RECON MISMATCH > CLOCK > STALE > RISK > RECOVERY > WARN > HEALTHY.
2. **RECOVERY** artinya trader baru start (setiap restart pasti masuk RECOVERY). Selama itu agent
   tetap membaca pasar tapi **tidak boleh membuka posisi**; Live Agents menampilkan
   `RUNNING:ENTRIES_BLOCKED:RECOVERY` dan sinyal yang terlewat ("last skip").
   Untuk lanjut: buka **Reconciliation**, pastikan MATCH dan 0 order UNKNOWN, lalu
   **Operations → Resume**. Sistem tidak pernah resume sendiri.
3. **Approvals / Telegram**: saat agent menemukan entry, muncul proposal berisi pair, harga, stop
   loss, take profit, risiko dalam rupiah, dan jam kedaluwarsa. Setujui atau tolak di konsol
   **atau** lewat tombol di Telegram (bot approval khusus, bukan bot lama). Keputusan pertama yang
   menang. Proposal yang kedaluwarsa tidak dieksekusi.
4. **Positions / Orders / Fills / Portfolio**: apa yang benar-benar dipegang dan dieksekusi.
5. **Risk**: rem yang ditegakkan trader: maks. 25% ekuitas per pair, maks. 2 posisi (50%
   terpakai), risiko per trade ≤ IDR 4.000, rem harian 3%, mingguan 10%, drawdown 20%.
6. **Incidents**: masalah yang perlu perhatian. Incident CRITICAL juga dikirim ke Telegram dan
   diulang tiap 10 menit (maks. 3 kali) sampai di-ack.

Yang **tidak** dilakukan sistem: menarik dana, menjual otomatis karena error (HALT hanya
menghentikan order *baru*), atau menebak hasil order yang tidak pasti (status UNKNOWN harus
direkonsiliasi dulu).

**Kill switch** (Operations): menghentikan semua order baru. Posisi yang ada tidak dijual.
Pakai saat ragu; reset-nya perlu langkah terpisah.

## 3. Membaca Research

- **Agents**: klik satu agent untuk melihat detailnya: return sejak mulai, drawdown, jumlah trade
  tertutup, win rate, posisi sekarang, setiap fill virtual (harga, fee, PnL) dan keputusan gate
  model (lolos/veto, probabilitas vs ambang). Fill bertanda **WARMUP** adalah replay histori saat
  agent baru dipasang dan **tidak dihitung**.
- **Tournament**: papan peringkat **per pair** (adil: pair, modal dan biaya sama).
  - *Live shadow*: agent forward, klik nama agent untuk ke detailnya.
  - *Experiments*: backtest historis, diurutkan menurut return **setelah fee** (kolom "Net of fees").
  Peringkat **bukan** kelulusan.
- **Qualification**: syarat sebuah kandidat boleh dipertimbangkan untuk uang asli (G3):
  **≥ 90 hari DAN ≥ 100 trade forward tertutup** tanpa mengubah kandidat. Jam mulai dari saat
  agent dipasang; mengubah kandidat = mulai dari nol.
- **Portfolio Shadow**: satu replay historis dari set Production (BTC-C07, ETH-C02, SOL-C02) dengan
  satu pool bersama. Memang hanya satu run.
- **Experiments / Workbench / Pipelines**: menyusun strategi (+ model) dan menguji di data historis.
- **Candidates / Promotions**: paket beku hasil eksperimen. Research hanya bisa *meminta*
  promosi; masuk Production lewat release yang kamu tinjau.

Catatan angka: fill shadow membayar fee taker (beli 0,2111%, jual 0,4211%) sejak 2026-12-08
12:07 UTC; trade sebelum itu gross. Slippage belum dimodelkan, jadi hasil shadow masih sedikit
optimis.

## 4. Alur dari ide ke uang asli

```
Strategi/model ─► Experiment (histori) ─► Candidate (beku) ─► Agent shadow (forward, virtual)
   ─► Qualification G3 (90 hari + 100 trade) ─► Promotion request ─► Release (kamu) ─► Main
```

Saat ini **belum ada kandidat yang punya edge**: semua backtest berbasis model net-negatif
setelah fee, dan base C02 negatif. Shadow ada untuk *mengukur*, bukan karena strateginya sudah
terbukti.

## 5. Menambah agent shadow baru

Belum bisa dari konsol di ASUS (root Research di ASUS hanya ditulis feed shadow). Jalurnya:
backup root ASUS → restore di Lenovo → daftarkan kandidat/agent → backup → restore di ASUS
(`docs/runbooks/L2-SHADOW-RUNBOOK.md`). Feed otomatis memberi warmup untuk agent baru.

## 6. Kalau ada masalah

| Gejala | Lihat |
|---|---|
| Konsol tidak bisa dibuka | Tailscale tersambung? perangkat ada di allow-list? |
| Main tidak membuka posisi | Live Agents (`ENTRIES_BLOCKED:…`), Reconciliation, Risk, Incidents |
| Telegram diam | Incidents; log trader: `docker logs indodax-trading-trader-1` |
| Shadow tidak bergerak | `docker logs indodax-shadow-shadow-1` (satu baris per bar baru atau error) |
| Ragu sama sekali | Kill switch. Lalu tanya. |

Perintah host (dijalankan di ASUS, folder `/srv/storage/trading-bot/repo/deploy/phase1`):
- restart trader: `docker compose -f docker-compose.trading.yml up -d --no-deps trader`
- restart shadow: `docker compose -f docker-compose.shadow.yml up -d shadow`
- pasang backup harian/mingguan (sekali, sudo): `sudo sh install-backup-timer.sh`
