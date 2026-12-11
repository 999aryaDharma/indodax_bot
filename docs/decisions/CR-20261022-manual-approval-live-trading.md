# CR-20261022 — Live trading dengan approval manual (G6 tanpa G3)

Tanggal: 2026-10-22. Status: **DISETUJUI PEMILIK** (sesi 2026-10-22: "1. aku setuju, 2. setuju dan lanjutkan, 3. gasss, 4. kerjakan"). Mengamandemen gerbang G3 di `docs/production/main/SOP-AND-GATES.md` dan aturan beku di `docs/production/FROZEN-SYSTEMS.md` **hanya** untuk mode `MANUAL_APPROVAL`. Ini bukan sign-off review independen; AGENTS.md tetap mewajibkannya sebelum merge.

## 1. Keputusan

1. **G3 (≥90 hari DAN ≥100 trade forward) tidak lagi menjadi syarat untuk order nyata dalam mode `MANUAL_APPROVAL`.** Alasan pemilik: setiap entry dikonfirmasi manual oleh pemilik (Telegram atau web) dan pemilik menerima risiko rugi. G3 tetap wajib untuk `AUTONOMOUS_LIMITED` (G7). Kandidat yang belum lolos G3 diberi label `UNQUALIFIED` di console dan pesan approval.
2. **Entry manual, exit otomatis.** Setiap BUY menjadi proposal yang harus disetujui. Exit (stop loss, trailing, breakeven, take profit) dari aturan exit kandidat dieksekusi otomatis tanpa approval, karena exit yang menunggu approval tidak melindungi posisi saat pemilik tidak bisa dihubungi (8–12 jam).
3. **Agen belum menempatkan order nyata sampai pemilik memasang trading key-nya dan menekan Resume.** Agen implementasi tidak memakai key live dan tidak mengirim order nyata.

## 2. Batas yang berlaku (Risk Policy v1.2, tidak berubah)

Pool kas IDR 500.000 (atau saldo IDR, mana yang lebih kecil); risiko per trade ≤ IDR 4.000; open/pending ≤ 10.000; cluster BTC/ETH/SOL ≤ 8.000; rem harian 15.000 (latch, reset manual); drawdown absolut 100.000; satu posisi per pair; ≤ 2 slot pair; ≤ 25% ekuitas per pair, ≤ 50% terpakai; order di bawah minimum dilewati, tidak dibulatkan ke atas; TTL entry 15 menit; gate drift harga 0,3%; gate likuiditas J6-7.

## 3. Semantik yang diputuskan dalam CR ini

- **Sub-akun bot (baseline).** Ledger bot dibuka dengan kas pool. Saat genesis dicatat baseline akun = saldo venue − ledger bot. Rekonsiliasi membandingkan ledger dengan (saldo venue − baseline); hanya open order dan fill milik order bot yang dihitung. Trading manual pemilik di akun yang sama membuat rekonsiliasi `HALT_NEW_ORDERS` sampai pemilik menjalankan `rebaseline` secara eksplisit (tercatat dan diaudit); rebaseline ditolak bila masih ada order bot yang terbuka.
- **Exit tetap jalan saat entry ditahan.** Exit diizinkan pada mode `RECOVERY` dan `MANUAL_APPROVAL` serta saat rekonsiliasi entry tidak sehat, selama: kill switch tidak aktif, tidak ada order `UNKNOWN`, dan qty yang dijual ≤ saldo aset yang benar-benar ada di venue. Kill switch (`HALTED`) menghentikan semua write termasuk exit (perintah pemilik). *Diamandemen oleh Risk Policy §16/§17 (2026-12-11): stop-loss pelindung tetap jalan saat HALTED.*
- **Exit marketable.** Keputusan exit dibuat saat bar ditutup; order SELL ditempatkan sebagai limit di harga bid terbaik (bukan di harga stop yang mungkin sudah di atas pasar) dan di-reprice bila belum terisi.
- **Umur bar J6-7 saat approval manual.** Pemeriksaan "bar ≤ 120 s" dilakukan saat proposal dibuat (sinyal dari bar yang baru ditutup). Saat eksekusi setelah approval, yang berlaku adalah umur order book ≤ 10 s, gate drift 0,3% dan cek slippage pipeline; alasan `BAR_STALE` tidak dipakai pada titik itu.
- **Satu posisi per pair, beberapa agen per pair** (ADR-011 Opsi B): agen lain pada pair yang sedang terisi atau punya proposal/order entry terbuka dilewati dengan alasan `PAIR_OCCUPIED`.
- **Restart** selalu masuk `RECOVERY` dengan entry ditahan; entry baru hanya setelah pemilik menekan Resume dan gate (jurnal mode utuh, risk state utuh, kill switch mati, rekonsiliasi segar dan sehat, allocator tidak breach) lulus.

## 4. Dampak

Kode baru di `src/indodax_lab/runtimes/production/` (bundle rilis agen, baseline, trader live), fetcher order book publik, exporter rilis dari Research, wiring console (agen, approval, resume), layanan container trader (profil terpisah, env file terpisah dengan trading key), build frontend di image web. Read-only console tetap menolak trading key. Belum terverifikasi terhadap venue nyata: semantik parameter `trade` Indodax untuk BUY limit dengan jumlah koin, presisi harga/qty per pair dan minimum venue (J4); order pertama pemilik adalah bukti pertamanya, sebaiknya di ukuran minimum.

## 5. Juga diminta pemilik (dikerjakan setelah blok di atas)

C04/C11/C12 di Production, transport MCP (CR-20261007 §1 dianggap disetujui: stdio, baca dulu), registry faktor fundamental/on-chain, notifikasi email, Shared Market Runtime (ADR-008).
