#!/bin/sh
# Install the daily Production backup timer and take the first bundle now. Run with sudo:
#   sudo sh /srv/storage/trading-bot/repo/deploy/phase1/install-backup-timer.sh
# The job reads the state :ro and writes verified bundles; it never deletes old ones.
set -eu
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
cd "$(dirname "$0")"
install -d -o 10001 -g 10001 -m 0750 /var/backups/indodax/production
install -m 0644 indodax-production-backup.service indodax-production-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now indodax-production-backup.timer
systemctl start indodax-production-backup.service || { journalctl -u indodax-production-backup -n 30 --no-pager; exit 1; }
ls -l /var/backups/indodax/production
systemctl list-timers indodax-production-backup.timer --no-pager
