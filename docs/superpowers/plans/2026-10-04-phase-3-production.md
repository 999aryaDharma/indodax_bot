# Rencana TDD Fase 3 — Production runtime, venue PALSU saja (AGENT)

Master: `docs/superpowers/plans/2026-10-04-gap-closure-master-plan.md` Fase 3.
Syarat baca: `docs/production/main/*`, ADR-010, RUNTIME-PARITY.
BAGIAN BERTANDA ⛔J6 menunggu keputusan pemilik (lihat
`docs/decisions/OWNER-DECISIONS-2026-10.md` J6); kerjakan bagian lain.
TIDAK ADA kunci trading, TIDAK ADA order nyata. Semua nama diverifikasi
dari kode (eksplorasi 2026-10-04).

## 3.1 Command store durable (J2)

Fakta awal: `api/routers/production_commands.py:65 ProductionCommandStore`
in-process (`dict :68-72`, singleton `app.state :104-109`; restart = hilang).
Audit terpisah append-only: `api/audit.py:42 record_command_audit`
(fail-closed `:57-78` → `CommandAuditError` → HTTP 500);
`api/services/audit_log.py:46 AuditLogStore` SQLite hash-chained
(`append :67-120`, `record :122-144`, `verify_chain :224`);
pre-write INTENT wajib (`production_commands.py:270-283,1296-1297`).
Mode default `control/mode.py:129,139 DurableModeStore(default RECOVERY)`.

- RED test 1: receipt + proposal + idempotency key bertahan setelah restart
  (tutup & buka ulang store di temp DB/SQLite lokal); command ulang dengan
  request-id sama → receipt SAMA, tanpa efek ganda; `expected revision`
  salah → ditolak dengan alasan bernama.
- RED test 2: audit append-only durable (bukan log call), satu writer, fsync;
  rantai `verify_chain` lolos setelah reopen.
- GREEN: SQLite lokal, satu writer per store, tanpa WAL lintas host/domain;
  restart → mode RECOVERY (`DurableModeStore`). Reuse `AuditLogStore`;
  JANGAN ubah API envelope.
- Gate: kill-di-tengah-transaksi → satu efek finansial; receipt idempoten
  tetap ada setelah restart; full `pytest -q` (menyentuh OMS/ledger).

## 3.2 Production composition root (J1)

Fakta awal: `runtimes/production/control_plane.py:1` read-only Production API;
komposisi `:55 create_production_app_from_env` hanya `IndodaxReadOnlyClient
(:114)` + `ProductionIndodaxAccountProvider (:37)`;
`discover_read_only_sources (:106-111)` (never create/write); observasi SQLite
terpisah wajib (`:122-136 OBSERVATION_ROOT_MUST_BE_SEPARATE`); tolak trading key
(`:75-76 TRADING_CREDENTIAL_NAMES`, def `read_sources.py:17`; syarat `:77-97`).
`control/pipeline.py:66 TradingPipeline` (ctor `:69-104`
gateway/constructor/risk_engine/oms_store/order_router/approval_store/authority_gate);
grep `TradingPipeline(` di `src/` = 0 (hanya 5 instansiasi di tests);
rantai: `control/proposal_emitter.py:50` → `control/approval.py:166`
→ `control/authority.py:227` → `execution/order_router.py:32` →
`execution/oms_store.py:23`. `IndodaxTradingClient` = alias
`IndodaxTradingVenue` (`execution/indodax_trading.py:351`); di `src` hanya
`isinstance` check, TIDAK pernah di-start. Venue yang di-start hanya
`DeterministicFakeVenue` (`execution/fake_venue.py:21,216`) via
`cli/reconcile.py:200` (drill offline).

- RED test 1 (integrasi, venue PALSU): agent → proposal → approval
  (hash-bound) → `TradingPipeline` → `DeterministicFakeVenue` →
  ledger/OMS/audit dalam SATU transaksi atom → rekonsiliasi. Pakai temp DB.
- RED test 2 (kill di tiap batas transaksi → satu efek finansial); pre-write
  gate memblokir saat mode/clock/feed/recon/UNKNOWN/risk tak sehat, tiap
  dengan alasan bernama (fail-closed, bukan default).
- RED test 3 (arsitektur): komposisi Research (`paper/research_composition.py`,
  `cli/shadow.py`) TAK BISA me-resolve kapabilitas tulis Production
  (reachability test); modul shared tak impor runtime Production.
- GREEN: entry point BARU di `runtimes/production/` (mis. komposer runtime
  terpisah dari `control_plane.py` read-only — jangan mencampur otoritas);
  default `READ_ONLY`/`DISABLED`; menolak kunci trading kecuali mode eksplisit.
- Gate: full `pytest -q` + ruff strict (control/execution/risk) + review
  independen (safety-critical → boleh 1 siklus darurat tambahan bila
  koordinator mencatat).

