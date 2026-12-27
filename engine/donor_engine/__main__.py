"""CLI.
  python -m donor_engine compute facts.json [--ruleset 1.0]   → result JSON on stdout
  python -m donor_engine schema                               → JSON Schema of confirmed facts
  python -m donor_engine ruleset [--ruleset 1.0]              → the ruleset with tags and sources
"""
import argparse
import json
import sys

from . import Facts, Ruleset, compute


def main() -> int:
    ap = argparse.ArgumentParser(prog="donor_engine")
    ap.add_argument("cmd", choices=["compute", "schema", "ruleset"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--ruleset", default="1.0")
    a = ap.parse_args()
    if a.cmd == "schema":
        out = Facts.model_json_schema()
    elif a.cmd == "ruleset":
        out = Ruleset.load(a.ruleset).describe()
    else:
        if not a.path:
            ap.error("compute needs a facts.json path ('-' for stdin)")
        raw = sys.stdin.read() if a.path == "-" else open(a.path, encoding="utf-8").read()
        out = compute(Facts.model_validate_json(raw), Ruleset.load(a.ruleset))
    json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
