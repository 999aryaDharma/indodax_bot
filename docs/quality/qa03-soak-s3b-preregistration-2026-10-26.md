# QA-03 AC4 makeup step S3b — preregistration (committed before launch)

Owner-approved 2026-10-26 (sesi AC4 analysis; owner: arya). Amends
`docs/quality/qa03-soak-preregistration-2026-10-25.md` only for the unexecuted top
rung (deviation D2 of `docs/quality/qa03-soak-2026-10-25.md`); the completed 24 h run
and its evidence remain unchanged.

## What and why

The 2026-10-25 soak executed S3 as 1×1 (2 agents) due to the controller bug
(`run_phase S3 14400 1 1` vs the preregistered 2×2). The preregistered 4-process step
therefore has no measured evidence. This makeup run executes exactly that step.

## Window and schedule

| Item | Value |
|---|---|
| Step | S3b: 2 × 2 (2 btc + 2 eth agents = 4 processes) |
| Duration | 4 h (≥ 4 h wall clock, events 1/min/agent ≈ 240/agent) |
| Start | 2026-10-26 ~15:2xZ (right after this commit) |
| Driver | same `soak_agent.py` semantics, repo checkout moved to dev `9378ed3` (includes the restart-cursor fix `9378ed3`; agents still run on fresh roots, no restart is injected in this step) |
| Guards | identical to the parent prereg (RAM <600 MiB sustained 5 min DEFER; disk `/` <10 GiB ABORT; thermal/load/PSI-mem/swap-in evidence-only with the same sustained thresholds) |
| Collector | same `collect2.sh` 60 s cadence → `s3b.log` |

## Success criteria

- 4 h complete with zero sustained guard violations; per-process event counts ≈ 240;
  measured fingerprint appended to `qa03-soak-2026-10-25.md` as S3b.
- If a guard fires sustained: record DEFER/ABORT with the reason and stop — a failed
  top rung is an admission result (overload scenario), not a soak failure.

## Deviations from the parent prereg acknowledged here

- S3b is executed as a separate 4 h window on 2026-10-26, not inside the original
  24 h window; co-tenant conditions are whatever is live at that time.
- The backtest representative (parent D3) remains out of scope for this makeup; it is
  recorded as an open parent deviation.
