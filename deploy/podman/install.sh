#!/usr/bin/env bash
# On the server, with sudo: the hub runs beside n8n, whose Postgres it uses. ship.sh puts this file in ~/donor-hub.
#
#   sudo bash ~/donor-hub/install.sh memory                   start the memory log. Do this first, a day before the rest if possible
#   sudo bash ~/donor-hub/install.sh                          load the images, put the service files and settings in place
#   sudo bash ~/donor-hub/install.sh postgres-network <name>  let the hub join the network Postgres is on
#   sudo bash ~/donor-hub/install.sh start                    check the settings and the database, then start (or restart) the hub
#   sudo bash ~/donor-hub/install.sh rollback <commit>        go back to an earlier version
#
# Settings that exist are never overwritten.
set -euo pipefail
cd "$(dirname "$0")"
AT="${DONOR_HUB_ROOT:-}"          # only for trying this script out in a scratch folder
UNITS="$AT/etc/containers/systemd"; TIMERS="$AT/etc/systemd/system"; CONF="$AT/etc/donor-hub"; LIB="$AT/usr/local/lib/donor-hub"
IMAGES="donor-hub donor-hub-collector-web donor-hub-agent"
SERVICES="donor-hub-app donor-hub-lookups donor-hub-agent"
stop() { echo "Stopped: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || stop "run this with sudo."

put_units() {
  mkdir -p "$UNITS" "$LIB"; cp memory_log.py "$LIB/"
  cp units/*.container units/*.network units/*.volume "$UNITS/"
  systemctl daemon-reload
  for s in $SERVICES; do
    systemctl cat "$s.service" >/dev/null 2>&1 || stop "Podman did not accept $s.container. See why:  /usr/libexec/podman/quadlet -dryrun"
  done
}

put_settings() {
  mkdir -p "$CONF"; chmod 700 "$CONF"; cp chrome-seccomp.json "$CONF/"
  local have=0 f
  for f in hub agent lookups; do [ -f "$CONF/$f.env" ] && have=$((have + 1)); done
  [ "$have" = 3 ] && { echo "Settings are already there; left as they are."; return; }
  # the three files share two keys, so they are made together or not at all
  [ "$have" = 0 ] || stop "only $have of the 3 settings files are in $CONF. Put the missing one back; it must hold the same keys as the others."
  local a b c; a="$(openssl rand -hex 32)"; b="$(openssl rand -hex 32)"; c="$(openssl rand -hex 32)"
  for f in hub agent lookups; do
    (umask 077; while IFS= read -r line || [ -n "$line" ]; do
      line="${line//@COLLECTOR_TOKEN@/$a}"; line="${line//@SHARED_SECRET@/$b}"; printf '%s\n' "${line//@FEED_TOKEN@/$c}"
    done < "settings/$f.env" > "$CONF/$f.env")
  done
  echo "Settings made in $CONF, with new random keys."
}

use_version() {   # point :current at one commit's images
  local i
  for i in $IMAGES; do podman image exists "localhost/$i:$1" || stop "there is no localhost/$i:$1 here. Versions: $(podman images --format '{{.Tag}}' localhost/donor-hub | grep -v current | tr '\n' ' ')"; done
  for i in $IMAGES; do podman tag "localhost/$i:$1" "localhost/$i:current"; done
}

load_images() {
  [ -f images/COMMIT ] || { podman image exists localhost/donor-hub:current && { echo "No new images; keeping the ones here."; return; }
                            stop "no images in ~/donor-hub/images. On the laptop: bash deploy/podman/ship.sh <ssh host>"; }
  local commit i ref; commit="$(cat images/COMMIT)"
  for i in $IMAGES; do
    if [ -f "images/$i.tar" ]; then
      # the name inside the file depends on the Docker version that wrote it, so name it here
      ref="$(podman load -q -i "images/$i.tar" | tail -1)"; ref="${ref##*: }"; ref="${ref##* }"
      [ -n "$ref" ] || stop "could not load images/$i.tar"
      podman tag "$ref" "localhost/$i:$commit"
      rm "images/$i.tar"; echo "Loaded $i"
    fi
  done
  use_version "$commit"; rm images/COMMIT
  echo "Version $commit is ready."
}

check_database() {
  local nets=(--network donor-hub) n
  systemctl start donor-hub-network.service
  n="$(sed -n 's/^Network=//p' "$UNITS/donor-hub-app.container.d/postgres.conf" 2>/dev/null || true)"
  [ -z "$n" ] || nets+=(--network "$n")
  podman run --rm --pull=never "${nets[@]}" --env-file "$CONF/hub.env" localhost/donor-hub:current python -c '
import os, sys, psycopg
try:
    with psycopg.connect(os.environ["HUB_DATABASE_URL"], connect_timeout=8) as c:
        v = c.info.server_version // 10000
        may = c.execute("select has_database_privilege(current_database(), $$CREATE$$)").fetchone()[0]
except Exception as e:
    sys.exit("The hub cannot open its database: " + str(e).strip().splitlines()[0])
if v < 14: sys.exit(f"Postgres is version {v}; the hub needs 14 or newer")
if not may: sys.exit("hub_app may not create tables in this database: is it the owner? (init.sql)")
print(f"Database reached (Postgres {v}).")' || stop "fix the database first (docs/server-podman.md, step 2). Nothing was started."
}

case "${1:-install}" in
  memory)
    command -v python3 >/dev/null || stop "python3 is missing: sudo dnf install -y python3"
    mkdir -p "$TIMERS" "$LIB"; cp units/donor-hub-memory.* "$TIMERS/"; cp memory_log.py "$LIB/"
    systemctl daemon-reload; systemctl enable --now donor-hub-memory.timer
    systemctl start donor-hub-memory.service || stop "the memory log did not run: journalctl -u donor-hub-memory -n 20"
    echo "The memory log is running, one line a minute, in /var/lib/donor-hub/memory" ;;
  install)
    load_images; put_settings; put_units
    echo "Installed, not started. Next: fill in $CONF/hub.env and lookups.env, then  sudo bash ~/donor-hub/install.sh start" ;;
  postgres-network)
    [ -n "${2:-}" ] || stop "which network? See:  sudo podman network ls"
    podman network exists "$2" || stop "there is no network called $2. See:  sudo podman network ls"
    mkdir -p "$UNITS/donor-hub-app.container.d"
    printf '# Lets the hub, and only the hub, reach Postgres on the network it is already on.\n[Container]\nNetwork=%s\n' "$2" > "$UNITS/donor-hub-app.container.d/postgres.conf"
    systemctl daemon-reload
    echo "The hub will join $2 when it next starts. In hub.env, the database host is the Postgres container's name." ;;
  start)
    left="$(grep -l '^[^#]*CHANGE_ME' "$CONF"/{hub,agent,lookups}.env || true)"
    [ -z "$left" ] || stop "still to fill in: $(grep -h '^[^#]*CHANGE_ME' $left | cut -d= -f1 | tr '\n' ' ')"
    check_database
    systemctl restart $SERVICES || stop "a service did not start: journalctl -u 'donor-hub-*' -n 50"
    echo "Started. In about a minute:  sudo bash ~/donor-hub/check.sh" ;;
  rollback)
    [ -n "${2:-}" ] || stop "which version? $(podman images --format '{{.Tag}}  {{.Created}}' localhost/donor-hub)"
    use_version "$2"; systemctl restart $SERVICES
    echo "Back on $2. The database keeps any changes the newer version made to its tables." ;;
  *) sed -n '2,11p' "$0"; exit 2 ;;
esac
