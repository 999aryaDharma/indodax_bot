# Keputusan pemilik yang ditunggu — Oktober 2026

Tanggal: 2026-10-04. Status: SEBAGIAN TERJAWAB 2026-10-05 (lihat bagian Jawaban).
Agent menyiapkan opsi/rekomendasi/dampak saja; agent TIDAK memilih
(kecuali J6 yang didelegasikan eksplisit pada 2026-10-05).
Tanpa jawaban, butir terkait ditandai `BLOCKED(owner)` dengan alasan bernama;
nilai default dilarang (fail-closed: `PolicyUndecided` / `UNAVAILABLE`).

Prioritas baca (lihat catatan goal): **J9, A3, J6** dulu — tanpa ketiganya,
Fase 1–2 selesai lalu Fase 3–4 banyak berhenti di BLOCKED.

## J9 — Di mana Production Main benar-benar berjalan? (DECISION / EXTERNAL)

Konteks: dokumen frozen menyatakan Production Main live di ASUS dan membaca
akun/portfolio Indodax real; inspeksi read-only 2026-10-01 tidak menemukan
unit trading, container, atau proses di asus-server (`GAP-REGISTER.md` J9;
`CLAUDE.md` §1). Klaim "live" diperlakukan sebagai klaim pemilik yang belum
terverifikasi.

- Opsi A: ASUS adalah host Production (tetap). Konfirmasi nama unit/container
  yang menjalankan Production Main agar inspeksi ulang bisa memverifikasi.
- Opsi B: Production Main belum berjalan di mana pun; ASUS hanya calon host.
  Dokumen yang menyebut "live" dikoreksi menjadi target/plan.
- Opsi C: host lain (sebutkan). Perlu profil host + runbook akses baru.

Rekomendasi: Opsi A atau B dengan bukti (nama unit + output inspeksi),
karena J9 memblokir N1, Fase 5 (G5, kualifikasi ASUS L1–L3/L6), dan semua
klaim kesiapan.

Dampak: jawaban A → Fase 5 jalan dengan izin aksi spesifik per tugas;
jawaban B → N1 ditutup via koreksi dokumen + Fase 5 disiapkan sebagai
rencana homelab baru. Butir terbuka setelah diputuskan: N1, J3, L1–L6, G2.

## A3 — Kebijakan merge/push `dev` → `main` dan `deploy.yml` legacy (DECISION)

Konteks: `.github/workflows/deploy.yml` men-deploy bot legacy ke VM GCP pada
setiap push ke `main` (terverifikasi: file ada; `GAP-REGISTER.md` A3).
Sekitar 40 commit di `dev` belum di-merge/push/decommission (A1).

- Opsi A: bekukan `deploy.yml` legacy (nonaktifkan workflow) sebelum merge
  apapun ke `main`. Perlu keputusan eksplisit karena menyentuh CI
  (single-writer) dan deployment historis.
- Opsi B: pertahankan `deploy.yml` apa adanya; `dev` tidak pernah di-merge
  ke `main` (rilis via artefak/bundle saja, mis. `release-lab.sh`).
- Opsi C: ganti `deploy.yml` dengan pipeline baru yang men-deploy sistem
  baru (butuh CR + kualifikasi host; di luar lingkup fase ini).

Rekomendasi: Opsi A atau B diputuskan sebelum Task 1.1/1.2 selesai, karena
review rentang `dev` (A1) tanpa kebijakan merge berisiko deployment legacy
yang tidak disengaja.

Dampak: membuka A1 (strategi integrasi), J5/PM-06 (bukti rilis), dan seluruh
pekerjaan rilis. Tanpa jawaban: tidak ada merge/push (batas keras tetap).

## J3 — Kunci view-only Indodax + allow-list Tailscale (EXTERNAL, perlu aksi pemilik)

Konteks: G5 (smoke view-only: timestamp/recvWindow/rate-limit/outage,
rekonsiliasi diperpanjang, kemunculan fee/pajak di fill real) dan L5
(homelab Phase 1 read-only) membutuhkan kunci view-only + allow-list
identitas Tailscale Serve (ADR-011-tailscale; isolasi jaringan Research
agar header tidak bisa dipalsukan — K8).

- Opsi A: pemilik menerbitkan kunci view-only baru + allow-list operator,
  diberikan lewat jalur rahasia yang sudah disepakati (tidak via repo/log).
- Opsi B: tunda G5/L5; Fase 5 hanya menyiapkan skrip + runbook yang sudah
  dites lokal (status `BLOCKED(owner:view-key)`).

Rekomendasi: Opsi B sebagai default sampai kunci tersedia; skrip smoke
ditulis agar siap jalan dalam satu perintah saat kunci tiba.

