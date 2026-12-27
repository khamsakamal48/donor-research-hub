#!/usr/bin/env python3
"""A memory log for the hub's server, so that a request for more memory can be made with figures.

  memory_log.py sample             add one line to this month's log (a timer does this every minute)
  memory_log.py report --days 7    write and print a one-page summary

It records amounts of memory only: never a name, a web address or anything from the research."""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

FOLDER = Path(os.environ.get("MEMORY_LOG_DIR", Path.home() / ".local/share/donor-hub/memory"))
TOOL = os.environ.get("CONTAINER_TOOL", "podman")
CONTAINERS = {"app": "donor-hub-app", "lookups": "donor-hub-lookups", "agent": "donor-hub-agent"}
if os.environ.get("MEMORY_LOG_CONTAINERS"):                    # for trying it elsewhere: app=name,agent=name
    CONTAINERS = dict(x.split("=", 1) for x in os.environ["MEMORY_LOG_CONTAINERS"].split(","))
PARTS = ("mb", "swap_mb", "peak_mb", "limit_mb", "limit_hits", "kills")
FIELDS = ["time", "total_mb", "available_mb", "swap_total_mb", "swap_used_mb", "waited_us", "stalled_us", "swapped_in_mb",
          "swapped_out_mb", "server_kills", "disk_free_gb", "claude_running",
          *(f"{c}_{p}" for c in ("app", "lookups", "agent") for p in PARTS)]
MB = 1024 * 1024
LOW_MB = 300          # below this, Linux starts pushing programs out to swap in earnest
LONGEST_GAP = 300     # seconds: a longer hole in the log (server off) is not counted as measured time


# ---------------------------------------------------------------- reading the server
def pairs(text: str) -> dict[str, int]:
    """'name 12' or 'Name:  12 kB' lines as numbers."""
    out = {}
    for line in text.splitlines():
        bits = line.replace(":", " ").split()
        if len(bits) >= 2 and bits[1].isdigit():
            out[bits[0]] = int(bits[1])
    return out


def read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def server(proc: Path = Path("/proc")) -> dict:
    mem, vm = pairs(read(proc / "meminfo")), pairs(read(proc / "vmstat"))
    page = os.sysconf("SC_PAGE_SIZE")
    waits = {ln.split()[0]: ln.rsplit("total=", 1)[1] for ln in read(proc / "pressure/memory").splitlines() if "total=" in ln}
    return {"total_mb": mem["MemTotal"] // 1024, "available_mb": mem["MemAvailable"] // 1024,
            "swap_total_mb": mem.get("SwapTotal", 0) // 1024,
            "swap_used_mb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) // 1024,
            "waited_us": waits.get("some", ""), "stalled_us": waits.get("full", ""),
            "swapped_in_mb": vm.get("pswpin", 0) * page // MB, "swapped_out_mb": vm.get("pswpout", 0) * page // MB,
            "server_kills": vm.get("oom_kill", 0)}


def container(name: str, pid: int, proc: Path = Path("/proc"), cgroups: Path = Path("/sys/fs/cgroup")) -> dict:
    """What one running container uses. {} if it is not running."""
    where = next((ln.split("::", 1)[1] for ln in read(proc / str(pid) / "cgroup").splitlines() if ln.startswith("0::")), "")
    group = cgroups / where.lstrip("/")
    if not pid or not where.strip("/") or not (group / "memory.current").exists():
        return {}

    def mb(file: str):
        v = read(group / file)
        return int(v) // MB if v.isdigit() else ""
    events = pairs(read(group / "memory.events"))
    out = {"mb": mb("memory.current"), "swap_mb": mb("memory.swap.current"), "peak_mb": mb("memory.peak"),
           "limit_mb": mb("memory.max"), "limit_hits": events.get("max", 0), "kills": events.get("oom_kill", 0)}
    out = {f"{name}_{k}": v for k, v in out.items()}
    if name == "agent":
        pids = read(group / "cgroup.procs").split()
        out["claude_running"] = sum(read(proc / p / "comm") == "claude" for p in pids)
    return out


