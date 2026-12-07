# Phase 1 runbook: read-only console on the homelab

Status: **UNVERIFIED.** The files in `deploy/phase1/` were written and statically checked
(`tests/architecture/test_phase1_deploy_artifacts.py`, `test_production_api_requirements.py`) but never
built or run, because the author's machine has no Docker engine. Treat the first run as a test, on the
host, with the rollback below at hand. Nothing here places an order; the API has no command routes,
nginx forwards GET/HEAD only, and the state mount is read-only.

## What Phase 1 shows

Portfolio (real balances through a **view-only** key), Overview, Fills, Indodax request health, and
every other page as `UNAVAILABLE` until its source exists. Orders/Positions/Risk appear only if an
execution store, mode journal or kill-switch sentinel already exists in the state directory. Research,
System, Approvals and Telegram are not deployed (the Research toggle will show errors by design).

## Decisions only the owner can make (blockers)

1. Confirm `asus-server` is the intended target and that a Production key may live on a shared host
   (other tenants: bimbel, nextcloud, ...). Observed 2026-10-01: ~1.9 GB RAM free, swap in use, Python
   3.10, Node 12, no trading process found.
2. Create an Indodax **view-only** key for this API. Never the trading key.
3. Name the allowed Tailscale logins.
4. Understand that on `dev`, `.github/workflows/deploy.yml` deploys this Phase-1 stack to ASUS on every push
   to `main`, refused unless the repo variable `ASUS_DEPLOY_ARMED=true` (the copy still on `main` is the old
   legacy-bot workflow). This runbook never pushes; merging `dev` to `main` is the owner's decision.

## Steps (each is a gate; stop at the first failure)

1. **Build the UI on the dev machine** (the host's Node is too old): `cd frontend && npm ci && npm run build`.
   Record `git rev-parse HEAD`. Copy `frontend/dist/` to `<repo>/frontend/dist` on the host.
2. **Secret file and state directories**: the owner runs `sudo sh deploy/phase1/host-setup.sh <login>` once.
   It asks for the view-only key without echo and writes `/etc/indodax/production-api.env` as `root:docker 0640`
   (`docker compose` reads `env_file` as the calling user; the docker group is root-equivalent anyway), outside
   the repo and any backup that leaves the host. Never a trading key: the process refuses to start if
   `INDODAX_API_KEY` / `INDODAX_SECRET_KEY` are set, and renaming a trading key to the VIEW names defeats that.
3. **State directories**: created by the same script (`/var/lib/indodax/production` read-only for the API,
   `/var/lib/indodax/observation` writable by uid 10001).
4. **Start**: `cd deploy/phase1 && docker compose build && docker compose up -d`.
5. **Verify on the host** (before any network exposure). The console has **no TCP port**: nginx listens on a
   unix socket in the named volume `indodax-readonly-console`, under the Docker data root (`0710 root`), so
   only root can reach it (a loopback port would let any host process forge `Tailscale-User-Login` and read
   the account; nginx always makes the socket 0666, so never replace the volume with a host bind).
   `S=$(sudo docker volume inspect -f '{{.Mountpoint}}' indodax-readonly-console)/console.sock`, then:
   - `sudo curl -s --unix-socket "$S" -H 'Tailscale-User-Login: you@example.com' http://x/api/v1/production/portfolio` returns real balances.
   - the same without the header returns 401/403; `sudo curl -s --unix-socket "$S" -X POST http://x/api/v1/production/...` returns 405/403.
   - `curl --unix-socket "$S" http://x/` **as a non-root user** fails (permission denied).
   - `docker stats --no-stream` stays under the limits (api 512 MB, web 64 MB). Measured locally: ~216 MB RSS.
6. **Expose through Tailscale Serve** on a free HTTPS port (check `tailscale serve status` first; 443 and
   8443-8448 are taken): `sudo tailscale serve --bg --https=8449 "unix:$S"` (Tailscale 1.104.6 on ASUS
   documents `unix:` targets). Confirm only allow-listed logins get through.
   **Gate:** the ASUS node is user-owned, not tagged (checked 2026-12-07), so a process on ASUS calling its
   own Serve URL may be given the node owner's real `Tailscale-User-Login`. As a **non-root** user on ASUS,
   `curl -s -o /dev/null -w '%{http_code}' https://<asus>.<tailnet>.ts.net:8449/api/v1/production/portfolio`
   must print `403` (or fail to connect). If it prints `200`, stop: tag the node (e.g. `tag:server`) in the
   Tailscale admin console, or keep the node owner's login off `PRODUCTION_OPERATOR_ALLOWLIST`.
7. **Observe 24-48 h**: memory, swap growth, load, and that neighbouring services are unaffected.

## Rollback

`docker compose down` in `deploy/phase1`, `sudo docker volume rm indodax-readonly-console` (it holds only the
socket), remove the Tailscale Serve entry, delete `/etc/indodax/production-api.env`. Nothing else on the host was
modified, and no Production state was written.

## Not in Phase 1

Shadow feed (`deploy/lab-shadow.service`) needs a research root and a behavior-composed agent set;
guarded commands need a durable command store and audit; approvals/Telegram need an agent runtime
producing proposals. See `docs/implementation/PRODUCTION-READINESS.md`.
