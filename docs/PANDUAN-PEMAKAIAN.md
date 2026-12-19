# Panduan pemakaian (untuk owner)

Ditulis 2026-12-08 untuk sistem yang sedang berjalan di ASUS. Dokumen ini menjelaskan cara
*memakai* sistem. Untuk instalasi/deploy lihat `docs/runbooks/`.

## 1. Dua sistem, satu konsol

| | Production Main | Research Workbench |
|---|---|---|
| Uang | **Asli** (akun Indodax, pool IDR 500.000) | Virtual (IDR 500.000 per agent) |
| Siapa yang trading | 6 agent: BTC-C07, ETH-C02, SOL-C02 (TA) + BTC-C07+M06, ETH-C07+M06, SOL-C07+M02 (TA+ML) | 31 agent shadow: BTC 11, ETH 10, SOL 10 (8 TA + 18 TA+ML + 5 TA+DL) |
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
   **Operations → Resume**. Trader hanya Resume sendiri setelah deploy versi baru, bila sebelum
   deploy ia memang aktif dan 5 rekonsiliasi berturut-turut sehat (±75 detik); kamu dapat pesannya.
   Setelah crash atau reboot server ia selalu menunggu kamu. Supaya tetap ditahan setelah deploy,
   tekan **Pause Entry** sebelum deploy.
3. **Approvals / Telegram**: saat agent menemukan entry, muncul proposal berisi pair, harga, stop
   loss, take profit, risiko dalam rupiah, dan jam kedaluwarsa. Setujui atau tolak di konsol
   **atau** lewat tombol di Telegram (bot approval khusus, bukan bot lama). Keputusan pertama yang
   menang. Proposal yang kedaluwarsa tidak dieksekusi.
   **Izin malam**: saklar satu malam di halaman ini dan di Telegram pukul 22:00
   WITA. Antara 23:00 dan 08:00 entry disetujui otomatis, maksimal 2 order dan total risiko
   IDR 8.000; di luar itu proposal tetap menunggu kamu.
4. **Positions / Orders / Fills / Portfolio**: apa yang benar-benar dipegang dan dieksekusi.
5. **Risk**: rem yang ditegakkan trader: maks. 25% ekuitas per pair, maks. 2 posisi (50%
   terpakai), risiko per trade ≤ IDR 4.000, rem harian 3%, mingguan 10%, drawdown 20%.
6. **Incidents**: masalah yang perlu perhatian. Incident CRITICAL juga dikirim ke Telegram dan
   diulang tiap 10 menit (maks. 3 kali) sampai di-ack.

Yang **tidak** dilakukan sistem: menarik dana, menjual otomatis karena error (HALT hanya
menghentikan order *baru*), atau menebak hasil order yang tidak pasti (status UNKNOWN harus
direkonsiliasi dulu).

**Pause Entry** (Operations): menghentikan entry baru saja. Stop loss / take profit posisi yang
ada tetap jalan. Pakai ini kalau hanya ingin berhenti membuka posisi.

**Kill switch** (Operations): HALT menahan entry, exit take profit dan exit sinyal strategi.
**Stop loss pelindung tetap jalan**: posisi yang ada tetap memegang stop-nya (termasuk trailing /
breakeven) dan baru dijual kalau stop itu tersentuh (catatan Telegram `STOP_LOSS_WHILE_HALTED`).
Pengaman lain tetap berlaku (order UNKNOWN di pair itu menahan exit-nya; pengawas stop live hanya
percaya order book yang segar dan tidak bersilang). Reset-nya perlu
langkah terpisah.

## 3. Membaca Research

- **Kamus Istilah** (menu paling bawah di Research): semua istilah konsol, bisa dicari. Ketik kata
  apa pun yang kamu lihat di layar, misalnya RECOVERY, drawdown, atau C07.
- **Scout**: pencari bakat altcoin. Sekali sehari memeriksa semua pair IDR di Indodax dari candle
  harian, lalu memberi kartu seperti kartu pemain: OVR (rating 0–100), lima atribut (momentum
  30d dan 7d, volume surge, trend, liquidity), statistik (return, relative strength vs BTC, volume
  per hari, ATR) dan tanda risiko (pump, liquidity tipis, volatil). Ini watchlist, **bukan sinyal
  beli**, dan tidak pernah membuat agent sendiri.
- **Agents**: klik satu agent untuk melihat detailnya: return sejak mulai, drawdown, jumlah trade
  tertutup, win rate, posisi sekarang, setiap fill virtual (harga, fee, PnL) dan keputusan gate
  model (lolos/veto, probabilitas vs ambang). Fill bertanda **WARMUP** adalah replay histori saat
  agent baru dipasang dan **tidak dihitung**.
- **Tournament** (mulai di sini): pilih pair di atas, satu pair sekali tampil.
  - *Live shadow*: **Leaderboard** satu tabel per pair. Agent dikelompokkan per **cohort** (kelompok
    lomba: pair, modal awal, fee dan waktu start sama); # adalah ranking di dalam cohort-nya. Kolom:
    net return, max drawdown, closed trades, dan posisi sekarang (Long / Flat). Klik satu agent untuk
    memilihnya. **Equity curve** menggambar satu garis per agent: return sejak agent itu start
    (warmup tidak dihitung). Di sebelahnya log keputusan agent terpilih (sinyal entry, veto model,
    buy, sell, net PnL). Di bawahnya chart harga dengan satu jalur per agent: buy (▲), sell (▼ hijau
    profit / merah loss setelah fee), posisi long (blok ungu), dan entry di-veto model (lingkaran).
    **Putar ulang 7 hari** menggerakkan semua chart jam demi jam.
  - *Backtest*: experiment historis per pair, diurutkan menurut return.
  Ranking **bukan** kelulusan. Istilah yang belum kamu kenal ada di **Kamus Istilah**.
