# Trade Signal: To-Do

Background and reasoning: `feasibility_evaluation.md`.
Mark an item done by changing `[ ]` to `[x]`.

## 0. Setup

- [x] Feasibility evaluation written
- [x] Project folders created
- [x] Python 3.12 virtual environment created (`.venv`)
- [x] Dependencies installed and pinned (`requirements.txt`)
- [x] Settings template created (`.env.example`)
- [ ] **You:** copy `.env.example` to `.env` and add your SEC contact name and email
- [ ] **You:** create a Discord server and channel webhook; add the URL to `.env`
- [ ] **You:** decide where the bot runs (PC left on, or a small cloud server)
- [x] `.gitignore` added (excludes `.env`, `.venv`, caches, and the contents of `data` and `logs`)
- [ ] **You:** create the git repository

## 1. SEC insider alerts (first working version)

- [ ] Local database of seen filings (`trade_signal/storage`)
- [ ] Form 4 collector: poll EDGAR, parse filings (`trade_signal/collectors`)
- [ ] Filter: open-market purchases over $250K, no 10b5-1 trades (`trade_signal/scoring`)
- [ ] Discord alert: 5 lines with size, price, filing link (`trade_signal/alerts`)
- [ ] Scheduler: run every 5 minutes during EDGAR hours
- [ ] Tests for parsing and filtering (`tests`)

## 2. Check the signal on historical data

- [ ] Download SEC insider data sets into `data/raw`
- [ ] Base rates: filings per day and hour, share that pass the filter (`research`)
- [ ] Choose a free historical price source
- [ ] Backtest: return above market at 1, 5, 20, 60 trading days after filing, after costs
- [ ] Write down the pass rule before looking at 2022 to 2026 results

## 3. House members

- [ ] Collector: yearly index, new periodic transaction reports
- [ ] PDF parser for report tables; skip and count scanned reports
- [ ] Alerts for House trades

## 4. Prediction-market wallets

- [ ] Confirm that "whales" means Polymarket wallets for this project
- [ ] Choose the wallets to follow and record the rule used
- [ ] Collector: trades per wallet
- [ ] Rule: 3 or more wallets in the same market within 15 minutes

## 5. Combined score

- [ ] Cluster buys: several insiders in the same company
- [ ] Committee match for Congress trades
- [ ] Single score with a threshold, tuned on the backtest

## 6. Senate

- [ ] Read the Senate site's terms page
- [ ] Try plain requests at a slow rate
- [ ] Only if blocked: headless browser through Playwright (Obscura, or Chromium as fallback)
- [ ] Parser and alerts for Senate trades

## 7. Forward test

- [ ] Log every alert with a timestamp and a hypothetical entry price
- [ ] Review after 4 to 8 weeks against the backtest
- [ ] Decide whether any real money is justified
