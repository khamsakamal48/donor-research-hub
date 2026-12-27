"""hub-push: send a feed to the hub.

  HUB_URL=https://donor-hub.example  HUB_FEED_TOKEN=...  hub-push <feed dir> [--keep]

The feed is verified locally first. After a successful push the local files are deleted (they hold
personal data) unless --keep is given.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

import httpx

from .contract import read_feed


def main() -> int:
    ap = argparse.ArgumentParser(prog="hub-push")
    ap.add_argument("feed_dir", type=Path)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--url", default=os.environ.get("HUB_URL", "http://127.0.0.1:8080"))
    a = ap.parse_args()
    token = os.environ.get("HUB_FEED_TOKEN")
    if not token:
        print("HUB_FEED_TOKEN is not set (ask the hub admin for a feed token)", file=sys.stderr)
        return 2
    man, _ = read_feed(a.feed_dir)
    files = {"manifest": ("manifest.json", (a.feed_dir / "manifest.json").read_bytes(), "application/json"),
             "feed": ("pipeline_feed.parquet", (a.feed_dir / "pipeline_feed.parquet").read_bytes(),
                      "application/octet-stream")}
    r = httpx.post(f"{a.url.rstrip('/')}/api/feeds", files=files, headers={"Authorization": f"Bearer {token}"},
                   timeout=300)
    if r.status_code >= 300:
        print(f"push failed: HTTP {r.status_code}: {r.text[:500]}", file=sys.stderr)
        return 1
    print(r.json())
    if not a.keep:
        shutil.rmtree(a.feed_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
