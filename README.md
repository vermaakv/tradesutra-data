# TradeSutra data

Public NSE market data collected each weekday at 7:30 PM IST by a scheduled job, for the
TradeSutra phone app.

| File | What it holds |
|---|---|
| `data/deals.json` | NSE bulk and block deals, last 365 days |
| `data/fiidii.json` | FII/DII cash-market figures (Rs crore), last 365 days. **Provisional**, as NSE publishes them each evening |
| `data/status.json` | When the job last ran and which sources worked |

Only public exchange data is stored here: no keys and no personal details. The job uses
GitHub's built-in token for its own run, so no key is stored anywhere.

Source: National Stock Exchange of India public files. Information only, not investment advice.
