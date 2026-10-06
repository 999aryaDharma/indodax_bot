# Handoff GAP-3.4 + GAP-3.6 — Candidate binding + release supply chain (J7/J5)

Implementer: subagent (binding/release/CI); fixes by owner session
(sidecar bare-digest, UNQUALIFIED dry-run status, E501).
Review: R-composer (b) PASS; (c) FAIL (dry-run indistinguishable) → fixed
→ DELTA-PASS (second delta). CI diff additive (jobs + triggers intact).

## Perubahan

- `verification/candidate_binding.py` (BARU): bind BTC-C07/ETH-C02/SOL-C02
  → model/feature/scaler/calibrator hashes + thresholds + cost + release
  provenance (satu skema hash via `release_bundle`); evidence hilang →
  UNBOUND (tidak bisa diaktivasi); pair-ownership penuh ditolak bila tak
  lengkap; adopsi hanya sandbox. Provenance memakai placeholder
  deterministik (`deps-lock-gap34/...`) — BUKAN digest lockfile nyata
  (backlog).
- `deploy/release-lab.sh`: bundle immutable lengkap (write-once,
  chmod 444, sidecar bare-digest + re-verifikasi + `manifest_sha256`
  menutupi field); dry-run (suite skipped) bertanda
  `test_suite_skipped` + `UNQUALIFIED_TEST_SUITE_SKIPPED`, tak terbedakan
  dari qualified — dilarang disalahartikan.
- `.github/workflows/ci.yml`: +jobs secret-scan (gitleaks), cve-audit
  (pip-audit requirements+dev — research/DL runtime belum diaudit,
  backlog), sbom. Job/trigger lama utuh, YAML valid.
- Test: `test_candidate_binding.py`, `test_release_supply_chain.py`
  (dry-run UNQUALIFIED locked).

## Batasan

- Aktivasi akun real TIDAK dilakukan (butuh rilis pemilik). Tanda tangan
  bundle = digest, bukan signature (dinyatakan, bukan diklaim).
