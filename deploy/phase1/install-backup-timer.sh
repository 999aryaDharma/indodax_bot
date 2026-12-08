#!/bin/sh
# Install the daily Production and weekly L2 research backup timers and take the first bundles
# now. Run with sudo:
#   sudo sh /srv/storage/trading-bot/repo/deploy/phase1/install-backup-timer.sh
# The jobs read with read-only SQLite handles and write verified bundles; they never delete old ones.
set -eu
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
cd "$(dirname "$0")"
install -d -o 10001 -g 10001 -m 0750 /var/backups/indodax/production
install -d -o 10001 -g 10001 -m 0750 /srv/storage/trading-bot/backups/research
install -m 0644 indodax-production-backup.service indodax-production-backup.timer   indodax-research-backup.service indodax-research-backup.timer /etc/systemd/system/
systemctl daemon-reload
for job in production research; do
  systemctl enable --now "indodax-$job-backup.timer"
  systemctl start "indodax-$job-backup.service" || { journalctl -u "indodax-$job-backup" -n 30 --no-pager; exit 1; }
done
ls -l /var/backups/indodax/production /srv/storage/trading-bot/backups/research
systemctl list-timers 'indodax-*-backup.timer' --no-pager