def pids() -> dict[str, int]:
    """The main process of each hub container that is running."""
    out = {}
    for key, name in CONTAINERS.items():
        try:
            r = subprocess.run([TOOL, "inspect", "--type", "container", "--format", "{{.State.Pid}}", name], text=True,
                               capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and r.stdout.strip().isdigit():
            out[key] = int(r.stdout)
    return out


def sample() -> None:
    row = {"time": datetime.now().isoformat(timespec="seconds"), **server(),
           "disk_free_gb": shutil.disk_usage(Path.home()).free // (1024 * MB)}
    for key, pid in pids().items():
        row |= container(key, pid)
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"memory-{row['time'][:7]}.csv"
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


# ---------------------------------------------------------------- the report
def load(folder: Path) -> list[dict]:
    rows = []
    for path in sorted(folder.glob("memory-*.csv")):
        with path.open(newline="") as f:
            for r in csv.DictReader(f):
                try:
                    r["at"] = datetime.fromisoformat(r["time"])
                    int(r["available_mb"])
                except (TypeError, ValueError, KeyError):
                    continue                            # a line cut short by a power cut
                rows.append(r)
    return sorted(rows, key=lambda r: r["at"])


def num(r: dict, field: str) -> int:
    v = r.get(field) or ""
    return int(v) if v.isdigit() else 0


def phase(r: dict, started: bool) -> str:
    if not started:
        return "before"
    if not r.get("agent_mb"):
        return "off"
    return "research" if num(r, "claude_running") else "idle"


def grew(a: dict, b: dict, field: str) -> int:
    """How much a running total grew. After a restart it begins again at nothing."""
    was, now = num(a, field), num(b, field)
    return now - was if now >= was else now


def summarise(rows: list[dict]) -> dict[str, dict]:
    """One column of the report for each phase."""
    out: dict[str, dict] = {}
    started, last = False, None
    for r in rows:
        started = started or any(r.get(f"{c}_mb") for c in ("app", "lookups", "agent"))
        p = out.setdefault(phase(r, started), {"free": [], "swap": [], "agent": [], "seconds": 0.0, "waited": 0, "stalled": 0,
                                               "swapped_in": 0, "limit_hits": 0, "kills": 0})
        p["free"].append(num(r, "available_mb"))
        p["swap"].append(num(r, "swap_used_mb"))
        p["agent"].append(num(r, "agent_mb") + num(r, "agent_swap_mb"))
        gap = (r["at"] - last["at"]).total_seconds() if last else 0
        if last and 0 < gap <= LONGEST_GAP:
            p["seconds"] += gap
            for key, field in (("waited", "waited_us"), ("stalled", "stalled_us"), ("swapped_in", "swapped_in_mb"),
                               ("limit_hits", "agent_limit_hits"), ("kills", "server_kills")):
                if field.startswith("agent_") and not r.get(field):
                    continue
                p[key] += grew(last, r, field)
        last = r
    return out


def share(part_us: int, seconds: float) -> str:
    return f"{100 * part_us / 1e6 / seconds:.1f}%" if seconds else "–"


def gb(mb: float) -> str:
    return f"{mb / 1024:.1f} GB"


def report(rows: list[dict], days: int) -> str:
    if not rows:
        return "The memory log is empty. Is the timer running?  systemctl --user list-timers donor-hub-memory.timer\n"
    since = rows[-1]["at"] - timedelta(days=days)
    first_hub = next((i for i, r in enumerate(rows) if any(r.get(f"{c}_mb") for c in ("app", "lookups", "agent"))), len(rows))
    # the days before the hub are always shown: they are what the rest is compared with
    kept = [r for i, r in enumerate(rows) if i < first_hub or r["at"] >= since]
    s = summarise(kept)
    names = [(k, t) for k, t in (("before", "Before the hub"), ("off", "Research service off"), ("idle", "Hub idle"),
                                 ("research", "During research")) if k in s]
    now, cols = rows[-1], [s[k] for k, _ in names]

    def line(label, fn):
        return f"| {label} | " + " | ".join(fn(c) for c in cols) + " |"
    worst = min(kept, key=lambda r: num(r, "available_mb"))
    need = max(kept, key=lambda r: num(r, "total_mb") - num(r, "available_mb") + num(r, "swap_used_mb"))
    needed = num(need, "total_mb") - num(need, "available_mb") + num(need, "swap_used_mb")
    total = num(now, "total_mb")
    after = [c for k, c in s.items() if k != "before"]
    kills, hits = sum(c["kills"] for c in after), sum(c["limit_hits"] for c in after)
    r_ = s.get("research")
    out = [f"# Memory on the donor hub server, {kept[0]['at']:%d %b} to {now['at']:%d %b %Y}", "",
           f"The server has {gb(total)} of memory and {gb(num(now, 'swap_total_mb'))} of swap (disk used when memory runs out, "
           f"many times slower). Measured once a minute.", "",
           "| | " + " | ".join(t for _, t in names) + " |", "|---|" + "---|" * len(names),
           line("Hours measured", lambda c: f"{c['seconds'] / 3600:.1f}"),
           line("Memory available, typical", lambda c: f"{statistics.median(c['free']):.0f} MB"),
           line("Memory available, lowest", lambda c: f"{min(c['free'])} MB"),
           line(f"Time with under {LOW_MB} MB available", lambda c: f"{100 * sum(x < LOW_MB for x in c['free']) / len(c['free']):.0f}%"),
           line("Swap in use, highest", lambda c: f"{max(c['swap'])} MB"),
           line("Read back from swap, per hour", lambda c: f"{c['swapped_in'] / (c['seconds'] / 3600):.0f} MB" if c["seconds"] else "–"),
           line("Time some program waited for memory", lambda c: share(c["waited"], c["seconds"])),
           line("Time every busy program waited for memory", lambda c: share(c["stalled"], c["seconds"])),
           line("Research service, highest (memory and swap)", lambda c: f"{max(c['agent'])} MB" if max(c["agent"]) else "–"),
           line("Times it reached its memory limit", lambda c: str(c["limit_hits"])),
           line("Programs stopped for lack of memory", lambda c: str(c["kills"])), "",
           "## What this shows", ""]
    found = []
    if kills:
        found.append(f"Linux stopped {kills} program{'s' if kills > 1 else ''} for lack of memory after the hub was installed.")
    if hits:
        found.append(f"The research service reached its {num(now, 'agent_limit_mb') or 'set'} MB limit {hits} times." if num(now, "agent_limit_mb")
                     else f"The research service reached its memory limit {hits} times.")
    if r_ and r_["seconds"] and r_["waited"] / 1e6 / r_["seconds"] >= 0.05:
        found.append(f"During research, some program was waiting for memory {share(r_['waited'], r_['seconds'])} of the time.")
    if num(worst, "available_mb") < LOW_MB:
        found.append(f"Available memory fell to {num(worst, 'available_mb')} MB on {worst['at']:%d %b at %H:%M}.")
    if not r_:
        found.append("No research has been measured yet, so this cannot show whether the memory is enough.")
    elif not found:
        found.append("The log shows no shortage of memory in this period.")
    if needed > total:            # on its own this is no shortage: swap also holds what nobody is using
        found.append(f"At the busiest minute, programs held {gb(needed)} of memory and swap together, on a server with {gb(total)}.")
    out += [f"- {x}" for x in found]
    if "before" not in s:
        out.append("- There is no measurement from before the hub was installed, so its effect on the server cannot be separated.")
    return "\n".join(out) + "\n"


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest="do", required=True)
    sub.add_parser("sample")
    sub.add_parser("report").add_argument("--days", type=int, default=7)
    args = a.parse_args()
    if args.do == "sample":
        return sample()
    text = report(load(FOLDER), args.days)
    print(text)
    if FOLDER.is_dir():
        path = FOLDER / f"report-{datetime.now():%Y-%m-%d}.md"
        path.write_text(text)
        print(f"Saved to {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
