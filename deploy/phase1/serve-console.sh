#!/bin/sh
# Expose one console socket on https://<node>:8449 (tailnet only) and run the self-identity gate.
#   sudo sh deploy/phase1/serve-console.sh readonly|trading
# Serving a unix socket needs root. The gate calls the URL as the non-root sudo user: anything but
# 403 means a host process gets the operator's identity, so Serve is switched off again at once.
set -eu
[ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ] || { echo "run with sudo from your normal user"; exit 1; }
case "${1:-}" in
  readonly) VOL=indodax-readonly-console;; trading) VOL=indodax-trading-console;;
  *) echo "usage: sudo sh serve-console.sh readonly|trading"; exit 1;;
esac
SOCK="$(docker volume inspect -f '{{.Mountpoint}}' "$VOL")/console.sock"
[ -S "$SOCK" ] || { echo "no socket at $SOCK: start the stack first"; exit 1; }
HOST="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
tailscale serve --bg --https=8449 "unix:$SOCK"
sleep 3
CODE="$(sudo -u "$SUDO_USER" curl -s -o /dev/null -w '%{http_code}' --max-time 20 \
  "https://$HOST:8449/api/v1/production/portfolio" || true)"
if [ "$CODE" = 403 ]; then
  echo "GATE PASSED (self-call as $SUDO_USER = 403). Console: https://$HOST:8449"
else
  tailscale serve --https=8449 off
  echo "GATE FAILED (self-call as $SUDO_USER = $CODE): Serve 8449 is OFF again."
  echo "Tag this node (e.g. tag:server) in the Tailscale admin console, then rerun."
  exit 2
fi
