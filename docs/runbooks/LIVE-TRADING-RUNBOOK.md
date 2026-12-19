# Runbook: live trading dengan approval manual (CR-20261022)

Status: **BELUM TERVERIFIKASI terhadap venue nyata dan Docker.** Semua jalur sudah dites terhadap exchange simulasi (`tests/integration/lab/test_production_live_trader.py`), bukan terhadap Indodax. Order nyata pertama adalah uji pertama; lakukan di ukuran minimum.

## Apa yang terjadi saat trader berjalan

- Setiap bar 1 jam ditutup, setiap agen di bundle rilis mengevaluasi kandidatnya (runtime yang sama dengan backtest dan shadow).
- **Entry (BUY)** menjadi proposal: pair, harga entry (close bar), stop loss, take profit, risiko rupiah jika SL kena, R:R. Pesan masuk ke Telegram bot approval dan halaman Approvals. **Tidak ada order sampai kamu menekan Setuju.** Proposal kedaluwarsa 10 menit.
- **Izin malam** ([CR-20261219](../decisions/CR-20261219-night-permission.md), belum di-deploy): pukul 22:00 WITA bot approval bertanya sekali. Jika kamu menekan Aktifkan, entry antara 23:00 dan 08:00 disetujui otomatis, maksimal 2 order dan total risiko Rp8.000, hanya malam itu. Mati sendiri saat restart, pause, kill switch, order `UNKNOWN`, rekonsiliasi bermasalah atau drawdown latch. Matikan dari pesan yang sama atau halaman Approvals; posisi terbuka dan stop loss-nya tidak terpengaruh.
- Setelah disetujui: gate likuiditas (book ≤ 10 detik, spread, depth), drift harga ≤ 0,3%, cek risiko ulang, lalu order limit dikirim. Entry yang belum terisi 15 menit dibatalkan.
- Saat entry terisi, exit dipasang dari fill nyata (stop, trailing, breakeven, take profit). **Exit berjalan otomatis tanpa approval**, sebagai SELL di harga bid terbaik, di-reprice tiap 60 detik sampai terisi. Telegram memberi kabar tiap entry terisi, exit dikirim, posisi tertutup.
- **Bar tempat entry terisi** (bar yang dibuka sebelum fill): high/low-nya memuat harga sebelum fill, jadi untuk stop, take profit dan trailing hanya close bar itu yang dipakai. Penurunan di dalam bar itu yang pulih sebelum close **hanya** tertangkap oleh pengawas stop live (tiap sinkron 15 detik), dan itu hanya bila order book segar (< 30 detik) dan tidak crossed; jika book basi atau crossed, stop baru dinilai lagi dari bar penuh berikutnya. Waktu fill yang dipakai adalah `updated_at` order di OMS: timestamp fill dari venue (atau waktu transisi OMS terakhir sebelum exit dipasang jika itu lebih akhir, mis. pembatalan sisa order), bukan waktu bot mendeteksinya.
- Batas: pool Rp500.000 (atau saldo IDR jika lebih kecil), risiko ≤ Rp4.000 per trade, ≤ 25% per pair, ≤ 2 posisi, rem harian 3%, drawdown 20% (latch).
- Setiap restart: mode `RECOVERY`, entry ditahan. Exit untuk posisi terbuka tetap jalan. Entry baru hanya setelah kamu menekan **Resume** di console (gate: jurnal mode, risk state, kill switch mati, rekonsiliasi segar dan sehat).
- **Resume otomatis setelah deploy** ([CR-20261219](../decisions/CR-20261219-auto-resume.md), belum di-deploy): trader menekan Resume sendiri hanya bila proses lama berhenti rapi saat aktif, `GIT_SHA` berubah, rilis agen sama, dan 5 rekonsiliasi berturut-turut sehat. Selain itu (crash, reboot, restart biasa) tetap menunggu kamu, dan alasannya dikirim lewat Telegram. Tekan Pause Entry sebelum deploy bila ingin entry tetap ditahan. Deploy pertama yang membawa fitur ini masih perlu Resume manual.
- **Kill switch** dari kamu (console/CLI) menahan entry, exit take profit dan exit sinyal strategi; stop loss pelindung (termasuk trailing/breakeven) tetap dikirim bila tersentuh, dengan catatan `STOP_LOSS_WHILE_HALTED` (keputusan owner 2026-12-11). Pengaman pre-write tetap berlaku: order UNKNOWN di pair itu menahan exit-nya, pengawas stop live hanya percaya book yang segar dan tidak bersilang, jumlah jual maksimal posisi bot (koin milikmu tidak disentuh). Kill switch yang dipicu sistem sendiri (order `UNKNOWN`, rem rugi harian) hanya menahan entry; exit posisi yang sudah ada tetap jalan (keputusan owner 2026-12-07, Risk Policy §16).
- Selama masih ada order berstatus `UNKNOWN` di sebuah pair, exit pair itu menunggu (pair lain tetap jalan) sampai order itu terselesaikan dari data venue (dicek tiap sinkron 15 detik).

## Akun bersama (baseline)

Bot hanya mengelola "sub-akun" senilai pool. Saat start pertama dicatat baseline = saldo akun − pool bot. Jika kamu trading manual, deposit atau withdraw di akun yang sama, rekonsiliasi menjadi merah dan **entry baru ditahan** (exit tetap jalan). Setelah selesai, hentikan trader lalu jalankan:

