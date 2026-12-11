# Homelab deployment plan — asus-server (planning only, nothing deployed)

Status: **PLAN.** Based on a read-only SSH inspection on 2026-10-01 (hostname, OS, resources, running units/containers, listening ports, directory *names*). No file contents, `.env`, keys, process arguments or running services were read or changed, and nothing was installed or deployed. Re-inspect before acting; hosts drift.

## What the host actually is

| Item | Observed |
|---|---|
| OS / kernel | Ubuntu 22.04.5 LTS, Linux 5.15.0-187 (old laptop, on AC, battery 98% "not charging") |
| CPU / RAM | 4 cores, **3.8 GB RAM, ~1.9 GB available, swap 3.7 GB with 1.9 GB used** (already swapping) |
| Disk | `/` 98 GB, 70 GB used, **24 GB free (75%)** |
| Uptime / load | 53 days, load ≈ 1.4 on 4 cores, 8 login sessions |
| Python | **3.10.12 only** (no 3.11/3.12, no `uv`); the project targets 3.11 (`datetime.UTC`, `StrEnum`) |
| Node | **v12.22.9** (Vite 7 / React 19 need ≥ 20); not usable for building the UI here |
| Docker | 29.7.2 with ~30 containers (bimbel staging, rbta, nextcloud, portainer, homepage, beszel …) |
| Tailscale / Cloudflared | both running; Tailscale Serve already uses 443 and 8443–8448 |
| Users | `arya`, `kesawa` (SSH user `kesawa`, key auth works) |
| **Trading system** | **No Indodax/trading unit file, container or Python process was found.** The only Python processes belong to unrelated containers |

Consequences:

1. `docs/production/FROZEN-SYSTEMS.md` and `AGENTS.md` describe Production Main as live on ASUS. That is **not observable on this host**. Treat the first deployment as a first deployment, and have the owner confirm where the live system really runs before anything here is described as "Production".
2. This is a shared homelab with other people's workloads. A crash-looping container (`bimbel_queue`, "Restarting") already competes for CPU.
3. With ~1.9 GB free and swap in use, Production API + Research + System **plus** research experiments will not fit as separate heavyweight processes. AGENTS.md already requires qualifying realistic mixed load before deployment changes; here that is a hard gate, not a formality.

## Ports (already taken: do not reuse)

22, 53, 443, 1025, 3000, 5050, 5173, 5432, 6379, 8000, 8010, 8011, 8025, 8081, 8086, 8090, 8443–8448, 9000, 9001, 9090, 9443, 20241. Candidate free loopback ports: **8120 (Production API), 8121 (Research), 8122 (System)**; expose only through Tailscale Serve on an unused HTTPS port (for example 8449) after checking `tailscale serve status`.

## Measured locally (Windows, Python 3.12, `--production live`)

Working set per backend process after serving all routes: two backends at about **216 MB** each (Production API and Research) and System at about **56 MB**. The Production API alone is therefore close to the 384 MB limit proposed below once real sources are wired; start Phase 1 with 512 MB and measure on the host (`docker stats`) before tightening. Research (≈217 MB plus experiment runs) does not belong on a host with ~1.9 GB free and swap already in use.

## Blocking gaps before any deploy

> **Correction (2026-10-02):** a reviewed composition root already exists (`src/indodax_lab/runtimes/production/control_plane.py`, API-07/08). The statements below that no composition root exists are wrong; see `docs/implementation/FEATURE-AUDIT.md`.

| # | Gap | Evidence | Needed |
|---|---|---|---|
| B1 | Production read composition: **exists and is reviewed** (`src/indodax_lab/runtimes/production/control_plane.py`, API-07/08). It now also observes the execution store, mode journal and kill-switch sentinel read-only when present, instruments the venue client for the Indodax health page, and refuses trading keys. Reconciliation, release and audit readers still have no read model (UNAVAILABLE); commands, approvals and Telegram are not composed | code + tests | independent review of the consolidation; reconciliation/release/audit read models |
| B2 | Command store is in-memory, audit is a log line | `production_commands.py` | durable revision/idempotency/audit before enabling any command on a real host; until then commands stay **disabled** |
| B3 | Python 3.10 on host | `python3 --version` | run in a container (`python:3.11-slim`) rather than altering the host interpreter |
| B4 | Node 12 on host | `node --version` | build the UI on the dev machine (`npm run build`) and ship `frontend/dist`; no Node needed on the host |
| B5 | Resource headroom | `free -m`, swap in use | per-container memory limits and a measured mixed-load run |
| B6 | Legacy `deploy/` assets assume other layouts | `ibs.service` (legacy bot, `/home/ibs`), `lab-*.service` (`/opt/conda`), `setup.sh` (apt Python) | resolved: all three deleted (`lab-*` 2026-12-10, `ibs.service`/`setup.sh` 2026-12-11); deploy is the container stacks in `deploy/phase1` |
| B7 | Full-suite evidence is Python 3.12 on Windows, with 6 skips | session report | CI on 3.11 Linux incl. the skipped symlink/`/proc` tests |
| B8 | Manifest says APP-12/13 DONE but their code was missing from `dev` | `validate_planning.py` exit 1 | review and commit the restored code, then repair the manifest |

