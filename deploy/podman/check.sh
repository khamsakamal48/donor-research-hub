#!/usr/bin/env bash
# On the server: is the hub running safely? Changes nothing. Run it after every start, update and reboot.
#   bash ~/donor-hub/check.sh
set -uo pipefail
bad=0
ok()   { echo "  ok    $1"; }
fail() { echo "  FAIL  $1"; [ -z "${2:-}" ] || echo "        $2"; bad=$((bad + 1)); }
skip() { echo "  -     $1"; }
code() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$@"; }
in_()  { timeout 60 podman exec "$@" 2>/dev/null; }

echo "Services"
for s in app lookups agent; do
  if [ "$(systemctl --user is-active donor-hub-$s)" != active ]; then fail "donor-hub-$s is running" "journalctl --user -u donor-hub-$s -n 50"
  elif timeout 30 podman healthcheck run donor-hub-$s >/dev/null 2>&1; then ok "donor-hub-$s is running and healthy"
  else fail "donor-hub-$s is healthy" "it needs up to a minute after starting; then: podman logs --tail 50 donor-hub-$s"; fi
done
[ "$(code http://127.0.0.1:8090/api/health)" = 200 ] && ok "the dashboard reaches its database" || fail "the dashboard reaches its database" "podman logs --tail 50 donor-hub-app"

echo "Connections"
in_ donor-hub-agent curl -fsS -m 10 http://hub:8000/api/health >/dev/null && ok "the agent reaches the dashboard" || fail "the agent reaches the dashboard" "are both on the donor-hub network?  podman network inspect donor-hub"
py='import sys,urllib.request,urllib.error
try: urllib.request.urlopen(sys.argv[1],timeout=10)
except urllib.error.HTTPError: pass'
in_ donor-hub-app python -c "$py" http://agent:8000/health && ok "the dashboard reaches the agent" || fail "the dashboard reaches the agent"
in_ donor-hub-lookups python -c "$py" https://n8n.iitbacr.space/ && ok "look-ups reach n8n (Salesforce)" || fail "look-ups reach n8n (Salesforce)"
in_ donor-hub-agent curl -sS -m 10 -o /dev/null https://claude.ai/ && ok "the agent reaches the internet" || fail "the agent reaches the internet"

echo "Safety"
[ "$(podman info --format '{{.Host.Security.Rootless}}')" = true ] && ok "containers run without root" || fail "containers run without root"
for want in "1610612736 donor-hub-agent" "536870912 donor-hub-app" "268435456 donor-hub-lookups"; do
  set -- $want; got="$(in_ "$2" cat /sys/fs/cgroup/memory.max)"
  case "$got" in ''|max) fail "$2 has a memory limit" "without one it can take the whole server down: stop it with  systemctl --user stop $2" ;;
    "$1") ok "$2 is limited to $((got / 1048576)) MB" ;; *) ok "$2 is limited to $((got / 1048576)) MB (changed from $(($1 / 1048576)))" ;; esac
done
# Without a working sandbox Chrome gives up at once, so a page that opens is the proof. It uses its own temporary profile.
page="$(in_ --user ws9 donor-hub-agent sh -c 'd=$(mktemp -d); cd "$d"; export HOME="$d"
  google-chrome-stable --headless --remote-debugging-port=9399 --user-data-dir="$d/p" about:blank >/dev/null 2>&1 & b=$!
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do curl -s -m 2 http://127.0.0.1:9399/json | grep -q "about:blank" && { echo opened; break; }; sleep 1; done
  kill $b 2>/dev/null; wait $b 2>/dev/null; rm -rf "$d"')"
[ "$page" = opened ] && ok "the research browser starts with its sandbox on" || fail "the research browser starts with its sandbox on" "sudo ausearch -m avc -ts recent   (blocked by SELinux?)"
[ "$(in_ donor-hub-agent sh -c 'ps -eo args | grep -c "[n]o-sandbox"')" = 0 ] && ok "no browser runs without a sandbox" || fail "no browser runs without a sandbox"
in_ donor-hub-agent sh -c 'env | grep -qE "HUB_DATABASE_URL|HUB_FEED_TOKENS"' && fail "the agent has no database password" "agent.env must not hold it" || ok "the agent has no database password"
first="$(in_ donor-hub-agent sh -c 'ls /profiles | head -1')"
if [ -z "$first" ]; then skip "one researcher's files are closed to another: nobody has signed in yet, run this again after they do"
else in_ --user ws9 donor-hub-agent ls "/profiles/$first" >/dev/null && [ "$first" != ws9 ] && fail "one researcher's files are closed to another" || ok "one researcher's files are closed to another"; fi
c="$(code http://127.0.0.1:8090/api/workspace)"; [ "$c" = 401 ] && ok "the dashboard refuses data without sign-in" || fail "the dashboard refuses data without sign-in" "it answered $c. Stop it now: systemctl --user stop donor-hub-app"
c="$(code -H 'X-Dev-User: a@example.org|A|admin' http://127.0.0.1:8090/api/workspace)"; [ "$c" = 401 ] && ok "the laptop's user switcher is off" || fail "the laptop's user switcher is off" "it answered $c. HUB_AUTH_MODE must be entra. Stop it now: systemctl --user stop donor-hub-app"
c="$(code http://127.0.0.1:8091/relogin/1/vnc.html)"; [ "$c" = 403 ] && ok "sign-in windows are closed to strangers" || fail "sign-in windows are closed to strangers" "it answered $c"
for p in 8090 8091; do
  at="$(ss -ltnH "sport = :$p" | awk '{print $4}' | sort -u | tr '\n' ' ')"
  [ "$at" = "127.0.0.1:$p " ] && ok "port $p is open to this server only" || fail "port $p is open to this server only" "listening at: ${at:-nothing}"
done

echo "Staying up"
[ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" = yes ] && ok "starts by itself after a reboot" || fail "starts by itself after a reboot" "sudo loginctl enable-linger $(id -un)"
[ "$(systemctl --user is-active donor-hub-memory.timer)" = active ] && ok "the memory log is running" || fail "the memory log is running" "bash ~/donor-hub/install.sh memory"
[ -r /proc/pressure/memory ] && ok "Linux reports memory pressure" || fail "Linux reports memory pressure" "the log still works, without the waiting times"
free="$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)"
[ "$free" -ge 200 ] && ok "$free MB of memory available" || fail "at least 200 MB of memory available" "$free MB now. If other services are slow: systemctl --user stop donor-hub-agent"

echo; [ "$bad" = 0 ] && echo "All good." || { echo "$bad to fix. No real alumni data until this list is clean."; exit 1; }
