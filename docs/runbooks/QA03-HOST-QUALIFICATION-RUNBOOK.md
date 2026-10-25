# QA-03 host qualification runbook — AC4 / AC5 / AC6 evidence templates

Operator-owned artifacts for `docs/sprints/verification/QA-03-capacity-and-crash-recovery-qualification.md`.
Handoff context: QA-03-F1 fixed (atomic ledger save); AC4/AC5/AC6 blocked on physical, operator-run
measurements on ASUS (`asus-server`). This file defines what to run and record; it contains
**no measured values**. Every value below marked `FILL` is fixed by the operator and committed to
this runbook copy **before** the session starts — that commit is the preregistration evidence
required by QA-03-AC4 ("preregistered budgets").

Baseline facts come from [the ASUS capacity cross-check](../implementation/ASUS-BOT-CAPACITY-CROSSCHECK.md)
(read-only SSH inventory 2026-09-24): 2 cores / 4 threads i3-6006U, ~1.9 GiB available RAM,
3 LVM volumes on one `sda` spindle, Docker co-tenants including two GitHub Actions runners.

## Preregistration (AC4)

Fill, commit, then start the soak. Do not edit budgets after the run starts; changes reopen preregistration.

| Item | Value |
|---|---|
| Soak window (start UTC / end UTC, 24 h min) | FILL |
| Step schedule (pair × agent-model counts, monotonic) | FILL — suggested shape: 1 pair×1 agent → 2×1 → 2×2 → 2×4; stop step on admission reject |
| Preregistered CPU guard ceiling (host load or PSI cpu) | FILL |
| Preregistered RAM guard ceiling (available bytes / PSI memory) | FILL |
| Preregistered disk guard ceiling (free bytes per mount + reserve) | FILL |
| Preregistered thermal guard ceiling (°C per recorded zone, only zones used in the cross-check) | FILL |
| Preregistered soak abort rule (which reading aborts which step) | FILL |
| Representative workload composition (fixture candidates, Production-like fill/checkpoint rates) | FILL |
| Co-tenants in place during run (must be the actual ASUS co-tenants incl. runners + Docker) | FILL |

Rules carried from the sprint contract and the cross-check:

- Mixed load = representative Production + Research workload co-resident, not a synthetic idle process.
- Training/tuning stays on Lenovo; no model training during the soak.
- No live credentials; simulated exchange or paper fixtures only.
- Admission is measured, never spec-derived: resource ceilings come from these readings, not CPU specs.

## Sampling (AC4, every step)

Reuse the read-only command family from the cross-check; sample every 60 s, log to plain text,
one session per step:

```
date -Is; uptime; free -b; df -B1 / /srv/storage /var/lib/docker; vmstat 1 5
cat /proc/pressure/{cpu,memory,io}
<thermal zone type/temp for the preregistered zones + thermal-throttle counters>
docker stats --no-stream; systemctl --failed
```

Record per step: workload fingerprint per QA-03-AC6 (Production/research process identity and
count — the exact fingerprint PM-06 references) plus CPU/RAM/swap-in/out/disk-free/PSI/thermal
readings, and every admission decision (admit/defer/reject with reason).

## Success criteria (AC4)

- Full 24 h completed, or aborted early with the preregistered abort rule recording the reason.
- No step exceeds a preregistered ceiling without the guard firing; each guard outcome recorded.
- Final table: measured safe headroom per resource for each workload fingerprint. This becomes the
  capacity ceiling source referenced by `orchestration/resources.py` admission, not spec defaults.

## Storage mounts and shared-spindle contention (AC5)

The mount inventory measured 2026-09-29 (`/`+/tmp+/var/tmp+`/home/kesawa` all on mount `/`;
`/var/lib/docker` and `/srv/storage` separate LVs; all LVs live on one `sda` spindle) is recorded
in [capacity-evidence.md](../quality/capacity-evidence.md) as `UNVERIFIED (pending coordinator
sign-off)`. To convert it:

1. Attach the thawed soak reading for each measured path (free bytes, PSI io during load steps).
2. Give the coordinator's sign-off row below:

| Sign-off item | Value |
|---|---|
| Coordinator reviewer session / SHA | FILL |
| Decision: mount inventory verified as-is | FILL |
| Decision on `orchestration/resources.py` per-volume reserve multiplication treating the 3 LVs as independent while sharing one `sda` spindle (accepted defect vs accepted-with-margin argument) | FILL |
| `resolve_path_mount().shared_with` population confirmed non-hardcoded for the soak configuration | FILL |

## Unattended 12-hour qualification (AC6)

Run AFTER a successful soak baseline. Preconditions: single-writer process for the durable risk
state (OS lock held), no second writer, no credentials used beyond what the fixture needs.

| Item | Value |
|---|---|
| Window (start UTC / end UTC, ≥12 h, operator acknowledgement demonstrably absent) | FILL |
| Injected incident schedule (disk-full probe, worker SIGKILL, restart, network loss) | FILL |
| Expected single-writer durable risk state behavior (no clobber, no lost revision) | FILL |
| Expected no-blind-order-retry behavior on restart (order identity preserved, no duplicate submit without resolution) | FILL |

Record per incident: timestamp (UTC), injected trigger, observed process outcome, state-store
outcome, any operator remedy, and whether behavior matched the expected row. An incident resolved
only because the operator happened to be present is a FAILED outcome for that row.

Success: every injected incident recovered within the preregistered bound; durable risk state
survives kill/restart with revision intact; no blind order retry; all outcomes named in the
qualification record.

## Where results go

1. Create one artifact file per session under `docs/quality/` (operator's naming: `qa03-soak-<date>.md`,
   `qa03-unattended-<date>.md`) with the filled tables above plus raw command output.
2. Update [capacity-evidence.md](../quality/capacity-evidence.md): profile rows `UNVERIFIED` →
   the measured verdict, linking artifact files.
3. Coordinator re-opens the independent QA-03 review with a new SHA; only review converts
   QA-03 REVIEW → DONE. This runbook changes no status anywhere.