- **Qualification**: syarat sebuah kandidat boleh dipertimbangkan untuk uang asli (G3):
  **≥ 90 hari DAN ≥ 100 trade forward tertutup** tanpa mengubah kandidat. Jam mulai dari saat
  agent dipasang; mengubah kandidat = mulai dari nol.
- **Portfolio Shadow**: satu replay historis dari set Production (BTC-C07, ETH-C02, SOL-C02) dengan
  satu pool bersama. Memang hanya satu run.
- **Experiments / Workbench / Pipelines**: menyusun strategi (+ model) dan menguji di data historis.
- **Candidates / Promotions**: paket beku hasil eksperimen. Research hanya bisa *meminta*
  promosi; masuk Production lewat release yang kamu tinjau.

Catatan angka: fill shadow membayar fee taker (beli 0,2111%, jual 0,4211%) sejak 2026-12-08
12:07 UTC; trade sebelum itu gross. Sejak redeploy shadow 2026-12-08 malam, fill **live** juga
membayar slippage yang *terukur*: harganya rata-rata order book publik Indodax saat itu (beli
menyapu ask, jual menyapu bid), sama seperti order trader sungguhan. Kalau order book tidak bisa
dibaca, fill ditolak (seperti gate likuiditas di Main). Fill WARMUP tetap di harga bar dan tidak
dihitung. Tidak ada angka slippage yang dikarang.

## 4. Alur dari ide ke uang asli

```
Strategi/model ─► Experiment (histori) ─► Candidate (beku) ─► Agent shadow (forward, virtual)
   ─► Qualification G3 (90 hari + 100 trade) ─► Promotion request ─► Release (kamu) ─► Main
```

Saat ini **belum ada kandidat yang punya edge**: semua backtest berbasis model net-negatif
setelah fee, dan base C02 negatif. Shadow ada untuk *mengukur*, bukan karena strateginya sudah
terbukti.

## 5. Beberapa agent di satu pair (Main)

Satu pair boleh dipantau beberapa agent (mis. BTC-C07 TA dan BTC-C07+M06 TA+ML). Aturannya:
- tetap **satu posisi per pair**. Agent yang entry-nya terisi lebih dulu *memegang* pair itu;
  agent lain di pair yang sama ditolak dengan alasan `PAIR_OCCUPIED` (terlihat di Live Agents);
- hanya pemegang yang menjalankan exit (stop loss / take profit / trailing) untuk posisi itu;
- setelah posisi tutup, pair bebas lagi untuk agent mana pun.

Agent TA+ML/TA+DL membawa modelnya di dalam release (diverifikasi hash setiap start) dan
menjalankannya di sandbox (250 ms, 512 MB). Menambah agent ke Main = release baru yang kamu tinjau.

## 6. Menambah agent shadow baru

Bisa langsung dari konsol (Research), sejak 2026-12-08:
1. **Workbench / Pipelines**: susun pipeline (strategi, opsional model gate).
2. **Experiments**: buat experiment, *Validate*, lalu *Run*. Backtest berjalan di ASUS dengan
   setengah CPU (trader tetap didahulukan), jadi butuh beberapa puluh menit.
3. **Candidates**: bekukan hasilnya, lalu *Admit to shadow*.
4. Tombol **Run as shadow agent** muncul pada candidate yang sudah di-admit. Agent tercatat
   `QUEUED`, lalu feed shadow (satu-satunya penulis agent) menerapkannya dalam ±1 menit dan
   memberi warmup 400 bar sendiri. Start/pause/retire agent juga lewat antrean yang sama.
   Permintaan yang gagal disimpan beserta alasannya di `agents/requests/failed/` pada root Research.

Pekerjaan berat (melatih model ML/DL dan beberapa backtest panjang) dikerjakan di laptop, bukan di ASUS:
[runbook laptop](runbooks/OFFLOAD-TO-LAPTOP.md).

## 7. Kalau ada masalah

| Gejala | Lihat |
|---|---|
| Konsol tidak bisa dibuka | Tailscale tersambung? perangkat ada di allow-list? |
| Main tidak membuka posisi | Live Agents (`ENTRIES_BLOCKED:…`), Reconciliation, Risk, Incidents |
| Telegram diam | Incidents; log trader: `docker logs indodax-trading-trader-1` |
| Shadow tidak bergerak | `docker logs indodax-shadow-shadow-1` (satu baris per bar baru atau error) |
| Ragu sama sekali | Pause Entry (stop dan target tetap jalan). Kill switch jika juga take profit / exit strategi harus berhenti (stop loss tetap jalan). Lalu tanya. |

Perintah host (dijalankan di ASUS, folder `/srv/storage/trading-bot/repo/deploy/phase1`):
- restart trader: `docker compose -f docker-compose.trading.yml up -d --no-deps trader`
- restart shadow: `docker compose -f docker-compose.shadow.yml up -d shadow`
- pasang backup harian/mingguan (sekali, sudo): `sudo sh install-backup-timer.sh`

Salinan backup di laptop (off-host), dijalankan di laptop dari folder repo:
`python scripts/pull_offhost_backups.py --dest D:/indodax-offhost`. Bundle baru disalin sekali dan
diverifikasi checksum-nya; tidak ada yang dihapus di mana pun. Jadwal harian (sekali, PowerShell):

```powershell
schtasks /Create /SC DAILY /ST 09:00 /TN indodax-offhost /TR "C:\Users\User\miniconda3\envs\ML\python.exe D:\bot-trading\scripts\pull_offhost_backups.py --dest D:\indodax-offhost"
```
