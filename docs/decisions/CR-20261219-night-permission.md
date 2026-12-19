# CR-20261219 — Izin malam: entry otomatis untuk satu malam

Tanggal: 2026-12-19. Status: **DISETUJUI PEMILIK UNTUK DIBANGUN** (sesi 2026-12-19: "gas, tapi naikkan maksimal entry dan maksimal risiko"). Di-deploy ke ASUS 2026-12-19 (`88d8c95`) atas perintah pemilik ("gas push rilis"), **sebelum** review independen; review itu masih terbuka. Sprint: PM-12.

## 1. Masalah

Proposal entry berlaku 10 menit. Pada 2026-12-19 pukul 01:00 WITA proposal SOL kedaluwarsa saat pemilik tidur. Dari 11 proposal yang tercatat, 6 kedaluwarsa tanpa keputusan, semuanya antara 01:00 dan 10:00 WITA.

## 2. Keputusan

1. Pemilik dapat mengaktifkan **izin malam** untuk satu malam: 23:00–08:00 WITA (semula 07:00; diubah pemilik 2026-12-19). Bot approval Telegram menanyakannya sekali setiap malam mulai 22:00 (tombol Aktifkan / Lewati). Tidak dijawab = tetap mati. Saklar yang sama ada di halaman Approvals.
2. Selama izin aktif, proposal entry baru disetujui oleh trader sendiri (`decided_by = night-permission:<tanggal>`), lalu pemilik diberi tahu. Izin ini **hanya menggantikan tombol pemilik**. Ukuran posisi, drift harga 0,3%, likuiditas, rekonsiliasi, mode, kill switch dan cek risiko saat eksekusi tetap kode yang sama.
3. Batas per malam:

| Batas | Usulan awal | Dipakai | Dasar |
|---|---|---|---|
| Order beli per malam | 1 | **2** | dua slot pair Risk Policy v1.2 |
| Total risiko per malam, termasuk estimasi fee | Rp4.000 | **Rp8.000** | batas cluster BTC/ETH/SOL Risk Policy v1.2 |
| Risiko per trade (jarak ke stop) | ≤ Rp4.000 | ≤ Rp4.000 | Risk Policy v1.2, tidak berubah |

   Pemilik meminta batas dinaikkan tanpa menyebut angka. Angka di atas dipilih agen implementasi: nilai tertinggi yang tidak melonggarkan batas pusat. Pemilik mengonfirmasinya sebelum deploy. Nilai di atasnya mengubah Risk Policy dan membutuhkan rilis yang direview.
4. Izin mati sendiri pada pukul 08:00, dan langsung mati bila: trader restart, mode bukan `MANUAL_APPROVAL`, entry di-pause, kill switch aktif, ada order `UNKNOWN`, rekonsiliasi tidak cocok (atau pembacaan venue gagal 3 kali berturut-turut), atau drawdown latch aktif. Sembuhnya gangguan tidak menghidupkannya lagi; hanya pemilik yang bisa.
5. Mematikan izin juga menahan entry yang sudah disetujui izin itu tetapi belum terkirim. Posisi yang sudah terbuka tidak ditutup; stop loss tetap jalan.
6. Proposal yang melewati batas malam tidak dibuang: menunggu persetujuan pemilik seperti biasa.

## 3. Hubungan dengan aturan lain

- **SOP G6/G7.** Ini pengecualian pemilik terhadap "persetujuan manusia per order" (G6) dan secara efek mendekati `AUTONOMOUS_LIMITED` (G7), tanpa bukti G3. CR-20261022 tidak mencakupnya. Mode sistem tetap `MANUAL_APPROVAL`.
- **ADR-018 (standing mandate, PROPOSED)** tidak berubah dan tetap untuk rencana harian. Yang diambil darinya: hanya mempersempit batas pusat, dan gugur saat drawdown, kill switch atau ganti rilis (ganti rilis = restart).
- **Risk Policy v1.2** tidak berubah.

## 4. Risiko yang diterima

- Agen 1 jam belum terbukti untung (`UNQUALIFIED`). Izin ini menambah jumlah trade, bukan keuntungannya. Kalau malam itu tidak ada proposal yang dilewatkan, hasilnya sama dengan sekarang.
- Rp8.000 dihitung pada harga stop. Harga yang melompati stop membuat kerugian lebih besar.
- Pemilik tidur saat order dikirim, sehingga UNKNOWN atau rekonsiliasi merah baru ditangani setelah bangun. Entry berikutnya tertahan; stop tetap diawasi.

- Satu rekonsiliasi yang tidak cocok sudah cukup untuk mematikan izin, termasuk selisih sesaat ketika order terisi di tengah pembacaan. Akibatnya izin kadang berakhir lebih awal dari perlu; itu dipilih karena lebih aman.

## 5. Implementasi

`control/night_permission.py` (catatan `night_permission.json` dan batas), `runtimes/production/live.py` (persetujuan, pemeriksaan tiap sinkron, ringkasan), `control/approval_telegram.py` (pengingat dan tombol), `POST /api/v1/production/commands/night-permission` dan `ApprovalsView.night_permission`, `frontend/src/features/production/NightPermission.tsx`.

- Jatah dicatat **sebelum** persetujuan, sehingga crash bisa menghilangkan satu jatah tetapi tidak bisa menambahnya. Jatah kembali hanya bila order terbukti tidak pernah sampai ke venue.
- Mematikan lalu menyalakan lagi tidak mengosongkan hitungan malam itu.
- Catatan yang rusak menolak aktivasi, tetapi tidak menghalangi trader menjalankan exit.

Tes: `tests/unit/lab/control/test_night_permission.py`, `tests/integration/lab/test_production_night_permission.py`, `tests/integration/lab/api/test_production_agents_approvals.py`, `frontend/src/features/production/NightPermission.test.tsx`.

## 6. Tidak dibangun

Izin beberapa malam sekaligus, batas yang bisa diubah dari layar, jam yang bisa diatur, TTL proposal lebih panjang.
