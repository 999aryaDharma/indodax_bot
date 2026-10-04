# Gap Closure Master Plan

> **For agentic workers:** REQUIRED SUB-SKILL: gunakan superpowers:subagent-driven-development (disarankan) atau superpowers:executing-plans. Dokumen ini adalah master plan berfase. **Sebelum mengeksekusi sebuah fase, tulis rencana TDD rinci untuk fase itu** (superpowers:writing-plans, simpan di `docs/superpowers/plans/`), setelah membaca kode yang disebut. Jangan menebak nama fungsi dari dokumen ini; nama di sini hanya penunjuk dari GAP-REGISTER.

**Goal:** Menutup butir GAP-REGISTER (`docs/implementation/GAP-REGISTER.md`) yang bisa ditutup dengan kode, dokumen, dan review, serta menyiapkan runbook/skrip untuk butir yang butuh pemilik, host, atau waktu.

**Architecture:** Urutan mengikuti bagian O register: keputusan pemilik → tata kelola/review → Research (feed, unit, biaya, koreksi) → Production runtime (durable store, komposisi, venue palsu) → strategi → UI → bukti eksternal. Tidak ada fase yang mengotorisasi order sungguhan.

**Tech Stack:** Python 3.11 target (lokal 3.12 `C:/Users/User/miniconda3/envs/ML/python.exe`), pytest, ruff, FastAPI, React 19 + vitest, SQLite (satu writer per store).

**Spec:** `CLAUDE.md`, `AGENTS.md` (otoritatif untuk alur kerja), `docs/implementation/GAP-REGISTER.md`, `docs/production/FROZEN-SYSTEMS.md`, `docs/production/main/SOP-AND-GATES.md`, `docs/implementation/PRODUCTION-RISK-POLICY-V1.md`.

## Global Constraints

