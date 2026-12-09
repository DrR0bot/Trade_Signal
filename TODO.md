# Trade Signal: To-Do

Background and reasoning: `feasibility_evaluation.md`.
Mark an item done by changing `[ ]` to `[x]`.

## 0. Setup

- [x] Feasibility evaluation written
- [x] Project folders created
- [x] Python 3.12 virtual environment created (`.venv`)
- [x] Dependencies installed and pinned (`requirements.txt`)
- [x] Settings template created (`.env.example`)
- [x] `.env` holds your SEC contact name and email, and a random ntfy topic
- [ ] **You:** install the ntfy app on your phone and subscribe to the topic in `.env`
- [ ] **You:** decide where the bot runs (PC left on, or a small cloud server)
- [x] `.gitignore` added (excludes `.env`, `.venv`, caches, and the contents of `data` and `logs`)
- [x] **You:** create the git repository

## 1. SEC insider alerts (first working version)

Built, passing 29 offline tests, and run once against live EDGAR (2026-12-09).
Alerts go to ntfy (phone push) and to `data/alerts.txt`. Discord was dropped.

- [x] Local database of seen filings (`trade_signal/storage/db.py`)
- [x] Form 4 collector: poll EDGAR, parse filings (`trade_signal/collectors/sec_form4.py`)
- [x] Filter: open-market purchases over $250K, no 10b5-1 trades (`trade_signal/scoring/insider_filter.py`)
- [x] Alert text: 5 lines with size, price, filing link (`trade_signal/alerts/message.py`)
- [x] ntfy push and local alert file (`trade_signal/alerts/ntfy.py`, `alert_file.py`)
- [x] Runner: one poll, or every 5 minutes during EDGAR hours (`trade_signal/run_form4.py`)
- [x] Tests for parsing, filtering, polling and alerts (`tests`)
- [x] Live check against EDGAR: 50 filings read, 3 alerts, second poll fetched nothing twice
- [x] ntfy accepted a test message (`python -m trade_signal.run_form4 --test-alert`)
- [ ] **You:** confirm the test alert arrives on your phone
- [ ] Run the 5-minute loop unattended for a day and review `logs/form4.log`
- [ ] Decide whether 10% owners (funds) should alert, or only officers and directors
- [x] Bug fixed 2026-12-09: a filing whose download failed was retried only while it was still on the first page of the feed; one of seven failures that evening was never read (Phreesia, no purchase, so no alert was lost). Failed filings are now stored and retried every poll for 24 hours
- [ ] **You:** restart `python -m trade_signal.run_form4` so the fix takes effect
- [ ] Two alerts for one purchase: Douglas Emmett alerted twice within a minute for the same $999,735. Decide whether to merge alerts for the same stock and amount

## 2. Check the signal on historical data

- [x] Download SEC insider data sets into `data/raw` (2012 Q1 to 2026 Q3: `python -m trade_signal.research.sec_history`, then `...research.history`)
- [x] Base rates per day: 725 Form 4s, 61 with a purchase, 12 of $250K or more (2016 to 2026). Per hour is not possible: the data sets hold the filing day only
- [x] Historical prices: Alpaca daily prices since 2016, delisted companies included (`python -m trade_signal.research.daily_prices`)
- [x] First study: return above small companies at 1, 5, 20, 60 trading days, buying at the next day's open, before costs (`python -m trade_signal.research.event_study`)
- [ ] Not done: the pass rule was not written down before the 2022 to 2026 results were seen, so that period is no longer an untouched check
- [ ] Filing times: fetch the exact acceptance time of each past filing, to test buying within minutes instead of the next morning (`python -m trade_signal.research.filing_times`; 16,500 of 32,990 fetched, 2016 to May 2021; run again to finish, about 55 minutes)
- [x] Pass rule for the intraday study: agreed 2026-12-09 and recorded in the document, section 10, before any result was computed
- [x] Minute-price downloader and study code written and tested on made-up data (`...research.minute_prices`, `...research.intraday_study`); the study refuses to run until all times and prices are present
- [x] Minute prices fetched for the 1,976 market-hours filings of 2016 to May 2021, and for IWM for every minute since 2016; they agree with the daily prices (98.5% of day-end prices within 1%)
- [ ] After the filing times are complete: `python -m trade_signal.research.minute_prices` (about 15 minutes), then `python -m trade_signal.research.intraday_study`, and judge the result against the pass rule
- [ ] Study weaknesses to fix: bankrupt companies are valued at their last price; results are before costs; 14,000 filings dropped by the price check have not been inspected
- [x] Live filter: reported price must be within 30% of the market price (the history shows preferred shares and typing errors reported as purchases)
- [x] Live filter: purchases whose footnotes mention an offering do not alert (they lost in both periods of the study)
- [x] Fixed: filings that write the trade date with a time zone were silently left out of the research signals (1 of 17 on day one)
- [x] Research was paused on 2026-12-09 and resumed the same day for one experiment: buying within minutes of the filing
- [ ] Differentiators to test when research resumes: insider's past record, purchase after a price fall, chief executive against finance chief, first purchase after a long silence (sources in the document, section 9)

