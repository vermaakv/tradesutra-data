#!/usr/bin/env python3
"""
TradeSutra morning cues (own code, Python standard library only).

Runs on GitHub Actions at about 8:40 AM IST, Monday to Friday, and writes data/global.json:
  gift_pct  GIFT Nifty % change, from NSE's public market-status feed
  us_pct    US index futures % change (average of S&P 500 and Nasdaq 100 futures), from Yahoo Finance's chart feed
A source that does not answer gives null, so the app simply leaves that cue out.
"""
import datetime as dt
import http.cookiejar
import json
import os
import sys
import time
import urllib.request

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ALLOWED = ("https://www.nseindia.com/", "https://query1.finance.yahoo.com/", "https://query2.finance.yahoo.com/")
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def get(url, accept="application/json", referer=None):
    if not url.startswith(ALLOWED):
        raise ValueError("address not allowed")
    h = {"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9"}
    if referer:
        h["Referer"] = referer
    with opener.open(urllib.request.Request(url, headers=h), timeout=30) as r:
        return r.read(2_000_000).decode("utf-8", "replace")


def sane(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, 2) if x == x and abs(x) < 20 else None


def gift():
    get("https://www.nseindia.com/", "text/html")
    time.sleep(2)
    obj = json.loads(get("https://www.nseindia.com/api/marketStatus", referer="https://www.nseindia.com/"))
    g = obj.get("giftnifty") if isinstance(obj, dict) else None
    if not isinstance(g, dict):
        return None
    pct = sane(g.get("PERCHANGE"))
    if pct is None:
        last, chg = g.get("LASTPRICE"), g.get("DAYCHANGE")
        try:
            pct = sane(float(chg) / (float(last) - float(chg)) * 100)
        except (TypeError, ValueError, ZeroDivisionError):
            pct = None
    return pct


def future(sym):
    for host in ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"):
        try:
            obj = json.loads(get(f"{host}/v8/finance/chart/{sym}?range=5d&interval=1d"))
            meta = obj["chart"]["result"][0]["meta"]
            last, prev = float(meta["regularMarketPrice"]), float(meta.get("chartPreviousClose") or meta["previousClose"])
            return sane((last / prev - 1) * 100) if prev > 0 else None
        except Exception as e:  # noqa: BLE001
            print("future failed:", sym, host, type(e).__name__)
    return None


def main():
    now = dt.datetime.now(IST)
    out = {"day": now.date().isoformat(), "time": now.strftime("%H:%M IST"), "gift_pct": None, "us_pct": None, "gift_source": ""}
    try:
        out["gift_pct"] = gift()
        out["gift_source"] = "NSE market status" if out["gift_pct"] is not None else "unavailable"
    except Exception as e:  # noqa: BLE001
        print("gift failed:", type(e).__name__)
        out["gift_source"] = "unavailable"
    us = [x for x in (future("ES%3DF"), future("NQ%3DF")) if x is not None]
    out["us_pct"] = round(sum(us) / len(us), 2) if us else None
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, "global.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    os.replace(tmp, os.path.join(DATA, "global.json"))
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
