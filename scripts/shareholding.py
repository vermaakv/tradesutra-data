#!/usr/bin/env python3
"""
TradeSutra weekly shareholding job (own code, Python standard library only).

Runs on GitHub Actions every Saturday (and once by hand after a build). For about 1,000 companies
(Nifty Total Market + Nifty Microcap 250 + the Big Bull investors' starting lists) it reads the
named shareholders above 1% from Screener.in's public company pages, slowly (one request every
3 seconds), and writes:
  data/holders.json      symbol -> latest and previous quarter's named holders, market cap, price
  data/holders_ids.json  symbol -> Screener.in company numbers (so later runs skip the page)
  data/holders_status.json  what the last run did

Rolling refresh: companies never read come first, then those whose latest filing is older than the
newest quarter seen, oldest read first. A run stops after MAX_MINUTES (default 50) or if Screener.in
asks us to slow down; the next run carries on. Only public shareholding disclosures are stored.
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SYM = re.compile(r"^[A-Z0-9&\-]{1,20}$")
MAX_BYTES = 6 * 1024 * 1024
GAP_S = float(os.environ.get("GAP_SECONDS", "3.0"))
MAX_MINUTES = float(os.environ.get("MAX_MINUTES", "50"))
GROUPS = {"public": "Individual", "domestic_institutions": "Institutional", "foreign_institutions": "FII", "promoters": "Promoter"}
# Promoter holdings are read only where a tracked investor is the promoter.
PROMOTER_OF = {"DMART", "MOTILALOFS"}
# Each list: niftyindices.com first, NSE's archive copy second.
INDEX_LISTS = [
    ["https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv",
     "https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv"],
    ["https://www.niftyindices.com/IndexConstituent/ind_niftymicrocap250_list.csv",
     "https://nsearchives.nseindia.com/content/indices/ind_niftymicrocap250_list.csv"],
]
# Market cap and price come from the company page, refreshed this often.
PAGE_DAYS = 28
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


class SlowDown(Exception):
    pass


_last = [0.0]


def get(url, accept="text/html"):
    if not url.startswith(("https://www.screener.in/", "https://www.niftyindices.com/", "https://nsearchives.nseindia.com/")):
        raise ValueError("address not allowed")
    if url.startswith("https://www.screener.in/"):
        wait = _last[0] + GAP_S - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    return None
                return body.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                # Asked to slow down: rest, then try again (gives up after the third rest).
                time.sleep(90 * (attempt + 1))
                _last[0] = time.time()
                continue
            if e.code == 429:
                raise SlowDown()
            if e.code == 404:
                return None
            raise
    return None


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=True, sort_keys=True)
    os.replace(tmp, os.path.join(DATA, name))


def num(s):
    try:
        x = float(re.sub(r"[^0-9.\-]", "", str(s)))
        return x if x == x and abs(x) < 1e13 else None
    except ValueError:
        return None


QUARTER_MONTHS = (3, 6, 9, 12)
# Labels rejected by month_end (future or not a quarter end), counted for the status file.
REJECTED = {"future": 0, "not_quarter_end": 0}


def month_end(label, today=None):
    """Quarter-end date for a Screener column label such as "Sep 2026".

    v1.0: a label that is not a quarter end (Mar, Jun, Sep, Dec) or lies in the future is rejected
    and counted, so a stray filing date can no longer pass as the newest quarter.
    """
    p = label.strip().lower().split()
    if len(p) != 2 or p[0][:3] not in MONTHS or not p[1].isdigit():
        return None
    y, m = int(p[1]), MONTHS.index(p[0][:3]) + 1
    if not 1990 <= y <= 2100:
        return None
    if m not in QUARTER_MONTHS:
        REJECTED["not_quarter_end"] += 1
        return None
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    end = nxt - dt.timedelta(days=1)
    if end > (today or dt.datetime.now(IST).date()):
        REJECTED["future"] += 1
        return None
    return end.isoformat()


def valid_quarter(d, today=None):
    """True for an ISO date that is a past (or today's) quarter end."""
    try:
        x = dt.date.fromisoformat(str(d))
    except ValueError:
        return False
    nxt = x + dt.timedelta(days=1)
    return x.month in QUARTER_MONTHS and nxt.day == 1 and x <= (today or dt.datetime.now(IST).date())


def clean(s):
    s = re.sub(r"<[^>]*>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r"\s+", " ", s).strip()


def company_list():
    syms, ok = [], 0
    for urls in INDEX_LISTS:
        for url in urls:
            try:
                text = get(url, "text/csv") or ""
                got = [(row.get("Symbol") or "").strip().upper() for row in csv.DictReader(io.StringIO(text))]
                got = [x for x in got if SYM.match(x)]
                if len(got) >= 50:  # a real list, not an error page
                    syms += got
                    ok += 1
                    break
                print("index list looked wrong:", url, len(got))
            except Exception as e:  # noqa: BLE001
                print("index list failed:", url, type(e).__name__)
    with open(os.path.join(HERE, "seeds.txt"), encoding="utf-8") as f:
        syms += [s.strip().upper() for s in f if SYM.match(s.strip().upper())]
    return list(dict.fromkeys(syms)), ok


def page_ids(sym):
    """Screener.in company numbers, market cap (Rs cr) and price from the company page."""
    for path in (f"/company/{sym}/consolidated/", f"/company/{sym}/"):
        html = get("https://www.screener.in" + path)
        if not html:
            continue
        w = re.search(r"data-warehouse-id=[\"'](\d{1,12})[\"']", html)
        c = re.search(r"data-company-id=[\"'](\d{1,12})[\"']", html)
        if not (w or c):
            continue
        top = {}
        m = re.search(r"<ul[^>]*id=[\"']top-ratios[\"'][^>]*>(.*?)</ul>", html, re.S | re.I)
        if m:
            for li in re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S | re.I):
                n = re.search(r"class=[\"'][^\"']*\bname\b[^\"']*[\"'][^>]*>(.*?)</span>", li, re.S | re.I)
                v = re.search(r"class=[\"'][^\"']*\bnumber\b[^\"']*[\"'][^>]*>(.*?)</span>", li, re.S | re.I)
                if n and v:
                    top[clean(n.group(1)).lower()] = num(clean(v.group(1)))
        return {"w": w.group(1) if w else "", "c": c.group(1) if c else "",
                "mcap": top.get("market cap"), "price": top.get("current price")}
    return None


def investors(ids, group):
    """Named holders of one group. Screener's API answers by company id; the warehouse id is tried second."""
    for i in [x for x in dict.fromkeys((ids.get("c"), ids.get("w"))) if x]:
        text = get(f"https://www.screener.in/api/3/{i}/investors/{group}/quarterly/", "application/json")
        if text is None:
            continue
        try:
            obj = json.loads(text)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        out = {}
        for name, q in obj.items():
            n = clean(str(name))[:150]
            if not n or not isinstance(q, dict):
                continue
            m = {}
            for k, v in q.items():
                d, p = month_end(str(k)), num(v)
                if d and p is not None and 0 <= p <= 100:
                    m[d] = p
            if m:
                out[n] = m
        if out:
            return out
    return {}


def read_company(sym, ids):
    rows = []
    for g, cat in GROUPS.items():
        if g == "promoters" and sym not in PROMOTER_OF:
            continue
        for n, q in investors(ids, g).items():
            rows.append((n, cat, q))
    dates = sorted({d for _, _, q in rows for d in q}, reverse=True)
    d0 = dates[0] if dates else ""
    d1 = dates[1] if len(dates) > 1 else ""

    def at(d):
        return [[n, cat, round(q[d], 2)] for n, cat, q in rows if d and d in q]
    return {"date": d0, "prev_date": d1, "holders": at(d0), "prev": at(d1),
            "market_cap": ids.get("mcap"), "price": ids.get("price")}


def main():
    start = time.time()
    now = dt.datetime.now(IST)
    data = load("holders.json", {})
    companies = data.get("companies", {}) if isinstance(data, dict) else {}
    read_at = data.get("read_at", {}) if isinstance(data, dict) else {}
    ids_all = load("holders_ids.json", {})
    syms, lists_ok = company_list()
    if lists_ok == 0:
        syms = list(dict.fromkeys(syms + sorted(companies)))
    # v1.0: companies saved earlier with a bad latest date (future or not a quarter end) are dropped,
    # so they are read again, and the newest quarter is worked out from good dates only.
    bad = [s for s, c in companies.items() if not valid_quarter(c.get("date", ""), now.date())]
    for s in bad:
        companies.pop(s, None)
        read_at.pop(s, None)
    newest = max((c.get("date", "") for c in companies.values()), default="")

    def priority(s):
        c = companies.get(s)
        if c is None:
            return (0, "")
        return (1 if c.get("date", "") < newest else 2, read_at.get(s, ""))
    todo = sorted(syms, key=priority)
    done = failed = 0
    stop = "finished the list"
    for s in todo:
        if (time.time() - start) / 60 > MAX_MINUTES:
            stop = f"time limit ({MAX_MINUTES:.0f} min)"
            break
        c = companies.get(s)
        page_fresh = ids_all.get(s, {}).get("page_at", "") >= (now.date() - dt.timedelta(days=PAGE_DAYS)).isoformat()
        if c is not None and c.get("date") == newest and newest and page_fresh and read_at.get(s, "") >= (now.date() - dt.timedelta(days=80)).isoformat():
            continue  # already has the newest quarter
        try:
            ids = ids_all.get(s)
            stale_page = not ids or ids.get("page_at", "") < (now.date() - dt.timedelta(days=PAGE_DAYS)).isoformat()
            if stale_page:
                # The company page gives the market cap and price; it is read again every PAGE_DAYS days.
                ids = page_ids(s)
                if not ids:
                    read_at[s] = now.date().isoformat()
                    continue
                ids_all[s] = {"w": ids["w"], "c": ids["c"], "page_at": now.date().isoformat()}
            else:
                ids = dict(ids)
                if c:
                    ids["mcap"], ids["price"] = c.get("market_cap"), c.get("price")
            got = read_company(s, ids)
            if got["date"]:
                companies[s] = got
            read_at[s] = now.date().isoformat()
            done += 1
        except SlowDown:
            stop = "Screener.in asked to slow down"
            break
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("failed:", s, type(e).__name__)
            if failed >= 25 and failed > done:
                stop = "too many failures"
                break
        if done and done % 50 == 0:
            save("holders.json", {"generated": now.date().isoformat(), "companies": companies, "read_at": read_at})
            save("holders_ids.json", ids_all)
    save("holders.json", {"generated": now.date().isoformat(), "companies": companies, "read_at": read_at})
    save("holders_ids.json", ids_all)
    status = {"updated": now.strftime("%Y-%m-%d %H:%M IST"), "listed": len(syms), "index_lists_ok": lists_ok,
              "read_this_run": done, "failed": failed, "companies": len(companies), "stopped": stop,
              "dropped_bad_dates": len(bad), "rejected_labels": dict(REJECTED),
              "left_to_read": sum(1 for x in syms if x not in companies or companies[x].get("date", "") < newest),
              "minutes": round((time.time() - start) / 60, 1)}
    save("holders_status.json", status)
    print(json.dumps(status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
