# ADR-016 — Runtime Research multi-pair (I2) dan Shared Market Runtime (B1)

Status: **DRAFT 2026-10-07**, menunggu review independen dan keputusan pemilik. Slice 1 ada di kode sejak 2026-10-07; slice 2-4 dibangun 2026-10-09 atas permintaan pemilik ("selesaikan semua yang tersisa di level code") di `evaluation/shared_cash.py` + `cli/shared_cash.py`, memakai Portfolio Shadow RW6-01 sebagai satu pool/ledger (MVP-02-HANDOFF). Belum direview dan belum tersambung ke API eksperimen konsol.

## Konteks

Runtime Research memutar satu pair per child experiment dengan modal sama rata (D7). C04 (momentum lintas-pair), C11 (alokasi inverse-volatility, butuh `available_cash_idr`, ADR-013) dan C12 (kekuatan relatif) membaca beberapa pair dalam satu frame, sehingga tidak bisa dijalankan sebagai child independen. ADR-011 (diterima 2026-10-05) memilih Opsi B untuk Production: pair boleh dipakai bersama beberapa agen tetapi hanya satu posisi terbuka per pair; ADR-010 tetap berlaku sampai program ini lolos review independen.

B1 (Shared Market Runtime, ADR-008) adalah desain terpisah untuk satu pemilik WebSocket dengan journal dan fan-out terbatas; shadow `run` sekarang memakai bar publik hasil polling.

## Keputusan yang diusulkan

1. **Frame lintas-pair kausal** (slice 1, SELESAI): `runtime/multi_pair.py`. Pair masuk frame hanya bila bar tertutup terakhirnya tepat pada `as_of`; pair yang tertinggal dikecualikan dengan alasan bernama, tidak pernah dibawa maju. `available_cash_idr` diteruskan apa adanya, `None` tetap tidak tersedia. Strategi tetap murni dan hanya mengembalikan intent.
2. **Eksekusi lintas-pair** (slice 2): satu ledger dan satu pool kas untuk satu experiment multi-pair; reservasi kas atomik per timestamp dalam urutan deterministik (kebijakan prioritas, lalu id strategi, lalu id intent, sama dengan J6-4); satu posisi terbuka per pair; tiap pair punya OMS child sendiri di bawah ledger yang sama. Batas Production dari Risk Policy v1.2 (maks 2 slot pair, 25% ekuitas per pair, 50% terpakai) berlaku di simulator agar bukti sebanding.
3. **Semantik manifest** (slice 3): experiment multi-pair adalah jenis baru (`mode: shared_cash`), bukan child independen; ia menolak strategi non-lintas-pair dan sebaliknya. Identitas eksperimen memuat daftar pair terurut dan kebijakan prioritas. Eksperimen lama tidak berubah.
4. **Bukti** (slice 4): hasil per pair dan agregat dilaporkan terpisah; tidak ada total IDR yang menggabungkan unit berbeda (B5 `fx_valuation`); metrik kosong tetap UNAVAILABLE.
5. **B1** tetap terpisah: tidak dikerjakan sebelum ada host dan kolektor yang berjalan, karena fan-out dan journal baru bernilai bila ada konsumen nyata.

## Invarian yang harus dibuktikan tes sebelum slice 2 diterima

- Keputusan di T tidak berubah oleh bar setelah T (sudah dites untuk frame dan replay keputusan).
- Dua pair yang meminta kas bersamaan menghasilkan reservasi yang sama pada setiap jalan ulang.
- Kas tidak pernah dihitung dua kali dan tidak pernah negatif; fee dihitung sekali.
- Kill di tiap batas transaksi menghasilkan satu efek finansial (pola `AtomicSettlement`).
- Tidak ada jalur impor dari komposisi Research ke kapabilitas tulis Production.

## Konsekuensi

Slice 2-4 adalah program dengan sprint, handoff dan review independen (AGENTS.md); estimasi kasar beberapa hari kerja agen plus review. C04/C11/C12 tetap `CATALOG_ONLY` di katalog sampai slice 3 selesai. Slice 1 tidak mengubah perilaku runtime yang ada.

## Alternatif yang ditolak

- Menjalankan strategi lintas-pair sebagai child independen: memutus definisinya (ranking membutuhkan semua pair pada timestamp yang sama).
- Memberi strategi akses ke ledger/kas langsung: membalik arah dependensi (ADR-013).
