# Isolated local application preview

This checkpoint connects Production read-only preview, durable Research catalogs/drafts and local System diagnostics. It is **not the complete application or a deployment qualification**. Workbench editing, experiment execution, candidate/paper flows and guarded controls remain separate unfinished work.

## Prerequisites

Use the project's installed Python dependencies and frontend dependencies. The verified Windows interpreter is `C:/Users/User/miniconda3/envs/ML/python.exe` (Python 3.12.13). Plain `python` on this machine points to a different environment missing PyYAML/pyarrow; do not use that interpreter for these commands. No credentials or `.env` file are needed.

Run from the checkout containing APP-04. During review that checkout is `D:/bot-trading/.worktrees/local-app-integration`; root is not equivalent until the reviewed integration delta is copied there. Open four PowerShell terminals in that checkout. These tested ports must be free; do not stop unrelated processes to free them.

## Start

Terminal 1 — Production **preview**, no real account or controls:

```powershell
$env:PORT='8120'
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_server.py
```

Terminal 2 — Research, its own new local state directory:

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_research_server.py --port 8121 --state-root D:/bot-trading/.local-app/research
```

Keep this directory separate from every Production/runtime database. Registries start genuinely empty; no sample accounts, strategies, models or datasets are silently seeded. Existing durable pipeline drafts reopen from the same Research root. Unsupported mutable collection endpoints return `503 RESEARCH_SOURCE_UNAVAILABLE`, not fabricated execution.

Terminal 3 — System, GET-only local process evidence:

```powershell
& C:/Users/User/miniconda3/envs/ML/python.exe scripts/dev_system_server.py --port 8122
```

Terminal 4 — frontend:

```powershell
Set-Location frontend
$env:BACKEND_PORT='8120'
$env:RESEARCH_API_PORT='8121'
$env:SYSTEM_API_PORT='8122'
npm run dev -- --host 127.0.0.1 --port 5177 --strictPort
```

Open `http://127.0.0.1:5177/research/datasets`. Defaults without overrides are Production 8001, Research 8101 and System 8102. The three backend ports must differ. Proxies apply only to API prefixes; browser `/research/...` deep links serve the app, not API JSON. Stop only these terminals with Ctrl+C.

## User test checklist

- [ ] Open/reload `/research/datasets`, `/research/pipelines` and `/system/infrastructure` directly.
- [ ] Use Research navigation, browser Back/Forward and System navigation. No Production account values appear in Research/System.
- [ ] Empty catalogs show no records. Unconfigured experiment/paper sources show an error/unavailable state, never successful execution.
- [ ] System infrastructure reports its actual API process; feed/host/backup readiness stays unavailable without an authoritative source.
- [ ] Stop only the Research terminal. Click Refresh on datasets: error and explicitly STALE last-known results remain. Restart with the same root, then Retry: error/STALE clear.
- [ ] Switch light/dark, reload, inspect at browser zoom 100%; body type is 16px. Narrow-window navigation remains usable.
- [ ] Production preview shows account data unavailable and offers no live mutation authority.

## Verification commands

```powershell
Set-Location frontend
npm test -- --maxWorkers=1
npm run typecheck
npm run build
```

Backend checks use the existing offline test environment and temporary databases, never this running Research root or live databases. APP-04 handoff records the exact commands, source revisions, skips and limitations. Do not infer Production readiness from this preview, test data, rank or a healthy local process.
