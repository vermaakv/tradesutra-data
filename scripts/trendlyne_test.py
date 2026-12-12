#!/usr/bin/env python3
"""
One-time check (v0.9 plan): does trendlyne.com answer from GitHub's servers, and does its
robots.txt allow automated reading of shareholding pages? Writes data/trendlyne_test.json.
Reads only robots.txt and the home page; no data is collected. Whether its terms allow use is
for Ashok to decide from this result.
"""
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def fetch(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            return r.status, r.read(500_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # noqa: BLE001
        return type(e).__name__, ""


def main():
    rs, robots = fetch("https://trendlyne.com/robots.txt")
    hs, _ = fetch("https://trendlyne.com/")
    disallow, agent_all = [], False
    for line in robots.splitlines():
        k, _, v = line.partition(":")
        k, v = k.strip().lower(), v.strip()
        if k == "user-agent":
            agent_all = v == "*"
        elif k == "disallow" and agent_all and v:
            disallow.append(v)
    blocked = [d for d in disallow if "/equity" in d or "share-holding" in d or d == "/"]
    out = {"checked": dt.date.today().isoformat(), "robots_status": rs, "home_status": hs,
           "robots_disallow_count": len(disallow), "shareholding_paths_blocked": blocked[:20],
           "verdict": "reachable" if hs == 200 else "not reachable from GitHub"}
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "trendlyne_test.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
