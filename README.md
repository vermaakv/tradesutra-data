# TradeSutra data

Public market data collected by scheduled jobs for the TradeSutra phone app.

| File | Job | What it holds |
|---|---|---|
| `data/deals.json` | Weekdays 7:30 PM IST | NSE bulk and block deals, last 365 days |
| `data/fiidii.json` | Weekdays 7:30 PM IST | FII/DII cash-market figures (Rs crore), last 365 days. **Provisional**, as NSE publishes them each evening |
| `data/status.json` | Weekdays 7:30 PM IST | When the evening job last ran and which sources worked |
| `data/global.json` | Weekdays ~8:40 AM IST | GIFT Nifty % change (NSE market status) and US index futures % change (Yahoo Finance chart feed); null when a source does not answer |
| `data/holders.json` | Saturdays 9:00 AM IST | Named shareholders above 1% (latest and previous quarter) for about 1,000 companies, from Screener.in's public company pages, read slowly and refreshed on a rolling basis |
| `data/holders_ids.json` | Saturdays | Screener.in company numbers, so later runs skip the company page |
| `data/holders_status.json` | Saturdays | What the last shareholding run did |
| `data/trendlyne_test.json` | Once, by hand | Whether trendlyne.com answers from GitHub and what its robots.txt allows (no data collected) |

Only public exchange data and public shareholding disclosures are stored here: no keys. The
jobs use GitHub's built-in token for their own run, so no key is stored anywhere.

Sources: National Stock Exchange of India public files, Screener.in public company pages, Yahoo
Finance chart feed. Information only, not investment advice.
