#!/bin/sh
# One-time root setup on ASUS for L1 (read-only console) and L2 (shadow). Run by the owner, once:
#   sudo sh deploy/phase1/host-setup.sh you@example.com
# Asks for the Indodax VIEW-ONLY key without echo; it is written only to the env file below.
set -eu
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
ALLOW="${1:?usage: sudo sh host-setup.sh <allowed tailscale login>}"
ENV=/etc/indodax/production-api.env

# root:docker 0640: `docker compose` reads env_file as the calling user, and the docker group is
# root-equivalent already (it can `docker exec` into the API), so this widens nothing.
install -d -m 750 -o root -g docker /etc/indodax
printf 'Indodax VIEW-ONLY API key: '; stty -echo; read -r K; stty echo; echo
printf 'Indodax VIEW-ONLY secret key: '; stty -echo; read -r S; stty echo; echo
[ -n "$K" ] && [ -n "$S" ] || { echo "empty key, nothing written"; exit 1; }
umask 137
printf 'PRODUCTION_OPERATOR_ALLOWLIST=%s\nINDODAX_VIEW_API_KEY=%s\nINDODAX_VIEW_SECRET_KEY=%s\n' \
  "$ALLOW" "$K" "$S" > "$ENV.tmp"
chown root:docker "$ENV.tmp" && mv "$ENV.tmp" "$ENV"

printf 'Also set up the MANUAL_APPROVAL trading stack (real money)? [y/N] '; read -r T
if [ "$T" = y ]; then
  printf 'Indodax TRADE key (trade permission only, NEVER withdraw): '; stty -echo; read -r TK; stty echo; echo
  printf 'Indodax TRADE secret key: '; stty -echo; read -r TS; stty echo; echo
  printf 'NEW approval Telegram bot token (not the legacy bot): '; stty -echo; read -r BT; stty echo; echo
  printf 'Your Telegram chat id(s), comma-separated: '; read -r CH
  [ -n "$TK" ] && [ -n "$TS" ] && [ -n "$BT" ] && [ -n "$CH" ] || { echo "empty value, trader env not written"; exit 1; }
  printf 'INDODAX_TRADE_API_KEY=%s\nINDODAX_TRADE_SECRET_KEY=%s\nINDODAX_VIEW_API_KEY=%s\nINDODAX_VIEW_SECRET_KEY=%s\nPRODUCTION_OPERATOR_ALLOWLIST=%s\nINDODAX_APPROVAL_BOT_TOKEN=%s\nINDODAX_APPROVAL_CHAT_IDS=%s\n' \
    "$TK" "$TS" "$K" "$S" "$ALLOW" "$BT" "$CH" > /etc/indodax/production-trader.env.tmp
  chown root:docker /etc/indodax/production-trader.env.tmp
  mv /etc/indodax/production-trader.env.tmp /etc/indodax/production-trader.env
fi
umask 022

# uid 10001 owns Production state: the read-only console mounts it :ro, the trader writes it.
install -d -o 10001 -g 10001 /var/lib/indodax/production
install -d -o 10001 -g 10001 /var/lib/indodax/observation           # API writes observations
install -d -o 10001 -g 10001 /srv/storage/trading-bot/research-versions   # L2 research root
install -d -o 10001 -g 10001 -m 0750 /var/backups/indodax/production       # verified bundles
echo "OK: $ENV ($(stat -c '%U:%G %a' "$ENV")), state dirs ready"