Butir terbuka setelah diputuskan: J3 (G5), L5, K8, D1 (verifikasi fee dari
fill real), J4 (sebagian: semantik venue tulis tetap butuh keputusan lain).

## H2 — Terima atau tolak ADR-011 (banyak agent per pair) (DECISION)

Konteks: ADR-011 adalah DRAFT yang belum diterima; ADR-010 menegakkan
kepemilikan pair eksklusif (`PAIR_ALREADY_OWNED`). Menerima ADR-011 butuh
atribusi posisi, arbitrase fill, dan otoritas exit (lingkup sprint besar +
rencana sendiri + review).

- Opsi A: tolak ADR-011 (tetap ADR-010). H2 ditutup; E1 lintas-pair
  (C04/C11/C12) tetap BLOCKED(by-design) kecuali ada CR baru.
- Opsi B: terima ADR-011. Perlu CR → ADR diterima → runtime multi-pair +
  `available_cash_idr` (ADR-013) → implementasi + review independen.

Rekomendasi: Opsi A untuk sekarang (sistem berjalan dengan satu posisi per
pair sesuai Risk Policy §6), kecuali pemilik menginginkan riset multi-agent
sebagai prioritas — maka Opsi B dijadwalkan sebagai program tersendiri.

Butir terbuka setelah diputuskan: H2; bila diterima: E1 (C04/C11/C12), I2.

## J6 — 10 butir OPEN Risk Policy v1 (DECISION; sebagian memblokir Fase 3)

Konteks: `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`. Yang DECIDED
sudah bisa dikode (pool IDR 500.000; drawdown absolut 100.000; per-trade
≤4.000; open ≤10.000; cluster ≤8.000; daily brake 15.000; 1 posisi/pair;
≤2 slot; ≤25%/pair; 50% deployed; skip di bawah minimum — Task 3.5).
Yang OPEN di bawah ini diimplementasikan sebagai `PolicyUndecided` yang
memblokir eksposur baru; jangan beri default.

| # | Butir OPEN | Opsi yang perlu dipilih pemilik |
|---|---|---|
| J6-1 | Definisi sisa risiko di stop untuk posisi existing, allowance biaya/slippage, trailing stop (§1) | formula konservatif + perlakuan trailing |
| J6-2 | Reset otomatis daily-stop (§2) | izinkan reset harian otomatis dengan syarat, atau tetap manual-resume |
| J6-3 | Formula cash-flow eksternal + fee transfer + valuasi IDR aliran non-IDR (§3) | setujui formula PROPOSED + semantik yang OPEN |
| J6-4 | Ranking by expected edge per risk pengganti urutan deterministik (§6) | horizon, estimator/kalibrasi/identitas biaya, perilaku skor hilang |
| J6-5 | Timeout entry, batas cancel/reprice, toleransi harga/slippage, TIF, semantik exit darurat (§7) | pilih nilai + semantik tiap kebijakan |
| J6-6 | Proteksi venue/Deadman + disconnect (§8) | hasil verifikasi protektif di alur demo/venue + interaksi Deadman |
| J6-7 | Angka liquidity gate: impact ceiling, band harga depth, sisi, unit quote, origin timestamp, freshness bar-vs-book (§9) | satu angka tiap parameter |
| J6-8 | Allowance drawdown per agent + ambang retirement/return-to-shadow (§10) | allowance, confidence/sample, ambang drift/slippage |
| J6-9 | Kanal notifikasi, durasi stale-UNKNOWN, kriteria heartbeat gagal, interval retry/eskalasi (§11) | kanal + angka + bukti delivery |
| J6-10 | Ambang disk per mount, perlakuan posisi saat maintenance, drill restore/rollback (§12); kriteria durasi/trade/insiden tiap fase staged launch (§13); seri benchmark + asumsi biaya (§14) | angka + kriteria tiap fase |

Rekomendasi: jawab J6-3, J6-5, J6-7 lebih dulu (memblokir binding biaya dan
eksekusi); sisanya boleh bertahap karena kode sudah fail-closed tanpa
jawaban. Butir terbuka setelah diputuskan: Task 3.5 bagian OPEN, J7, M2, L7.

## G1 — Istilah numerik evaluator (DECISION)

Konteks: "materially negative" dan "stable plateau" (spec 11) harus
diversion-kan sebelum run promosi; sampai saat itu evaluator memancarkan
`BLOCKED_POLICY` (fail-closed, bukan default).

- Opsi A: pemilik menetapkan ambang numerik berversion (mis. definisi di
  spec 11 + nomor versi kebijakan).
- Opsi B: tunda; evaluator tetap `BLOCKED_POLICY` dan promosi tidak jalan.

