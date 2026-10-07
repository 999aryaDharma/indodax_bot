# J6 Resolutions — Risk Policy v1.1 (owner-delegated 2026-10-05)

Status: DECIDED (pemilik mendelegasikan pilihan ke agent 2026-10-05;
nilai di bawah ini berversion dan mengikat sampai diamandemen).
Aturan: nilai provisional bertanda (P) direvisi setelah bukti venue
(G5/J4); butir bertanda (E) tetap evidence-gated — keputusan ≠ bukti.

## J6-1 Sisa risiko di stop (mengganti OPEN §1)

- Sisa risiko posisi = rugi jarak-stop + allowance biaya 0,3% notional +
  allowance slippage 0,5% notional (P).
- Trailing stop: sisa risiko dihitung ulang dari level stop berjalan tiap
  bar; stop modeled, bukan worst-case gap/outage (dinyatakan eksplisit).

## J6-2 Reset daily-stop (mengganti OPEN §2)

- DITOLAK: reset otomatis. Latch daily-stop hanya dibuka oleh approval
  operator eksplisit, paling cepat hari UTC berikutnya, setelah rekonsiliasi
  HEALTHY segar + nol UNKNOWN. Tidak pernah membuka latch drawdown/halt/
  insiden (tetap manual + periode risiko baru).

## J6-3 Arus kas eksternal (mengganti OPEN §3)

- Formula PROPOSED diterima: peak dan equity disesuaikan sebesar F pada
  aliran terverifikasi; yang dikreditkan = neto diterima setelah fee
  transfer (fee bukan basis equity).
- Aliran non-IDR divaluasi IDR pada timestamp kredit memakai rate venue;
  tanpa valuasi → aliran UNKNOWN → blokir entry (tidak mereset drawdown).
- Rekonsiliasi + deduplikasi aliran wajib sebelum penyesuaian peak.

## J6-4 Ranking (mengganti OPEN §6)

- Tetap urutan deterministik: policy → strategy ID → intent ID.
- Ranking by expected edge per risk TETAP masa depan (butuh CR: horizon
  sama, identitas estimator/kalibrasi/biaya, perilaku skor hilang).
  Probabilitas mentah lintas model tidak comparable (asumsi dilarang).

## J6-5 Timeout/TIF/exit darurat (mengganti OPEN §7)

- Entry limit TTL 120 dtk tak terisi → cancel, tanpa reprice otomatis
  (reprice = proposal baru via approval) (P).
- TIF entry: GTC. Tidak ada market chasing; entry selalu limit-first.
- Exit darurat market HANYA via approval eksplisit; sampai kebijakan
  eksekusi darurat terkualifikasi, default = cancel entry + kelola manual.
- Tipe order tak didukung → reject tanpa fallback implisit.

## J6-6 Proteksi venue/Deadman (E) (mengganti OPEN §8)

- Konfigurasi wajib: heartbeat 30 dtk, countdown Deadman 120 dtk per pair
  (mengikuti contoh dokumentasi), sebelum aktivasi tanpa pengawasan.
- Interaksi Deadman × order protektif/exit + persistensi saat host/network
  loss + semantik fill/cancel WAJIB diverifikasi di alur demo/venue (E) —
  `stoplimit` di respons read bukan bukti API create-stop.

## J6-7 Liquidity gate (E untuk bukti live) (mengganti OPEN §9)

- Spread ≤ 0,25%; depth executable near-book ≥ 5× notional rencana
  (total dalam band, tiap sisi tercatat); impact ceiling 0,20% (P, pilih
  batas bawah konservatif dari rentang 0,20–0,25%).
- Freshness: bar ≤ 120 dtk; order book executable ≤ 10 dtk (P).
- Pair tak eligible → tanpa eksposur baru; exit pereduksi risiko tidak
  diblokir oleh aturan likuiditas entry-only. Volume 24 jam saja tidak
  cukup (tetap).

## J6-8 Drawdown/retirement per agent (mengganti OPEN §10)