- Balas pemilik dalam bahasa Indonesia. Kode, komentar, dan commit mengikuti gaya sekitar.
- Jangan menyentuh kunci live, order/ledger live, atau database runtime. Test memakai DB/data sementara.
- Tidak ada kapabilitas withdrawal. Tidak ada kredensial Production di Research, browser, log, artefak.
- Uang = `Decimal` (teks di wire). UTC dengan tz eksplisit; `available_at <= decision_ts`; bar tertutup saja; tidak ada bfill/imputasi nol; unknown ≠ nol.
- Fail closed: komponen hilang/korup memblokir eksposur baru dengan alasan bernama. Tulis tak pasti = `UNKNOWN`, rekonsiliasi dulu, jangan retry buta.
- Satu writer per store, filesystem lokal, tanpa SQLite WAL lintas host/domain.
- Jangan unpickle/`joblib`-load data eksternal; loader allowlist, hash diverifikasi dulu.
- **Dilarang** merge/push/deploy tanpa izin eksplisit pemilik. `push` ke `main` memicu `deploy.yml` (bot legacy). Jangan edit/commit/revert `dashboard.pen`.
- Stage path eksplisit, jangan `git add -A`. Commit diakhiri `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- `docs/sprints/sprint-manifest.json` adalah satu-satunya otoritas status/DAG. Satu pemilik per sprint, satu reviewer independen; pemilik tidak boleh self-approve.
- Jalur single-writer bersama (manifest, `pyproject.toml`, CI, `main.py`, migrasi): koordinasi lewat `.agents/coordination/protocol.md`.
- Jangan pernah klaim "production ready" dari test lokal. Skip Windows (Linux `/proc`, symlink) harus dijalankan di CI 3.11 Linux; skip bukan PASS.
- Biaya/fee/lisensi/kapasitas host/minimum venue yang tak diketahui adalah **gerbang**, bukan default.

## Review Focus

- Restart di tengah transaksi command/order: satu efek finansial saja, receipt idempoten tetap ada setelah restart.
- Feed shadow putus/lambat/bar ganda: agent tidak menghasilkan keputusan dari bar belum tertutup atau bar lama.
- Biaya `evidence_verified: false`: net PnL harus tetap UNAVAILABLE, bukan dihitung dengan fee tebakan.
- Window data berlubang: strategi/label tidak melintasi gap diam-diam (C01/C05/C06/C09, M03/M05).
- Unit systemd/entry point gagal start karena secret hilang: gagal tanpa mencetak secret, tidak ada dua writer.

Setiap baris dipetakan ke test di fase pemilik kodenya (lihat fase 2, 3).

---

## Peta kerja: siapa yang bisa mengerjakan apa

| Kelas | Arti | Fase |
|---|---|---|
| **AGENT** | Agent bisa selesaikan dengan kode/dok/test lokal | 1, 2, 3, 4, 6 |
| **OWNER** | Butuh keputusan/aksi pemilik | 0 |
| **EXTERNAL** | Butuh host, kunci view-only, waktu forward | 5 (agent hanya menyiapkan skrip/runbook) |
| **FUTURE** | Di luar lingkup (roadmap v1.1+) | 7 |

Dependensi: `0 → (1 paralel 2) → 3 → 5`; `4` dan `6` bisa paralel setelah 1. Fase 3 butuh keputusan J6 sebagian; tanpa itu, kerjakan hanya bagian yang tak bergantung (ditandai).

---

## Fase 0 — Keputusan pemilik (agent TIDAK mengerjakan; agent hanya menyajikan pilihan)

Tugas agent: siapkan satu halaman keputusan (opsi, rekomendasi, dampak) per butir; jangan memilih sendiri.

| ID | Keputusan | Membuka |
|---|---|---|
| J9/N1 | Di mana Production Main benar-benar jalan? Target host? | Fase 5, N1 |
| A3 | Kebijakan merge/push `dev→main`; apa yang dilakukan dengan `deploy.yml` legacy | A1, semua rilis |
| J3 | Kunci view-only Indodax + allow-list Tailscale | G5, L5 |
| H2 | Terima/tolak ADR-011 (banyak agent per pair) | H2, E1 |
| J6 | 10 butir Risk Policy v1 yang OPEN | Fase 3 (bagian bertanda) |
| G1 | Istilah numerik evaluator ("materially negative", "stable plateau") | G1 |
| C4 | Deklarasi periode sealed baru yang belum terpakai | klaim sealed |
| F5 | Kebijakan tanda tangan artefak & sandbox ASUS | F4 |
| K7 | Pilihan statusline | K7 |
| E1 | C08: definisi periode EMA; sumber regime (C10/C07); sumber pump flag (S03), listing context (S06) | Fase 4 |

**Output fase:** `docs/decisions/` entri/CR atau jawaban tertulis pemilik. Tanpa jawaban, tandai blok terkait `BLOCKED(owner)`; jangan pakai default.

---

## Fase 1 — Tata kelola & review (AGENT, kerjakan lebih dulu)

Tujuan: A1, A2, J8, N2, N3, A5 (sebagian).

### Task 1.1: Commit register dan CLAUDE.md
**Files:** `docs/implementation/GAP-REGISTER.md`, `CLAUDE.md` (stage eksplisit; jangan `dashboard.pen`).
- [ ] `git status`, pastikan hanya dua path itu yang di-stage.
- [ ] `python docs/quality/validate_planning.py` dan `git diff --check`.
- [ ] Commit `docs: gap register and CLAUDE.md domain map`. Tidak push.

### Task 1.2: Review independen seluruh rentang `dev` (A1, J8)
**Aturan:** reviewer ≠ pemilik; review komprehensif pertama (AGENTS.md). Critical/Important memblokir; Minor jadi backlog. Satu batch perbaikan lalu re-review delta saja.
- [ ] Daftar commit: `git log main..dev --oneline`. Kelompokkan: approvals/arenas/feed, ADR-015 gate, sandbox, escalation, Phase 5 strategi/model, fix `f1e76bc`.
- [ ] Per kelompok, jalankan skill `code-review` (level high) dan simpan temuan di `docs/sprints/handoffs/REVIEW-dev-range-HANDOFF.md`.
- [ ] J8: verifikasi ulang A01–A16 `CURRENT-STATE.md` terhadap kode; tiap butir diberi status `CLOSED(bukti: file:line/test)` atau `OPEN`.
- [ ] Satu batch perbaikan → test fokus → subsistem → full gate (`python -m pytest -q`, ruff strict di path tersentuh).

### Task 1.3: Perbaiki manifest (A2)
**Files:** `docs/sprints/sprint-manifest.json` (single-writer; klaim lewat protocol).
- [ ] Tambah/repair APP-12/13. Untuk ±10 sprint yang menyebut file tak ada (UI-01, ML-04, JOB-03, SHADOW-01/02, dst.), ganti dengan file yang sebenarnya ada atau tandai sprint ulang; jangan menghapus bukti.
- [ ] `python docs/quality/validate_planning.py`; catat jumlah diagnostik sebelum/sesudah (target: turun, bukan harus 0).

### Task 1.4: Refresh dokumen basi (N2, N3)
- [ ] FEATURE-AUDIT: koreksi bagian shadow (`cli.shadow run` ada, bounded, Research-only). Tandai bagian historis N3 sebagai historis.
- [ ] Update `GAP-REGISTER.md` untuk butir yang tertutup (instruksi CLAUDE.md §5).

### Task 1.5: Lint debt terarah (A5)
- [ ] Perluas daftar path strict ruff di `ci.yml` hanya untuk modul yang sudah bersih (`ruff check <path>` hijau dulu). Jalur CI = single-writer.

---

## Fase 2 — Research: feed, unit, biaya, koreksi (AGENT)

### Task 2.1: Entry point & unit yang benar (B2, H1, L4)
**Files (baca dulu):** `src/indodax_lab/cli/shadow.py`, `cli/collect_market_stream.py`, `orchestration/worker.py`, `deploy/lab-{collector,shadow,worker}.service`.
- [ ] RED: test bahwa `python -m indodax_lab.orchestration.worker` punya `__main__` dan keluar bersih pada SIGTERM (checkpoint di batas trial/fold; artefak parsial tak pernah SUCCESS).
- [ ] RED: test supervisor shadow: loop `cli.shadow run` terbatas yang direstart dengan backoff, satu writer (lease), secret hilang → gagal tanpa mencetak secret.
- [ ] GREEN minimal; perbaiki ketiga unit agar menunjuk modul nyata (`collect_market_stream`, `shadow … run`, worker `__main__`). Validasi unit dengan test statis (path modul ada). Unit **tidak** di-deploy.
- [ ] Putuskan JOB-03: buat `cli/schedule_research.py` atau ubah manifest (koordinasi Task 1.3).

### Task 2.2: Binding fee eksperimen (D1, H4)
- [ ] RED: eksperimen dengan jadwal biaya `evidence_verified: false` → net PnL & rank = `UNAVAILABLE` dengan alasan; jadwal terverifikasi (fixture) → net dihitung, fee sekali.
- [ ] GREEN: bind schedule ke experiment manifest (versi biaya masuk identity hash; ganti = versi baru).
- [ ] Jangan mengisi fee nyata; verifikasi bukti adalah tugas pemilik (Fase 5).

### Task 2.3: Koreksi data berlubang (C1, C2, D5)
- [ ] C1: window TA runtime cukup panjang untuk konvergen atau fitur diberi `INSUFFICIENT_LOOKBACK`; ganti nama `adx_14_1h` atau samakan dengan fitur registry (test paritas nilai).
- [ ] C2: horizon M03/M05 dihitung dalam waktu, bukan jumlah bar (test dengan lubang data). Perubahan semantik = version bump label; evidence digest berubah (catat).
- [ ] D5: gap check C01/C05/C06/C09 → tidak ada entri melintasi lubang (test per strategi). Version bump strategi.

### Task 2.4: Producer bukti Qualification (D2, G3)
- [ ] Producer sampel fee/slippage dan cakupan regime dari data forward nyata (bukan seed); tanpa data = `UNAVAILABLE`.
- [ ] Producer riwayat insiden per kandidat dari `IncidentStore`.

### Task 2.5: Compare & Sharpe (D3, D6) — prioritas rendah
- [ ] Panel Compare: tabel metrik + kurva ekuitas dari laporan eksperimen; Sharpe tetap berlabel gross.

---

## Fase 3 — Production runtime (AGENT; hanya dengan venue PALSU/sandbox)

Syarat: baca `docs/production/main/*`, ADR-010, RUNTIME-PARITY. **Tidak ada kunci trading, tidak ada order nyata.** Bagian bertanda ⛔J6 menunggu keputusan; kerjakan bagian lain.

### Task 3.1: Command store durable (J2)
**Files:** `control/` (ProductionCommandStore), `runtimes/production/`.
- [ ] RED: receipt, proposal, idempotency key bertahan setelah restart (tutup & buka ulang store pada temp DB); command ulang dengan request id sama → receipt sama, tanpa efek ganda; `expected revision` salah ditolak.
- [ ] RED: audit append-only durable (bukan log call), satu writer, fsync.
- [ ] GREEN: SQLite lokal, satu writer, tanpa WAL lintas host. Restart → mode RECOVERY.

### Task 3.2: Production composition root (J1)
- [ ] Baca `runtimes/production/control_plane.py` (satu-satunya akar komposisi yang direview).
- [ ] RED: test integrasi dengan venue palsu: agent → proposal → approval (hash-bound) → `TradingPipeline` → venue palsu → ledger/OMS/audit dalam satu transaksi atom → rekonsiliasi.
- [ ] RED (kill di tiap batas transaksi → satu efek finansial); gate pra-tulis memblokir saat mode/clock/feed/recon/UNKNOWN/risk tak sehat dengan alasan bernama.
- [ ] RED (arsitektur): Research composition tak bisa me-resolve kapabilitas tulis Production (reachability test); shared modul tak impor runtime Production.
- [ ] GREEN: entry point `runtimes/production/` baru; default `READ_ONLY`/`DISABLED`; menolak kunci trading kecuali mode eksplisit.

### Task 3.3: Jembatan approval Telegram (M3, M1)
- [ ] Pasang `proposal_emitter` + approval bot (token `INDODAX_APPROVAL_BOT_TOKEN`, bukan `TELEGRAM_*`) ke root komposisi; keputusan pertama menang; alert gagal tak mengubah keputusan trading.
- [ ] Uji dengan transport palsu; catat bahwa bot nyata = tugas Fase 5.

### Task 3.4: Binding kandidat terpilih (J7, E3)
- [ ] Ikat BTC-C07, ETH-C02, SOL-C02 ke hash final model/fitur/scaler/kalibrator, ambang, biaya, provenance rilis. Evidence yang hilang → kandidat `UNBOUND` (tidak bisa diaktivasi), bukan default.
- [ ] AdoptionRecord untuk aset existing; allocation policy (sandbox saja).

### Task 3.5: Risk Policy v1 di kode ⛔J6 sebagian
- [ ] Kerjakan yang DECIDED (pool 500.000 IDR, drawdown absolut 100.000, risk per trade ≤4.000, open ≤10.000, cluster ≤8.000, daily brake 15.000, 1 posisi/pair, ≤2 slot, ≤25%/pair, 50% deployed, di bawah minimum = skip, tidak dibulatkan naik). Test tiap batas.
- [ ] Butir OPEN (cash-flow eksternal, timeout/TIF, likuiditas, notifikasi, kriteria launch) → raise `PolicyUndecided` dan blokir eksposur; jangan beri default.

### Task 3.6: Rilis & CI keamanan (J5, PM-06, A4)
- [ ] PM-06: secret scan, audit CVE, SBOM di CI; bundle rilis mengikat identitas kandidat/model/fitur/risk/biaya. Pengaturan branch protection = aksi pemilik (Fase 0/5).
- [ ] `release-lab.sh` menulis bundle immutable lengkap (test dry-run lokal).

---

## Fase 4 — Strategi yang belum runnable (AGENT, tergantung keputusan E1)

Satu sprint kecil per blocker; semua versi baru, tidak mengubah yang lama.
- [ ] C08: setelah pemilik menetapkan periode EMA → implementasi + test.
- [ ] C10/C07: sumber regime (`runtime/regime`) → C07 tidak lagi abstain; test eksplisit abstain bila sumber hilang.
- [ ] C04/C11/C12: runtime multi-pair + `available_cash_idr` (ADR-013), lalu cross-pair ranking. Sprint besar; butuh rencana sendiri dan review.
- [ ] S01/S04/S05/S07/S08: **BLOCKED** hingga data order book/spread forward ada (B3, Fase 5). Jangan bangun dari candle.
- [ ] S03/S06: tunggu sumber pump flag/listing context.
- [ ] F2: konversi `d03/d04` hanya bila arsitektur+preprocessing didokumentasikan; tanpa itu tetap tidak dimuat.
- [ ] F3: M04 sebagai input risk hanya lewat CR + ADR baru.

---

## Fase 5 — Bukti eksternal (EXTERNAL; agent menyiapkan skrip & runbook, pemilik menjalankan)

ASUS read-only kecuali pemilik mengizinkan aksi spesifik. Python 3.11 di ASUS lewat container/build standalone.
- [ ] G5 (J3): skrip smoke view-only (timestamp/recvWindow/rate limit/outage, rekonsiliasi diperpanjang, kemunculan fee/pajak). Jalankan hanya dengan kunci view-only dari pemilik.
- [ ] Phase 1 homelab (L5): bangun & uji `deploy/phase1/` secara lokal dulu; deploy menunggu keputusan target host + allow-list (K8 isolasi jaringan).
- [ ] Kualifikasi ASUS (L1–L3, L6): beban campuran, 30-menit/multi-jam/soak 24 jam+, replay 1×/2×/5×/10×, drill backup/restore, clock jump, 429/5xx, disk penuh. Agent menulis skrip; hasil = bukti, bukan klaim.
- [ ] Model ke ASUS (F4): `package_models.py`/`install_models.py` mengikuti runbook, setelah F5 diputuskan.
- [ ] Fee evidence (D1): pemilik mengonfirmasi jadwal fee/pajak → set `evidence_verified` lewat versi biaya baru.
- [ ] Forward evidence (G2): mulai Shadow nyata (L2) setelah Task 2.1; kumpulkan ≥90 hari DAN ≥100 trade tertutup per kandidat tak berubah. Waktu tidak bisa dipercepat.
- [ ] G6 micro-live dan G7: **tidak diotorisasi** oleh dokumen ini.

---

## Fase 6 — Control plane (AGENT)

- [ ] K1: reader autentik untuk rekonsiliasi, lineage rilis, riwayat audit, risk/equity/drawdown, umur order, backup time; tanpa sumber → tetap `UNAVAILABLE`. Regenerasi fixture kontrak hanya yang bergeser.
- [ ] K2: naikkan frame LIMITED→DONE satu per satu sesuai `DESIGN-COVERAGE.md`; update dokumen itu.
- [ ] K3: backend Settings (notifier, key registry, identity) — butuh CR; mulai dari in-app alert feed.
- [ ] K5/K6: event stream produksi (API-05/UI-07) dan transport MCP — masing-masing CR sendiri.
- [ ] UI: gunakan skill `impeccable`/`kumo-design`; skala spasi di `scale.test.ts`; `npm run typecheck && npm test && npm run build`.

---

## Fase 7 — Di luar lingkup (jangan dikerjakan tanpa CR)
B5 (USDT/FX), F6 (DL/graph/foundation/LOB/RL, roadmap v1.1+), L8 (node watchdog terpisah), J10 (dekomisioning bot legacy per modul, hanya setelah bukti paritas), I1 (jangan relabel riwayat shadow lama).

---

## Definition of Done (setiap task)

1. Test fokus RED → GREEN, lalu subsistem; gate repo penuh untuk skema bersama/ledger/risk/OMS/migrasi: `python -m pytest -q`.
2. `ruff check <path tersentuh>` (strict untuk modul baru, line length 100) dan `ruff check src tests --select=E9,F63,F7,F82`; `python -m compileall -q src`.
3. Frontend: `npm run typecheck`, `npm test`, `npm run build`.
4. Docs-only: `validate_planning.py` + `git diff --check`.
5. Handoff `docs/sprints/handoffs/<ID>-HANDOFF.md`, reviewer independen, Critical/Important selesai.
6. Update `GAP-REGISTER.md` dan manifest saat butir tertutup.
7. Commit path eksplisit. **Tidak push/merge.**

## Self-Review

- Cakupan: butir A–N dipetakan ke fase (A→1, B/C/D/G/H→2, J/M→3, E/F→4, L/J3/G2→5, K→6, sisanya 7). O mengikuti urutan 0→5.
- Placeholder: rencana ini sengaja berupa master plan; langkah kode rinci ditulis per fase sebelum eksekusi karena nama fungsi/lokasi harus diverifikasi dari kode (disebut di header).
- Konsistensi: tidak ada tipe/fungsi baru yang diacu lintas task selain yang ditandai "baca dulu".