```bash
docker compose -f docker-compose.trading.yml run --rm trader \
  python -m indodax_lab.runtimes.production.trader rebaseline --reason "trade manual 2026-10-22"
```

Rebaseline ditolak bila masih ada order bot yang terbuka; setiap baseline tercatat di `baseline.journal.jsonl`.

## Persiapan (sekali)

1. **Key Indodax** (Pengaturan → API): satu key **view** (baca) dan satu key **trade** (izin trade saja, **jangan** withdraw). Batasi IP ke ASUS jika memungkinkan.
2. **Bot Telegram baru** khusus approval via @BotFather (jangan token bot lama). Catat token dan chat ID kamu.
3. **Bundle rilis** di Lenovo/dev dari root riset:
   ```bash
   python -m indodax_lab.cli.export_release --research-root .local-app/mvp-research \
     --out staged --release-id rel-2026-10-22 \
     --agent btc-c07:btc_idr:<candidate_id_btc> \
     --agent eth-c02:eth_idr:<candidate_id_eth> \
     --agent sol-c02:sol_idr:<candidate_id_sol>
   ```
   Salin `staged/release/` ke `/var/lib/indodax/production/release/` di ASUS (pemilik direktori uid 10001). Trader memverifikasi ulang setiap artefak saat start.
4. **Env file** `/etc/indodax/production-trader.env` (root, `chmod 600`):
   ```
   INDODAX_TRADE_API_KEY=...
   INDODAX_TRADE_SECRET_KEY=...
   INDODAX_VIEW_API_KEY=...
   INDODAX_VIEW_SECRET_KEY=...
   PRODUCTION_OPERATOR_ALLOWLIST=kamu@example.com
   INDODAX_APPROVAL_BOT_TOKEN=...
   INDODAX_APPROVAL_CHAT_IDS=123456789
   ```
5. **Console**: `frontend/dist` dibuild di luar ASUS (Node host terlalu tua) lalu disalin ke repo di ASUS.

## Menjalankan

```bash
cd /srv/storage/trading-bot/repo/deploy/phase1
docker compose -f docker-compose.yml down          # satu stack saja; Serve 8449 harus diarahkan ulang (lihat bawah)
sh compose-up.sh docker-compose.trading.yml   # = up -d --build with GIT_SHA baked into each image
docker compose -f docker-compose.trading.yml logs -f trader
```

Console trading **tidak punya port TCP**: nginx mendengarkan socket di volume Docker `indodax-trading-console`, yang berada di bawah `/var/lib/docker` (mode 0710 root), jadi hanya root/tailscaled yang bisa membukanya (port loopback bisa dipakai proses lain di ASUS untuk memalsukan header identitas). Jangan ganti volume ini dengan bind ke folder host: nginx selalu membuat socket 0666. Expose lewat **Tailscale Serve** ke socket itu, bukan Funnel:

```bash
sudo tailscale serve --bg --https=8449 unix:/var/lib/docker/volumes/indodax-trading-console/_data/console.sock
```

Jika sebelumnya Serve 8449 mengarah ke socket console read-only (`indodax-readonly-console`), jalankan perintah di atas lagi supaya mengarah ke socket trading; cek dengan `tailscale serve status`. Tailscale 1.104.6 di ASUS mendukung target `unix:` (dicek lewat `tailscale serve --help`, 2026-12-07). Setelah start, cek dari user non-root: `curl --unix-socket /var/lib/docker/volumes/indodax-trading-console/_data/console.sock http://x/` harus gagal (permission denied).

**Gerbang wajib:** node ASUS di Tailscale milik user, bukan tagged (dicek 2026-12-07), jadi program di ASUS yang memanggil URL Serve milik ASUS sendiri bisa saja mendapat `Tailscale-User-Login` asli pemilik node. Dari user **non-root** di ASUS, `curl -s -o /dev/null -w '%{http_code}' https://<asus>.<tailnet>.ts.net:8449/api/v1/production/portfolio` harus `403` (atau gagal connect). Jika `200`: berhenti, beri tag pada node (mis. `tag:server`) di admin console Tailscale, atau keluarkan login pemilik node dari `PRODUCTION_OPERATOR_ALLOWLIST`. Buka console → cek Rekonsiliasi hijau → tekan **Resume**.

## Order pertama (uji venue)

Yang belum terbukti: parameter `trade` Indodax untuk BUY limit dengan jumlah koin, presisi harga/qty per pair, minimum order, dan mata uang fee di fill (bot menolak fee non-IDR dan rekonsiliasi akan merah). Saat proposal pertama datang, setujui satu saja, lalu cek: order muncul di Indodax, Orders di console, fill tercatat, rekonsiliasi tetap hijau, Telegram "Entry terisi". Jika ada yang merah: tekan Pause (bukan kill switch, supaya take profit juga tetap jalan) dan kirim log trader.

## Berhenti

- Tahan entry saja: **Pause** di console (exit tetap jalan).
- Hentikan entry, take profit dan exit strategi: **Kill switch** dari console (stop loss posisi terbuka tetap jalan sampai di-reset).
- Hentikan proses: `docker compose -f docker-compose.trading.yml down` (posisi terbuka tidak dilindungi selama mati; exit dievaluasi lagi di bar pertama setelah start).