## 3.3 Jembatan approval Telegram (M3, M1)

Fakta awal: `control/proposal_emitter.py:50` (idempotensi `intent-{id}`);
`control/approval_telegram.py:34-35` (`INDODAX_APPROVAL_BOT_TOKEN` /
`INDODAX_APPROVAL_CHAT_IDS`; `:384-385` bukan `TELEGRAM_*`; satu proses =
satu polling); first-wins (`:1-8`; `approval.py:291-292`; endpoint
`production_commands.py:1232` + hash-binding `:1285-1294`, audit INTENT
`:1297`); eskalasi `control/incident_escalation.py:1` reuse bot approvals
(first-ack-wins `:12`, `handle_ack :291-300`; env `:42-45`).

- Pasang emitter + approval bot ke root komposisi 3.2; keputusan pertama
  menang lintas channel (dashboard/Telegram); kegagalan delivery alert TAK
  mengubah keputusan trading (test dengan transport palsu).
- Catat: bot NYATA = Fase 5 (butuh token + chat allow-list pemilik); di sini
  hanya transport palsu.

## 3.4 Binding kandidat terpilih (J7, E3)

Fakta awal: infra generik ADA (`verification/release_bundle.py:60-102 create`,
`:105+ verify`, `:220-234 candidate_digests/pair_owner_map`;
`runtime/candidate.py:274-276,338-340 CANDIDATE_DIGEST_MISMATCH`;
`paper/tournament_service.py:851-860 CANDIDATE_HASH_CHANGED`); seed manifest
tiga kandidat ADA; pengikat FINAL untuk akun real TIDAK ADA (J7/E3 NOT BUILT).

- Ikat BTC-C07, ETH-C02, SOL-C02 → hash final model/fitur/skaler/kalibrator,
  ambang, biaya, provenance rilis (reuse `release_bundle.py`).
- Evidence hilang → kandidat `UNBOUND` (tidak bisa diaktivasi), bukan default.
- AdoptionRecord aset existing + allocation policy — sandbox saja.

## 3.5 Risk Policy v1 di kode (DECIDED saja; ⛔J6 OPEN fail-closed)

Fakta awal: `portfolio/allocation.py:91-100` sudah ADA dan cocok
(per-trade 4000 `:91`, open 10000 `:92`, cluster 8000 `:93` +
`cluster_pairs :94`, daily 15000 `:95`, slot 2 `:96`, 25%/pair `:97`,
50% deployed `:98`, drawdown 100000 `:99`, min notional 10000 `:100` +
skip-below-minimum `:1048,1232-1261`); pool 500rb sebagai `initial_equity :740`
tapi `capital_ceiling=None :101` (BELUM diikat); 1 posisi/pair via ownership
(`lifecycle.py:748`, `adoption.py:8`); usang: `control/mode.py:350-352
AutonomousLimits`; `risk/engine.py:51` generik (delegasi
`backtest/risk.py:34-39` fraksi).

- Kerjakan yang DECIDED, satu test per batas (pool, drawdown, per-trade,
  open, cluster, daily brake, 1 posisi/pair, ≤2 slot, 25%/50%, skip
  below-minimum — tidak dibulatkan naik). Ikat `capital_ceiling` bila
  policy mengharuskannya; selaraskan `AutonomousLimits` usang atau tandai.
- ⛔J6 OPEN (J6-1…J6-10) → raise `PolicyUndecided`, blokir eksposur; JANGAN
  beri default. Daftar OPEN ada di OWNER-DECISIONS J6.

## 3.6 Rilis & CI keamanan (J5, PM-06, A4)

Fakta awal: `deploy/release-lab.sh` ADA tapi paper-RC saja (`:80-107` json +
`manifest_sha256`, `chmod 444`) — BUKAN bundle lengkap; CI
`.github/workflows/ci.yml` ADA (pytest+compile+ruff) — secret scan/CVE/SBOM
TIDAK ADA; branch protection = EXTERNAL.

- PM-06: tambah secret scan + audit CVE + SBOM di CI (jangan sentuh
  `deploy.yml`); bundle rilis mengikat identitas kandidat/model/fitur/risk/biaya
  (perluas `release-lab.sh` + test dry-run lokal; reuse `release_bundle.py`).
- Pengaturan branch protection = aksi pemilik (Fase 0/5), catat BLOCKED.

## DoD Fase 3

Semua dengan venue PALSU + temp DB; kill-boundary → satu efek finansial;
gate pra-tulis bernama; full `pytest -q` + ruff strict + `compileall`;
handoff + review independen (safety); GAP-REGISTER + manifest; commit
eksplisit, tidak push. ⛔J6 tetap BLOCKED(owner) dengan `PolicyUndecided`.