## 3. Trading through Alpaca (paper first)

Decided 2026-12-09: paper trading before real money. Entry and exit parameters are
not fixed; they are to be optimised per type of signal. Approach: record each signal
and the price path after it, replay any rule on those records, and use the paper
account to check that real orders behave like the replay.

- [x] Keep the full filing for every purchase, alerted or not, as research data
- [x] **You:** create Alpaca paper API keys and add them to `.env` (checked: account active, $2,000 paper cash)
- [x] Signal features per purchase: buyer role, size, number of buyers, share price, delay between trade and filing, stake increase
- [x] Price paths: minute prices after each purchase filing, fetched from Alpaca when needed and kept locally (history goes back to 2016)
- [x] Rule replay: apply any rule (entry delay, trailing stop, time limit) to price paths
- [x] Report: `python -m trade_signal.research.report` compares rules over all stored purchases
- [ ] Report by signal group (role, size, stake increase) once there are enough purchases
- [x] Stocks Alpaca cannot trade are skipped by the trader (on day one, 3 of 17 purchase filings were for two off-exchange stocks, CBKM and CWGL)
- [x] Paper executor: `python -m trade_signal.run_trader` buys each alert and manages the sale (checked live: 2 paper purchases with trailing stops on 2026-12-09)
- [x] Safety limits: paper keys only, $110 per alert, $330 per session, never more than account cash, one order per filing, one position per stock, `data/STOP` file halts buying
- [x] Baseline rule: limit buy at the ask within 30 minutes of the filing, skipped while bid and ask are more than 1% apart; 5% trailing stop; sale before the close of session 5
- [ ] **You:** run `python -m trade_signal.run_trader` in a second terminal, next to the alert loop
- [ ] Replace the assumed 0.2% cost per side with the bid-ask gap recorded at each paper purchase (Alpaca commission is $0; regulatory fees are about 1 cent on a $110 sale)
- [ ] Quotes: the free real-time quotes come from one exchange and jump for thinly traded stocks; count how many alerts are missed because of it before considering paid data
- [ ] Push a phone alert when the trader buys or sells
- [ ] Parameter study on history: best parameters per signal group, chosen on early years, judged on later years
- [ ] Compare paper results with the replay over 4 to 8 weeks
- [ ] Decide whether any real money is justified (day-trade limit checked: Alpaca removed the 3-day-trades rule on 2026-06-04)

## 4. House members

- [ ] Collector: yearly index, new periodic transaction reports
- [ ] PDF parser for report tables; skip and count scanned reports
- [ ] Alerts for House trades

## 5. Prediction-market wallets

- [ ] Confirm that "whales" means Polymarket wallets for this project
- [ ] Choose the wallets to follow and record the rule used
- [ ] Collector: trades per wallet
- [ ] Rule: 3 or more wallets in the same market within 15 minutes

## 6. Combined score

- [ ] Cluster buys: several insiders in the same company
- [ ] Committee match for Congress trades
- [ ] Single score with a threshold, tuned on the backtest

## 7. Senate

- [ ] Read the Senate site's terms page
- [ ] Try plain requests at a slow rate
- [ ] Only if blocked: headless browser through Playwright (Obscura, or Chromium as fallback)
- [ ] Parser and alerts for Senate trades