Rekomendasi: Opsi A dalam satu amandemen spec-11 kecil (satu CR),
karena tanpanya G2/SHADOW-03 dan promosi kandidat tidak bisa lolos gate.

Butir terbuka setelah diputuskan: G1, alur promosi kandidat.

## C4 — Deklarasi periode sealed baru (DECISION)

Konteks: riwayat eksposur split sealed 2024/2025 sudah terkonsumsi oleh
pekerjaan sebelumnya (R-03, ADR-002); klaim sealed baru butuh periode yang
benar-benar belum terlihat.

- Opsi A: pemilik mendeklarasikan periode sealed baru (rentang tanggal +
  pair) yang belum dipakai; dicatat dan dikunci sebelum klaim sealed.
- Opsi B: tidak ada klaim sealed sampai deklarasi ada; hasil dilaporkan
  sebagai validasi biasa, bukan sealed.

Rekomendasi: Opsi A bila pemilik butuh klaim sealed dalam 1–2 kuartal;
jika tidak, Opsi B (tidak menghambat Fase 1–3).

Butir terbuka setelah diputuskan: klaim sealed mana pun; C4.

## F5 — Penandatanganan artefak & mekanisme sandbox ASUS (DECISION)

Konteks: ADR-009 membiarkan terbuka kebijakan signing transfer artefak dan
mekanisme sandbox pastinya di ASUS; tidak ada signature yang diklaim (F5).
Tanpanya, F4 (install model ke ASUS) tidak bisa jalan.

- Opsi A: tanda tangan hash (mis. cosign/minisign) + verifikasi sisi
  penerima; sandbox = worker terisolasi yang sudah didesain
  (`runtime/model_sandbox.py`: 250 ms/call, 512 MiB, cooldown).
- Opsi B: mekanisme alternatif pilihan pemilik (sebutkan) dengan runbook
  promosi Lenovo→ASUS yang diperbarui.

Rekomendasi: Opsi A (paling kecil perubahannya dari yang sudah ada:
`scripts/package_models.py`/`install_models.py` + runbook
`docs/runbooks/model-promotion-lenovo-to-asus.md`).

Butir terbuka setelah diputuskan: F5, F4, G2 (bukti forward bermodel).

## K7 — Pilihan statusline (DECISION; kecil)

Konteks: halaman-halaman lolos test + smoke route, belum diverifikasi mata
atau pixel-match ke frame mobile (500 px); statusline menunggu pilihan
pemilik (`PRODUCTION-READINESS`, `DESIGN-COVERAGE.md` 06).

- Opsi A: pemilik memilih varian statusline (dari frame `dashboard.pen`
  read-only atau deskripsi tekstual) → diverifikasi visual.
- Opsi B: tunda verifikasi visual; frame tetap LIMITED dengan alasan
  bernama.

Rekomendasi: Opsi B sampai Fase 6 tiba; keputusan satu baris ini murah
bila diambil lebih awal.

Butir terbuka setelah diputuskan: K7, K2 (naik LIMITED→DONE per frame).

## E1 — Definisi strategi yang belum runnable (DECISION; membuka Fase 4)

Konteks: katalog menandai pemblokir bernama (`strategies/store.py`
BLOCKERS): C08 (periode EMA tak terdefinisi di spec), C10/C07 (sumber
regime), S03 (sumber pump flag), S06 (konteks listing). S01/S04/S05/S07/S08
butuh data order-book/spread forward (B3 — EXTERNAL waktu, bukan keputusan).

| Butir | Yang perlu diputuskan |
|---|---|
| C08 | periode EMA (dan sumber/definisinya di spec) |
| C10/C07 | sumber regime (`runtime/regime`?) + perilaku abstain bila hilang |
| S03 | sumber pump flag |
| S06 | sumber konteks listing |
| B3/S-book | kapan koleksi LOB forward ≥90 hari dimulai (aksi waktu, bukan hanya keputusan) |

- Opsi A: pemilik menetapkan tiap sumber/parameter → satu sprint kecil per
  blocker (versi strategi baru, tidak mengubah yang lama).
- Opsi B: biarkan BLOCKED; S-book tidak dibangun dari candle (larangan
  keras tetap).

Rekomendasi: putuskan C08 + sumber regime dulu (murah, membuka C07/C10);
S-book/S03/S06 bisa menunggu koleksi forward (Fase 5).

Butir terbuka setelah diputuskan: Fase 4 per strategi; F2 (konversi d03/d04
hanya bila arsitektur + preprocessing terdokumentasi); F3 (M04 sebagai input
risk hanya via CR + ADR baru).

---

## Jawaban pemilik 2026-10-05 (dicatat verbatim + interpretasi agent)

