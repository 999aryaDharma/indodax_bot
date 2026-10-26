# ADR-017 - Spindle-level disk reserve as the QA-03 AC5 contention unit

Status: DRAFT (owner decision pending; PSI io evidence from the 2026-10-25 AC4 soak feeds it)

## Context

ASUS has one physical disk (`sda`, 500 GB) carrying three logical volumes used by the
runtime: `/` (root: state, observation, /tmp), `/var/lib/docker`, and `/srv/storage`
(Research artifacts; candidate home for large datasets).

`orchestration/resources.py` capacity guards enforce a free-space reserve **per volume**.
That accounting treats the three LVs as independent devices. Physically every byte written
to any of them consumes and contends for the same spindle `sda` — the measured mount
inventory (`docs/quality/capacity-evidence.md`, AC5, 2026-09-29) groups `/` + `/tmp` +
`/var/tmp` + `/home/kesawa` on st_dev 64768 and records `shared_with` groups per spindle.

QA-03-AC5 requires capacity guards to "resolve each configured path to its actual mount and
account for shared physical disk contention". The current code does the former (post-fix)
but not the latter: `resolve_path_mount().shared_with` is populated from measured groups in
evidence, yet the **reserve arithmetic** does not aggregate across volumes sharing a spindle.

## Options

**A. Accept per-volume reserves with a margin argument (no code change).**
The controller-level disk guard (`/` free < 10 GiB ABORT) plus the observed dips
(26-day baseline: min 7.15 GiB free on `/`) bound the risk. A write on `/srv/storage`
cannot corrupt `/` reserves, because each LV's own reserve is enforced before its write.
Reserves protect against *exhaustion*, not *latency*; contention shows up as I/O PSI, which
JOB-02 admission already watches.

**B. Spindle-level reserve unit (code change).**
Reserve arithmetic aggregates: a path's available headroom = min(own-volume free, spindle
free − sum of other volumes' reserved-but-unwritten demands). `resolve_path_mount()`
already returns the contention group; `shared_with` consumption makes the guard
spindle-correct. Cost: new arithmetic in `resources.py` + regression tests; must not
over-block (three volumes each reserving the full min would freeze admission on 2 GB RAM
hosts).

**C. Hybrid: keep per-volume reserves; spindle contention via measured PSI io.**
Per-volume reserve stays; the shared-spindle effect enters through the preregistered PSI io
guard in JOB-02/QA-03 (some avg10 thresholds), so contention is *measured and observed* rather
than *modeled*. Cost: zero code change; a runbook amendment + evidence wiring.

## Decision

PENDING. Leaning **C** unless the AC4 soak shows sustained PSI io `some avg10` above the
preregistered ceiling during normal mixed load — then **B** becomes justified as a real
correctness defect, not defense-in-depth.

## Consequences

- A/C: QA-03-AC5 closes with an evidence amendment to `capacity-evidence.md` (measured
  groups + PSI guard), no code change; reviewer must accept the margin argument.
- B: touches shared admission arithmetic (`orchestration/resources.py`,
  `operations/recovery.py` consumers) → needs a new sprint/CR with regression tests, and
  re-run of `test_operational_recovery.py`.
- Either way the 26-day passive baseline + AC4 soak artifacts are the evidence base; this
  ADR changes no runtime behavior until accepted.

## References

- `docs/quality/capacity-evidence.md` — mount inventory (AC5), 26-day baseline, AC4 soak
- `docs/sprints/verification/QA-03-capacity-and-crash-recovery-qualification.md` AC5
- `docs/implementation/ASUS-BOT-CAPACITY-CROSSCHECK.md` — "separate logical volumes still
  share the same physical disk and contend for I/O"
