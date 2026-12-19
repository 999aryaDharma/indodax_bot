# CR-20261219 — Resume otomatis setelah deploy

Tanggal: 2026-12-19. Status: **DISETUJUI PEMILIK UNTUK DIBANGUN** (sesi 2026-12-19: "gas commit ke dev, lanjut buat resume otomatis"). Di-deploy ke ASUS 2026-12-19 (`88d8c95`) atas perintah pemilik ("gas push rilis"), **sebelum** review independen; review itu masih terbuka. Sprint: PM-13.

## 1. Masalah

Setiap start masuk `RECOVERY` dengan entry ditahan sampai pemilik menekan Resume. Itu juga berlaku untuk deploy yang direncanakan, sehingga pemilik harus menekan Resume setiap kali versi baru dipasang.

## 2. Keputusan

Setiap start **tetap** masuk `RECOVERY` dengan entry ditahan. Trader menekan Resume sendiri, satu kali, hanya bila semua syarat ini terpenuhi:

1. Proses sebelumnya berhenti dengan rapi. Saat itu ia menulis `clean_stop.json` setelah semua thread yang bisa menulis ke venue berhenti. Catatan dihapus saat dibaca, sehingga hanya berlaku untuk satu start.
2. Saat berhenti, trader memang aktif: mode `MANUAL_APPROVAL`, entry tidak di-pause, kill switch mati.
3. Versi kode (`GIT_SHA`) berbeda dari versi yang berhenti, dan keduanya commit bersih. Reboot server atau restart container memakai versi yang sama, sehingga tetap menunggu pemilik.
4. Daftar agen yang dirilis (`release_id`) sama.
5. Trader mati paling lama 15 menit.
6. Setelah start: 5 rekonsiliasi sehat berturut-turut (±75 detik), tidak ada order `UNKNOWN`, kill switch dan drawdown latch mati, dan semua agen membaca bar terbaru.
7. Pemilik belum mengirim perintah apa pun sejak start (revisi perintah tidak berubah).
8. Semua gate Resume biasa lulus.

Bila syarat 6 belum terpenuhi dalam 15 menit, atau syarat lain gagal, trader berhenti mencoba dan mengirim pesan berisi alasannya. Resume otomatis juga dikabarkan, dicatat di jurnal mode dan audit trail dengan pelaku `system:deploy`. Audit yang gagal ditulis membatalkannya.

Untuk menahan entry setelah deploy, tekan **Pause Entry** sebelum deploy.

## 3. Hubungan dengan aturan lain

- **Invarian PM-03** ("semua start masuk RECOVERY") tidak berubah.
- **SOP Restart** langkah 10 dan **Risk Policy v1** ("explicitly authorized trading") diamandemen: deploy oleh pemilik yang memenuhi §2 dihitung sebagai izin eksplisit itu. Crash, reboot dan restart lain tetap membutuhkan tombol.
- **Izin malam** (CR-20261219-night-permission) tetap mati karena restart dan tidak dihidupkan lagi.
- Setiap entry tetap membutuhkan persetujuan pemilik.

## 4. Risiko yang diterima

- Versi baru yang rusak dapat mulai mengusulkan entry tanpa pemilik menekan Resume. Yang membatasinya: persetujuan per order, semua gate eksekusi, dan batas risiko yang tidak berubah.
- Versi yang berbeda dipakai sebagai tanda deploy. Memasang versi lama kembali (rollback) juga dihitung sebagai deploy.

## 5. Implementasi

`runtimes/production/deploy_resume.py`, dipanggil dari `runtimes/production/trader.py` (`run`). Perintah `rebaseline` menghapus catatan, karena pembukuan baru diubah dengan tangan. Tes: `tests/integration/lab/test_production_deploy_resume.py`.

Deploy pertama yang membawa fitur ini tetap membutuhkan Resume manual: versi lama belum menulis catatan.
