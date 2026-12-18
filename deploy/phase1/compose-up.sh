#!/bin/sh
# Build and start a Phase 1 stack with the deployed commit baked into the image (GIT_SHA build arg,
# OCI label org.opencontainers.image.revision, env GIT_SHA at runtime). Shadow agents record it with
# their evidence, so forward evidence splits into segments by code version. Usage, on the host:
#   sh compose-up.sh docker-compose.shadow.yml [service ...]
#   sh compose-up.sh docker-compose.trading.yml trader
# The commit comes from REVISION, which `git archive` fills in (.gitattributes export-subst; the
# homelab deploy is `git archive HEAD | ssh ... tar -x`). In a checkout of this repo it is HEAD,
# with -dirty when tracked files differ. Anything that is not a full sha is refused.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
[ $# -ge 1 ] || { echo "usage: sh compose-up.sh <compose-file> [service ...]"; exit 2; }
file=$1
shift
sha=$(tr -d ' \r\n' < REVISION 2>/dev/null || true)
case "$sha" in
  *Format*) sha="" ;;  # not an archive: the placeholder was never filled
esac
if [ -z "$sha" ]; then
  top=$(git -C "$here" rev-parse --show-toplevel 2>/dev/null || true)
  if [ "$top" != "$(cd "$here/../.." && pwd)" ]; then
    echo "no commit: REVISION is not filled and this directory is not its own git checkout"
    exit 1
  fi
  sha=$(git -C "$here" rev-parse HEAD)
  if [ -n "$(git -C "$here" status --porcelain --untracked-files=no)" ]; then
    sha="$sha-dirty"
  fi
fi
if ! printf '%s\n' "$sha" | grep -Eq '^[0-9a-f]{40}(-dirty)?$'; then
  echo "refusing to build: '$sha' is not a 40-hex commit"
  exit 1
fi
GIT_SHA=$sha
export GIT_SHA
echo "building $file at $GIT_SHA"
docker compose -f "$file" up -d --build "$@"
# web joins the trader's network namespace (network_mode: service:trader): after the trader is
# recreated it is left on the old one and nginx answers 502 until web is recreated too (2026-12-17).
if grep -q 'network_mode: "service:trader"' "$file" 2>/dev/null; then
  docker compose -f "$file" up -d --no-deps --force-recreate web
fi
# The backup timers only `run --rm` these: unbuilt here, they ran week-old code (2026-12-15).
docker compose -f docker-compose.yml --profile jobs build backup research-backup
