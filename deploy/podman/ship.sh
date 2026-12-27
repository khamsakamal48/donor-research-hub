#!/usr/bin/env bash
# On the laptop: build the hub from the committed code and copy it to the server. Starts nothing there.
#
#   bash deploy/podman/ship.sh <ssh host> files    only the scripts and settings templates (seconds)
#   bash deploy/podman/ship.sh <ssh host>          those and the three images (about 2.4 GB; run it again if it is cut off)
#
# The images are named after the commit. The ones the laptop itself runs (:latest) are not touched.
set -euo pipefail
cd "$(dirname "$0")/../.."
HOST="${1:?Use: bash deploy/podman/ship.sh <ssh host> [files]}"; WHAT="${2:-all}"
case "$WHAT" in all|files) ;; *) echo "Use: ship.sh <ssh host> [files]"; exit 2 ;; esac
COMMIT="$(git rev-parse --short=10 HEAD)"
git cat-file -e HEAD:deploy/podman/install.sh 2>/dev/null || { echo "deploy/podman is not committed yet. Commit it first: only committed code is sent."; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || echo "Note: there are uncommitted changes. They are NOT included; sending $COMMIT."
ssh "$HOST" 'command -v rsync >/dev/null' || { echo "The server has no rsync. On the server: sudo dnf install -y rsync"; exit 1; }

WORK="${XDG_CACHE_HOME:-$HOME/.cache}/donor-hub/ship"; SRC="$WORK/src"; OUT="$WORK/$COMMIT"
rm -rf "$SRC"; mkdir -p "$SRC" "$OUT"
git archive HEAD | tar -x -C "$SRC"

ssh "$HOST" 'mkdir -p donor-hub/images'
rsync -a --exclude tests "$SRC/deploy/podman/" "$HOST:donor-hub/"
rsync -a "$SRC/deploy/chrome-seccomp.json" "$SRC/deploy/db/init.sql" "$SRC/deploy/nginx/donor-hub.conf" "$HOST:donor-hub/"
echo "Scripts and templates are in ~/donor-hub on the server."
[ "$WHAT" = all ] || exit 0

build() {   # name, Dockerfile, folder
  [ -s "$OUT/$1.tar" ] && return
  docker build -q -t "localhost/$1:$COMMIT" -f "$SRC/$2" "$SRC/$3" >/dev/null
  docker save "localhost/$1:$COMMIT" -o "$OUT/$1.tar.part" && mv "$OUT/$1.tar.part" "$OUT/$1.tar"
  echo "Built $1 ($(du -h "$OUT/$1.tar" | cut -f1))"
}
build donor-hub deploy/hub.Dockerfile .
build donor-hub-collector-web collectors/web/Dockerfile collectors
build donor-hub-agent collectors/agent/Dockerfile collectors
rsync --partial --info=progress2 "$OUT"/*.tar "$HOST:donor-hub/images/"
echo "$COMMIT" | ssh "$HOST" 'cat > donor-hub/images/COMMIT'
rm -rf "$OUT" "$SRC"
echo "Sent $COMMIT. Next, on the server:  sudo bash ~/donor-hub/install.sh"