## Phase 0 — build what the deployment needs (no host change)

Nothing in Phase 1 can show real data until these exist. See [DESIGN-COVERAGE](../implementation/DESIGN-COVERAGE.md) for the frame-by-frame status.

1. **Production composition root** (B1, read-only part written, review pending): one reviewed module that builds the API from real, Production-owned read sources: execution store, reconciliation/release/fills/audit readers, mode store, risk engine, adoption store, durable command store + audit, Tailscale identity resolver and a view-only venue client. Test it with temp databases and a recording fake venue exactly like `scripts/local_live_production.py`, then run it locally in `--production live` against your real account before any host work.
2. **Contracts the console already renders as `UNAVAILABLE`**: risk limit snapshot, release lineage and runtime checks, order price/age fields, experiment metrics (see the table in DESIGN-COVERAGE). Each is a CR first.
3. **Capabilities with no backend** (incidents, readiness gates, approvals, kill-switch reset, venue health, factors, notifier, key registry): out of scope for the first deployment; the console states they are unavailable.
4. CI on Python 3.11 Linux, including the 6 tests skipped on Windows.

What Phase 1 will honestly show once step 1 is done: Portfolio (real, read-only), Overview and Operations status, Orders/Positions/Fills/Reconciliation/Release/Audit when their readers are wired, Research off, System GET-only. Everything else stays labelled unavailable.

## Recommended target (smallest thing that is safe)

Phase 1 — **read-only console on the homelab**, no commands:

- One container `indodax-api` (`python:3.11-slim`, non-root, read-only root FS, `mem_limit` 512 MB initially, `restart: unless-stopped`) running the Production API **without** `enable_commands`, bound to `127.0.0.1:8120` inside the stack's own network namespace (no host port: the only entry is nginx's unix socket in a root-only Docker volume, see `PHASE1-HOMELAB-RUNBOOK.md`), with `tailscale_principal_resolver` (read capability only; already implemented in `api/auth.py`).
- Static UI: `frontend/dist` served by the existing nginx or a tiny `nginx:alpine` container (≈ 10 MB), same origin as the API through Tailscale Serve so the browser needs no CORS and no public exposure.
- Entry point: `python -m indodax_lab.runtimes.production.control_plane` with `PRODUCTION_NAMESPACE=production`, `PRODUCTION_STATE_ROOT`, `PRODUCTION_OPERATOR_ALLOWLIST`, `INDODAX_VIEW_API_KEY`, `INDODAX_VIEW_SECRET_KEY`, `PRODUCTION_API_PORT` (loopback only; refuses trading keys in the environment and an empty allow-list).
- Credentials: a **view-only** Indodax key as a Docker secret or a root-owned `chmod 600` env file outside the repo and outside any backup that leaves the host. Never the trading key; never in Git or logs.
- Research and System stay off the homelab at first (System is GET-only and small; Research needs far more memory and belongs to the machine that runs experiments).

Phase 2 — only after Phase 0, B1–B8 and a measured load test: durable command store + audit, then guarded commands behind `production.control` with the independent review AGENTS.md requires.

## Steps (each is a gate; stop on the first failure)

1. Owner confirms where the live trading system runs and that this host is the intended Production target.
2. Land and review the pending working-tree changes (adoption/command routes, restored APP-12/13, local stack, fixtures); CI green on Python 3.11 Linux.
3. Build `frontend/dist` and the API image on the dev machine; record the SHA and image digest.
4. On the host: create the secret (view-only key) and start `deploy/phase1/docker-compose.yml`. **Never publish a host port**, not even on loopback: any process on the host could then forge `Tailscale-User-Login` and read the account.
5. Verify from the host as root through the console socket, then expose it with Tailscale Serve and pass the non-root 403 gate: exact commands in `PHASE1-HOMELAB-RUNBOOK.md` steps 5-6.
6. Verify only allow-listed tailnet logins reach it.
7. Observe 24–48 h: memory (`docker stats`), swap growth, load, and that neighbours (bimbel, nextcloud) are unaffected.
8. Rollback: stop/remove the container and the Serve entry; nothing else on the host was modified.

## Approvals and Telegram on the homelab

Not part of Phase 1. They need the approval store and the agent runtime that produces proposals, durable command state, and a dedicated Telegram bot (`INDODAX_APPROVAL_BOT_TOKEN`, `INDODAX_APPROVAL_CHAT_IDS`, never the legacy bot's token). Long polling from the host works without any inbound port; decisions still go through the same store as the dashboard.

## Not done / needs your decision

- No SSH change, no install, no container started, no Serve entry, no secret placed.
- Confirm the target (this host vs. another), whether the trading key may ever live on a shared box, and whether Research should run here at all.
