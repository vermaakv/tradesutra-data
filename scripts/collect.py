#!/usr/bin/env python3
"""
TradeSutra evening data job (own code, Python standard library only).

Runs on GitHub Actions at 7:30 PM IST, Monday to Friday, and writes public NSE data that the
TradeSutra phone app reads:
  data/deals.json   bulk and block deals for the last 365 days
  data/fiidii.json  FII/DII cash-market figures (Rs crore, provisional) for the last 365 days
  data/status.json  when the job last ran and what worked

Only public exchange data is stored: no keys, no personal details. Each source that fails is
reported in status.json and the files keep their previous contents.
"""
import csv
import datetime as dt
import http.cookiejar
import io
import json
import os
import re
import sys
import time
import urllib.request

KEEP_DAYS = 365
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SYM = re.compile(r"^[A-Z0-9&\-]{1,20}$")
MAX_BYTES = 20 * 1024 * 1024

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def get(url, accept="*/*", referer="https://www.nseindia.com/"):
    if not url.startswith(("https://www.nseindia.com/", "https://nsearchives.nseindia.com/", "https://archives.nseindia.com/")):
        raise ValueError("not an NSE address")
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9", "Referer": referer,
    })
    with opener.open(req, timeout=30) as r:
        body = r.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("file too large")
        return body.decode("utf-8", "replace")


def warm():
    """NSE's website API needs the cookies its home page sets."""
    try:
        get("https://www.nseindia.com/", "text/html")
        time.sleep(2)
        get("https://www.nseindia.com/market-data/fii-dii-activity", "text/html")
        time.sleep(1)
    except Exception as e:  # noqa: BLE001 - reported later through the API call
        print("warm-up failed:", e)


def load(name):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=True)
    os.replace(tmp, os.path.join(DATA, name))


def num(s):
    try:
        x = float(str(s).replace(",", "").strip())
        return x if x == x and abs(x) < 1e13 else None
    except ValueError:
        return None


def day(s):
    s = str(s).strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- deals

def deals_csv(text, kind):
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return None
    head = [h.strip().lower() for h in rows[0]]

    def col(*keys):
        for i, h in enumerate(head):
            if any(k in h for k in keys):
                return i
        return -1

    i_date, i_sym, i_client = col("date"), col("symbol"), col("client")
    i_side, i_qty, i_price = col("buy/sell", "buy / sell", "buy"), col("quantity"), col("price")
    if min(i_date, i_sym, i_client, i_side, i_qty) < 0:
        return None
    out = []
    for f in rows[1:]:
        if len(f) <= max(i_date, i_sym, i_client, i_side, i_qty):
            continue
        d = day(f[i_date])
        sym = f[i_sym].strip().upper()
        side = f[i_side].strip().upper()
        qty = num(f[i_qty])
        if not d or not SYM.match(sym) or side[:1] not in ("B", "S") or not qty or qty <= 0:
            continue
        price = num(f[i_price]) if i_price >= 0 and i_price < len(f) else 0.0
        out.append({"date": d, "symbol": sym, "client": f[i_client].strip()[:80], "buy": side[:1] == "B",
                    "qty": qty, "price": price or 0.0, "kind": kind})
    return out


def collect_deals():
    fresh, ok = [], True
    for path, kind in (("/content/equities/bulk.csv", "Bulk"), ("/content/equities/block.csv", "Block")):
        got = None
        for host in ("https://nsearchives.nseindia.com", "https://archives.nseindia.com"):
            try:
                got = deals_csv(get(host + path, "text/csv"), kind)
                if got is not None:
                    break
            except Exception as e:  # noqa: BLE001
                print("deals", kind, host, "failed:", e)
        if got is None:
            ok = False
        else:
            fresh += got
    return fresh, ok


def merge_deals(rows, cutoff):
    """One row per deal, newest first.

    v1.0: NSE sometimes lists the same trade in both the bulk and the block file. Rows with the same
    date, symbol, client, side, quantity and price are one deal; it is kept once with kind
    "Bulk+Block" so the app does not count it twice.
    """
    by_key = {}
    for d in rows:
        if not isinstance(d, dict) or not isinstance(d.get("date"), str) or d["date"] < cutoff:
            continue
        key = "|".join(str(d.get(k)) for k in ("date", "symbol", "client", "buy", "qty", "price")).upper()
        have = by_key.get(key)
        if have is None:
            by_key[key] = dict(d)
            continue
        kinds = set(str(have.get("kind", "")).split("+")) | set(str(d.get("kind", "")).split("+"))
        kinds.discard("")
        have["kind"] = "+".join(k for k in ("Bulk", "Block") if k in kinds) or have.get("kind", "")
    merged = list(by_key.values())
    merged.sort(key=lambda d: d["date"], reverse=True)
    return merged


# ---------------------------------------------------------------- FII/DII

def collect_fiidii():
    """NSE's provisional FII/DII figures for the latest day."""
    text = get("https://www.nseindia.com/api/fiidiiTradeReact", "application/json",
               "https://www.nseindia.com/market-data/fii-dii-activity")
    rows = json.loads(text)
    if not isinstance(rows, list):
        return None
    out = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        cat = str(r.get("category", "")).upper()
        d = day(r.get("date", ""))
        b, s, n = num(r.get("buyValue")), num(r.get("sellValue")), num(r.get("netValue"))
        if not d or n is None:
            continue
        e = out.setdefault(d, {"date": d})
        if cat.startswith("FII") or "FPI" in cat:
            e.update(fiiBuy=b, fiiSell=s, fiiNet=n)
        elif cat.startswith("DII"):
            e.update(diiBuy=b, diiSell=s, diiNet=n)
    return [e for e in out.values() if "fiiNet" in e and "diiNet" in e]


# ---------------------------------------------------------------- main

def main():
    now = dt.datetime.now(IST)
    cutoff = (now.date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    status = {"updated": now.strftime("%Y-%m-%d %H:%M IST"), "deals": "ok", "fiidii": "ok"}

    fresh, ok = collect_deals()
    old = load("deals.json")
    merged = merge_deals(fresh + (old if isinstance(old, list) else []), cutoff)
    save("deals.json", merged)
    if not ok:
        status["deals"] = "NSE deal files could not be downloaded"
    status["dealCount"] = len(merged)

    warm()
    try:
        got = collect_fiidii()
        if not got:
            raise ValueError("no rows")
        old = {r["date"]: r for r in load("fiidii.json") if isinstance(r, dict) and isinstance(r.get("date"), str)}
        for r in got:
            old[r["date"]] = r
        rows = sorted((r for r in old.values() if r["date"] >= cutoff), key=lambda r: r["date"], reverse=True)
        save("fiidii.json", rows)
    except Exception as e:  # noqa: BLE001
        print("fii/dii failed:", e)
        status["fiidii"] = "NSE did not answer"
        if not os.path.exists(os.path.join(DATA, "fiidii.json")):
            save("fiidii.json", [])

    save("status.json", status)
    print(json.dumps(status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
