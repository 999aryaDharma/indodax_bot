# Backup, restore and incident runbook

## Backup plan

Protect immutable manifests and their reachable data, local registry/ledger consistent SQLite backup, approved configs and environment locks. Secret backup is separately access-controlled and excluded from ordinary evidence. Do not copy a live SQLite DB alone while WAL writes are active; use supported backup API or quiesced verified snapshot. Keep at least one independent fault-domain copy according to owner-approved budget/retention. No retention duration or RPO/RTO is claimed established yet.

### Phase 1 schedule (homelab)

- On the host: `indodax-production-backup.timer` daily 03:30 UTC and `indodax-research-backup.timer`
  daily 03:20 UTC (was weekly until 2026-12-10). Re-run
  `sudo sh deploy/phase1/install-backup-timer.sh` after a deploy that changes a timer. Bundles are
  never deleted by the job; a research bundle is ~0.8 GB on the 295 GiB `/srv/storage` LV that the
  live agent stores also write to, so the research job refuses (`INSUFFICIENT_FREE_SPACE`, the
  timer unit fails) unless max(20 GiB, 3x the last bundle) stays free. Prune old research bundles
  by hand (keep the newest week and one per month) until a retention job exists (OPS-03).
- Off host (the Windows laptop): `scripts/pull_offhost_backups.py` copies each new bundle once and
  verifies every file's SHA-256 and the total size against the bundle's own transfer manifest
  (`operations.staging.verify_bundle`) before renaming it into place; a corrupt copy stays as
  `.partial-<bundle>` and never replaces anything. Schedule it daily, after the host jobs, from a
  normal (non-elevated) PowerShell (runs only while the laptop is on and logged in, catches up at next
  logon):

  ```powershell
  $py = "C:\Users\User\miniconda3\envs\ML\python.exe"
  $action = New-ScheduledTaskAction -Execute $py `
    -Argument "D:\bot-trading\scripts\pull_offhost_backups.py --dest D:\indodax-offhost" `
    -WorkingDirectory "D:\bot-trading"
  $triggers = @((New-ScheduledTaskTrigger -Daily -At "12:30"), (New-ScheduledTaskTrigger -AtLogOn))
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
  Register-ScheduledTask -TaskName "indodax-offhost-backup" -Action $action -Trigger $triggers -Settings $settings
  ```

  (12:30 local WITA = 04:30 UTC, after both host jobs.) It needs `ssh asus-server` to work without a
  prompt (key in the agent). Check with `Get-ScheduledTaskInfo indodax-offhost-backup`
  (`LastTaskResult` 0) and the JSON report's `pulled` / `missing_sources`.

## Restore rehearsal

Restore with `python -m indodax_lab.cli.restore_state --bundle <bundle dir> --target <new root>`:
it verifies every checksum before writing, publishes `<new root>/versions/<manifest hash>/`, checks
it again, and refuses (exit 2, `TARGET_NOT_EMPTY`) a target holding anything but earlier restores,
so it can never write into a live state root. It starts nothing; point a service at the printed
`restored_root` yourself. After a crash mid-restore, delete any leftover `<new root>/.active-*.tmp`
file and `versions/.staging-*` directory by hand (they are never active; a leftover `.active-*.tmp`
makes the CLI refuse the target as `TARGET_NOT_EMPTY`); never delete `active.json` or a finished `versions/<hash>`.

Use new empty root, verify backup checksums, load schemas with expected version, run SQLite integrity/foreign-key checks, verify reachable artifact closure, replay deterministic fixture, then compare ledger/checkpoint identities. Record elapsed restore and newest recoverable event to establish RTO/RPO. Fail rehearsal on missing artifacts even if DB opens.

Phase-1 admission (Risk Policy v1.2, J6-10): run this rehearsal once before phase-1 micro-live and after every major upgrade, ending with a reconciliation of the restored root that matches the source. Record the evidence file path; `operations/capacity_launch_policy.py:evaluate_phase1_admission` blocks phase-1 without it.

## Notification delivery check

Before phase-1 (J6-9 v1.2): send one CRITICAL test incident through the approvals bot (`INDODAX_APPROVAL_BOT_TOKEN`, never the legacy `TELEGRAM_*` token) to an allow-listed chat, ack it via the `inc:<id>:ack` callback, and record message id, delivery time and ack time as evidence. The ack silences the test incident only; it never clears a trading gate.

## Incidents

| Symptom | Immediate containment | Evidence and recovery |
|---|---|---|
| Sequence gap/stale feed | Mark non-reliable and stop affected entries | Keep gap record; recover snapshot, durable flush and revalidate continuity |
| Disk full | Stop admissions and incomplete publisher | Preserve partial failure; free only confirmed unreferenced artifacts; retry same identity |
| Ledger imbalance | Halt paper and invalidate affected run | Preserve journal; replay from verified checkpoint; no manual PnL patch |
| Unknown fee/source license | Block promoted runs/acquisition | Gather official evidence and version schedule/source policy |
| Worker lost heartbeat | Fence old claim before requeue | Verify committed outputs, cap retry and avoid duplicate metrics |
| Model mismatch/corrupt bytes | Reject load; preserve current champion/cash | Restore verified compatible bundle and check sample schema |
| Secret exposure suspected | Stop affected transport and notify owner through authorized workflow | Redact evidence; owner-led rotation; audit access before resume |

Use incident template. Cleanup never deletes artifacts referenced by champion, frozen/sealed run or retained audit until reviewed retention policy explicitly permits it. This document schedules no backups by itself.
