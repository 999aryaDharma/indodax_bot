# Handoff GAP-3.2 — Fake-venue production composition root (J1) + approval bridge (M3)

Implementer: subagent session (errored on delivery but left complete work);
verified + fixed by owner session. Review: R-composer (a) PASS; delta
follow-up fixed gate order (mode-first) + recon report threading.

## Perubahan

- `runtimes/production/write_composer.py` (BARU): `compose_fake_production`
  (capability `production` + venue `fake` only; trading keys refused;
  non-fake venue forbidden), `PreWriteGate` (MODE/CLOCK/FEED/RECON/UNKNOWN/
  RISK named reasons), mode gate FIRST, `reconciliation_report` required
  (None → GateBlockedError; forwarded to pipeline), hash-bound approval,
  `AtomicSettlement` (ledger+OMS+audit satu DB, kill → rollback),
  `FakeApprovalTransport` (first decision wins; delivery failure never
  decides), Telegram bridge wiring.
- `runtimes/production/control_plane.py` read-only TIDAK tersentuh
  (otoritas terpisah).
- Test: `test_production_write_composer.py` (17: mode default DISABLED,
  gate per-reason, trading-key refusal, namespace/venue guards, e2e fake
  agent→fill, kill-boundary single-effect, binding tamper, telegram).

## Bukti

- 17 passed; ruff strict bersih; review (a) PASS; delta fixes (gate order,
  recon threading, stub verify) hijau.
- Hanya venue PALSU + temp DB. Bot nyata = Fase 5 (token + allow-list).
