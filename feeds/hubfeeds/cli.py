"""hub-feed: build a pipeline feed from an upstream project.

  hub-feed prominent-alums [--root PATH]          → prints the feed directory
  hub-feed propensity [--root PATH] [--top 2000]  (on the IITB network)
  hub-feed propensity --from-export FILE --as-of 2026-12-01   (anywhere, from the exported workbook)
  hub-feed check <feed dir>                       → verify checksum and contract
"""
import argparse
from datetime import date
from pathlib import Path

from .contract import read_feed


def main() -> int:
    ap = argparse.ArgumentParser(prog="hub-feed")
    ap.add_argument("source", choices=["prominent-alums", "propensity", "check"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--root", type=Path)
    ap.add_argument("--top", type=int, default=2000)
    ap.add_argument("--from-export", type=Path, help="propensity only: the exported workbook")
    ap.add_argument("--as-of", type=date.fromisoformat, help="with --from-export: the date of the scores")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.from_export and (a.source != "propensity" or not a.as_of):
        ap.error("--from-export is for propensity and needs --as-of YYYY-MM-DD")
    if a.source == "check":
        man, rows = read_feed(Path(a.path))
        linked = sum(1 for r in rows if r.re_lookup_id or r.re_constituent_id)
        print(f"{man.source}: {man.row_count} rows as of {man.as_of}; {linked} linked to Raiser's Edge; OK")
        return 0
    if a.source == "prominent-alums":
        from .adapters import prominent_alums as m
        out = m.build(**({"root": a.root} if a.root else {}), out_dir=a.out)
    else:
        from .adapters import propensity as m
        out = m.build_from_export(a.from_export, a.as_of, out_dir=a.out) if a.from_export else \
            m.build(**({"root": a.root} if a.root else {}), top_n=a.top, out_dir=a.out)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
