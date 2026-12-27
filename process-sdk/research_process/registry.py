"""Which research processes this hub has installed, and which one new research uses.

    HUB_PROCESSES = "hni_networth:PROCESSES"                   (comma-separated module:attribute)
    HUB_PROCESS   = "hni-networth"                             (id for new runs; optional "id@version")

Several versions can be installed side by side (old runs recalculate under the version that made them).
New research uses the highest installed version of HUB_PROCESS unless a version is pinned.
"""
from __future__ import annotations

import importlib
import os
from functools import lru_cache

from .contract import ResearchProcess

DEFAULT_PROCESSES = "hni_networth:PROCESSES"


def _vkey(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else x for x in v.replace("-", ".").split("."))


@lru_cache(maxsize=1)
def installed() -> dict[tuple[str, str], ResearchProcess]:
    out: dict[tuple[str, str], ResearchProcess] = {}
    for spec in [s.strip() for s in os.environ.get("HUB_PROCESSES", DEFAULT_PROCESSES).split(",") if s.strip()]:
        mod, _, attr = spec.partition(":")
        obj = getattr(importlib.import_module(mod), attr or "PROCESS")
        for p in (obj if isinstance(obj, (list, tuple)) else [obj]):
            if not isinstance(p, ResearchProcess):
                raise TypeError(f"{spec} is not a ResearchProcess")
            if (p.id, p.version) in out:
                raise ValueError(f"{p.ref} is registered twice")
            out[(p.id, p.version)] = p
    if not out:
        raise RuntimeError("No research process is installed (HUB_PROCESSES)")
    return out


def get(process_id: str, version: str) -> ResearchProcess | None:
    return installed().get((process_id, version))


def active() -> ResearchProcess:
    want = os.environ.get("HUB_PROCESS", "")
    pid, _, ver = want.partition("@")
    procs = installed()
    if ver:
        p = procs.get((pid, ver))
        if p is None:
            raise RuntimeError(f"HUB_PROCESS={want} is not installed")
        return p
    cands = [p for (i, _), p in procs.items() if not pid or i == pid]
    if not cands:
        raise RuntimeError(f"HUB_PROCESS={want} is not installed")
    if not pid and len({p.id for p in cands}) > 1:
        raise RuntimeError("Several processes are installed; set HUB_PROCESS to the one new research uses")
    return max(cands, key=lambda p: _vkey(p.version))


def reset() -> None:
    """For tests that change HUB_PROCESSES."""
    installed.cache_clear()
