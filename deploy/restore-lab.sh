#!/usr/bin/env bash
# ==============================================================================
# restore-lab.sh — Consistent research lab bundle restoration (OPS-02)
#
# Usage: ./deploy/restore-lab.sh <bundle_dir> <target_root>
# ==============================================================================

set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <bundle_dir> <new_target_root>" >&2
  exit 2
fi

# Verifies every checksum, refuses a target that holds anything but earlier restores (never a live
# state root), and prints the restored version's path as JSON.
exec python -m indodax_lab.cli.restore_state --bundle "$1" --target "$2"
