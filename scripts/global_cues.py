#!/usr/bin/env python3
"""
TradeSutra morning cues (own code, Python standard library only).

Runs on GitHub Actions at about 8:40 AM IST, Monday to Friday, and writes data/global.json:
  gift_pct  GIFT Nifty % change, from NSE's public market-status feed, else NSE's GIFT Nifty feed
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


def pct_of(g, pct_key, last_key, chg_key):
    if not isinstance(g, dict):
        return None
    pct = sane(g.get(pct_key))
    if pct is None:
        try:
            last, chg = float(g.get(last_key)), float(g.get(chg_key))
            pct = sane(chg / (last - chg) * 100)
        except (TypeError, ValueError, ZeroDivisionError):
            pct = None
    return pct


def gift():
    """Returns (pct, source). Tries NSE's market-status feed, then NSE's GIFT Nifty feed."""
    get("https://www.nseindia.com/", "text/html")
    time.sleep(2)
    try:
        obj = json.loads(get("https://www.nseindia.com/api/marketStatus", referer="https://www.nseindia.com/"))
        g = obj.get("giftnifty") if isinstance(obj, dict) else None
        print("marketStatus keys:", sorted(obj)[:12] if isinstance(obj, dict) else type(obj).__name__)
        pct = pct_of(g, "PERCHANGE", "LASTPRICE", "DAYCHANGE")
        if pct is not None:
            return pct, "NSE market status"
    except Exception as e:  # noqa: BLE001
        print("marketStatus failed:", type(e).__name__)
    time.sleep(2)
    try:
        get("https://www.nseindia.com/option-chain", "text/html")
        time.sleep(2)
        obj = json.loads(get("https://www.nseindia.com/api/NextApi/apiClient?functionName=getGiftNifty",
                             referer="https://www.nseindia.com/option-chain"))
        d = obj.get("data") if isinstance(obj, dict) else None
        g = d.get("giftNifty") if isinstance(d, dict) else None
        print("getGiftNifty keys:", sorted(g)[:12] if isinstance(g, dict) else type(d).__name__)
        pct = pct_of(g, "perchange", "lastprice", "daychange")
        if pct is not None:
            return pct, "NSE GIFT Nifty feed"
    except Exception as e:  # noqa: BLE001
        print("getGiftNifty failed:", type(e).__name__)
    return None, "unavailable"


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
        out["gift_pct"], out["gift_source"] = gift()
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