- **J9: Production berjalan di ASUS.** = Opsi A dikonfirmasi. Tindak lanjut:
  N1 butuh verifikasi ulang keberadaan unit di ASUS (nama unit/container
  dari pemilik belum diberikan → diminta saat kualifikasi host).
- **Klarifikasi 2026-10-05: ASUS belum berisi project ini.** Project lain ada
  di ASUS; project trading ini belum disiapkan di sana. Maka: ASUS = host
  target yang ditunjuk (designated), BUKAN host yang sudah live. Klaim
  "live" di dokumen beku = stale → dikoreksi via refresh N1/N2 (bukan di
  interpretasi sebagai running). Deploy pertama = setup segar (clone +
  env + state dir), didukung workflow A3 sesudah fallback clone. Fokus
  sampai pemberitahuan berikutnya: level code (kebijakan J6, runtime,
  komposisi) dengan venue PALSU + DB sementara.
- **A3: sesuaikan dengan alur baru ke ASUS; deploy via main.** = Opsitran:
  `deploy.yml` diganti dari GCP/legacy (`ibs.service`) menjadi alur ASUS
  dengan trigger push ke `main` (+ `workflow_dispatch`). diimplementasikan di
  `dev` sesi ini (CR-20261005), TANPA push/merge (otorisasi push terpisah).
  Deploy nyata pertama butuh: secrets Tailscale/SSH di GitHub environment
  `asus-production` + dry-run via dispatch + reviewer environment.
- **J3: ya, lewat Tailscale Funnel.** = Transport akses diputuskan: Funnel
  (bukan Serve loopback-only). KONSEKUENSI: ADR-011-tailscale §"Do not use
  Funnel" diamandemen; K8 (isolasi) harus dibuktikan ulang di lapisan app
  (Funnel = ingress publik; header identitas wajib ditegakkan di app, bukan
  mengandalkan loopback). Kunci view-only BELUM diterima → J3 tetap
  `BLOCKED(owner:view-key)`.
- **H2: terima ADR-011.** = ADR-011-DRAFT diterima 2026-10-05; jalur Opsi B
  (shared pair, satu posisi terbuka dalam satu waktu) sebagai langkah
  pertama. Konsekuensi: program runtime multi-pair + `available_cash_idr`
  (ADR-013); E1 (C04/C11/C12) dan I2 kini punya jalur (belum diimplementasi).
- **J6: dipakai keputusan terbaik agent (didelegasikan).** = Nilai v1.1 di
  `docs/decisions/J6-RESOLUTIONS-2026-10.md` berlaku sebagai keputusan
  pemilik berversion; butir yang butuh bukti venue (Deadman demo, likuiditas
  live) tetap evidence-gated, bukan dibuktikan oleh dokumen.
- **J6 (2026-10-07): pemilik meninjau v1.1.** = Dikonfirmasi dengan
  amandemen v1.2 (J6-1 floor risiko trailing, J6-5 TTL 15 mnt + toleransi
  harga 0,3%, J6-7 definisi depth, J6-9/10 bukti delivery Telegram + drill
  restore sebelum fase-1). Lihat bagian v1.2 di
  `docs/decisions/J6-RESOLUTIONS-2026-10.md`.
- **E1 (2026-10-07): Opsi A diterima, usulan agent disetujui pemilik.**
  - C07/C10 sumber regime: bar harian UTC lengkap yang sudah tutup; ADX(14)
    (ternormalisasi /100) < 0,20 → `sideways`; ≥ 0,20 dan close > EMA200 →
    `bull`; ≥ 0,20 dan close < EMA200 → `downtrend`; ≥ 0,35 dan close <
    EMA200 → `strong_downtrend`; warmup/gap/close = EMA200 → `unknown`
    (abstain). Umur maksimum observasi 36 jam. Policy
    `regime-daily-adx-ema200-v1`, kode `runtime/regime_source.py`.
    Catatan: C10 v1 sudah memuat `bull`/`sideways`/`neutral`, jadi tidak
    perlu C10 v1.1 untuk label (klaim sebaliknya keliru).
  - C08 1.1.0: tren 1d dan 4h = close > EMA50 dan EMA20 > EMA50 pada bar
    tutup; batas umur 36 jam (1d) / 6 jam (4h); trigger breakout 20 bar 1h.
  - S03: pump flag = return 1 bar > 3 × ATR(14) dan volume z > 4, atau log
    return 24 jam > 0,25; bar ber-flag + 24 jam sesudahnya tidak boleh entry.
  - S06: umur listing = tanggal candle pertama di data kita (batas bawah
    konservatif); `minimum_listing_age_days: 180` tetap.
  - S-book (S01/S04/S05/S07/S08): mulai koleksi order book forward
    BTC/ETH/SOL sekarang; evaluasi setelah ≥ 90 hari coverage PASS; candle
    bukan pengganti.