- Allowance per agent: IDR 30.000 (3 × 30.000 = 90.000 < floor 100.000
  pool — konsisten).
- Diagnostik degradasi: rolling 30 closed trade (net expectancy, slippage
  observasi, kalibrasi) — diadopsi dari PROPOSED.
- Return-to-shadow otomatis: 2 bulan negatif beruntun + expectancy negatif
  rolling-30. Retirement penuh butuh approval. Slippage observasi > 2×
  model rolling-30 → flag review (bukan auto).
- Kualifikasi ≥90 hari DAN ≥100 forward trade tak tergantikan (tetap).

## J6-9 Notifikasi (mengganti OPEN §11)

- Kanal: approvals Telegram bot (bukan email; email tidak ditawarkan).
- Feed tak sehat > 120 dtk → UNKNOWN; UNKNOWN persisten > 30 mnt →
  insiden CRITICAL + eskalasi (interval 10 mnt, ≤3, mengikuti default
  modul eskalasi).
- Kriteria heartbeat gagal: 3 heartbeat terlewat beruntun.
- Ack membisukan/mengeskalasi notifikasi, tidak pernah membuka gate.

## J6-10 Operasi/launch/benchmark (mengganti OPEN §12–14)

- Disk: warn 80%, no-new-entry 90% per mount + absolut 5 GiB free (P).
- Maintenance dengan posisi terbuka: dilarang kecuali proteksi
  terverifikasi; tanpa rollback/failover live otomatis.
- Staged launch: fase-1 (1 kandidat MANUAL_APPROVAL) butuh ≥30 hari +
  ≥30 closed trade + 0 insiden Critical; fase-2 (+1 agent) +30 hari dan
  drawdown < 50.000; fase-3 (3 agent) total ≥90 hari DAN ≥100 trade (G3).
- Benchmark: cash + buy-and-hold per pair, termasuk biaya (P).

## v1.2 — amandemen pemilik (2026-10-07)

Pemilik meninjau v1.1 dan mengonfirmasinya, dengan amandemen berikut atas
celah yang belum dijawab v1.1. Nilai v1.1 yang diganti tetap tercatat di
atas sebagai riwayat.

- J6-1: sisa risiko per unit = `max(entry − stop, 0)` + allowance biaya
  0,3% + slippage 0,5% notional. Floor = allowance (0,8% notional); tidak
  pernah negatif, juga saat trailing stop melewati harga entry.
- J6-5: TTL entry limit **900 dtk (15 mnt)**, menggantikan 120 dtk (P).
  Toleransi harga saat submit: tolak bila best ask bergeser > **0,3%** dari
  harga proposal (`ENTRY_PRICE_DRIFT`); referensi harga tidak ada → tolak.
  Tetap tanpa reprice otomatis, GTC, exit darurat hanya via approval.
- J6-7: depth dihitung pada **sisi yang dikonsumsi** (BUY → ask, SELL →
  bid), dijumlah dalam **best price ± 0,20%** (= impact ceiling), unit
  **notional IDR**. Umur book diukur dari timestamp **yang lebih tua** dari
  (server venue, terima lokal); tanpa timestamp server → pakai terima lokal.
- J6-9/J6-10: syarat fase-1 menambah dua bukti: (a) tes delivery CRITICAL ke
  bot approvals Telegram yang diterima dan di-ack, tercatat; (b) drill
  restore ke root baru (backup → transfer → restore → rekonsiliasi cocok),
  sekali sebelum fase-1 dan sesudah tiap upgrade besar. Drill rollback
  release tidak diwajibkan.
- J6-2, J6-3, J6-4, J6-6, J6-8 dan sisa J6-9/J6-10: dikonfirmasi seperti v1.1.

## Implementasi

Nilai di atas mengikat sebagai policy; Task 3.5 (Risk Policy di kode)
mengimplementasikannya + test per batas pada sesi berikutnya. Sampai
diimplementasikan, raiser `PolicyUndecided` tetap untuk bagian OPEN lama.
