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
- [x] Duplicate alerts: when related filers each file the same purchase (identical lines, same holding afterwards), only the first alerts; the others are stored as `duplicate`. In the history this removes 2,376 of 32,990 alerts (7%)
- [x] Correction: the two Douglas Emmett alerts of 2026-12-09 were not duplicates. The chief executive and the president each bought 109,500 shares; both alerts are right
- [ ] Opportunity: say in the alert when another insider of the same company alerted recently (the Douglas Emmett case)

## 2. Check the signal on historical data

- [x] Download SEC insider data sets into `data/raw` (2012 Q1 to 2026 Q3: `python -m trade_signal.research.sec_history`, then `...research.history`)
- [x] Base rates per day: 725 Form 4s, 61 with a purchase, 12 of $250K or more (2016 to 2026). Per hour is not possible: the data sets hold the filing day only
- [x] Historical prices: Alpaca daily prices since 2016, delisted companies included (`python -m trade_signal.research.daily_prices`)
- [x] First study: return above small companies at 1, 5, 20, 60 trading days, buying at the next day's open, before costs (`python -m trade_signal.research.event_study`)
- [ ] Not done: the pass rule was not written down before the 2022 to 2026 results were seen, so that period is no longer an untouched check
- [x] Filing times: the exact acceptance time of each past filing (`python -m trade_signal.research.filing_times`; 32,990 filings, 102 without a file on EDGAR)
- [x] Pass rule for the intraday study: agreed 2026-12-09 and recorded in the document, section 10, before any result was computed
- [x] Minute-price downloader and study code written and tested on made-up data (`...research.minute_prices`, `...research.intraday_study`); the study refuses to run until all times and prices are present
- [x] Minute prices fetched for the 1,976 market-hours filings of 2016 to May 2021, and for IWM for every minute since 2016; they agree with the daily prices (98.5% of day-end prices within 1%)
- [x] Within-minutes study run on 2026-12-10 on 3,611 market-hours filings: **FAIL** against the pass rule. After 0.4% costs: +0.53% in 2016 to 2021 (t 3.7), +0.03% in 2022 to 2026 (t 0.1). Two filings recomputed by hand match
- [x] Exploratory, same data: trailing stops of 3%, 5% and 8% did worse than holding in both periods; selling at the same day's close lost in both periods
- [x] Exploratory, settings fixed before the run: the "elevator" exit (sell on a drop from the high, only in profit, with a hard stop). File defaults (1.5% drop, 0.5% profit, 2% stop): -0.12% early, -0.26% late. Scaled to each stock's typical daily move: -0.02% early, -0.07% late, held 2.3 sessions instead of 5. Both below holding after 0.4% costs
- [x] Pass rule for the after-hours study: agreed 2026-12-10 and recorded in the document, section 11, before any after-hours price was downloaded (0.7% assumed for the round trip)
- [x] After-hours downloader and study code written and tested on made-up data; 12,743 filings accepted between 16:00 and 19:30 Eastern qualify
- [x] After-hours prices downloaded for all 12,743 filings (`python -m trade_signal.research.minute_prices --evening`)
- [x] After-hours study run on 2026-12-10 (`python -m trade_signal.research.evening_study`): **FAIL** against the pass rule. 6,326 of 12,743 filings (49.6%) had an evening trade to buy at. After 0.7% costs: +0.55% in 2016 to 2021 (t 4.0), +0.01% in 2022 to 2026 (t -0.8). Two filings recomputed by hand match
- [x] Exploratory, same filings: before costs the evening purchase made +0.71% in 2022 to 2026 (t 3.2) against +0.34% at the next open, so buying the same evening gained about 0.4 points, of which the extra cost assumed for it (0.3 points) takes most
- [x] Checked: Alpaca serves historical full-market bid and ask quotes on the free plan (one request, VSI 2018-02-06: bid 3.80, ask 3.85)
- [x] Bid-ask gap measurement built and tested (`trade_signal/research/quote_gaps.py`): the quote at the purchase and at the sale of the 3,611 daytime filings, choices fixed before any gap was measured; tried on 5 filings, quotes go back to January 2016
- [x] Quotes fetched for all 3,611 filings; 3,607 have a usable quote at both the purchase and the sale
- [x] Measured gap against the assumed 0.4% (`python -m trade_signal.research.quote_gaps --report`; exploratory, the FAIL verdict stands). Round trip at half of each gap: median 0.18% and mean 0.50% in 2016 to 2021, median 0.22% and mean 0.38% in 2022 to 2026. With each filing's own cost the 2022 to 2026 result is +0.06% (t 0.1) against +0.04% at the flat 0.4%: the assumption was about right on average and the picture does not change
- [x] Counting the purchase half only (the sale is a closing auction): +0.20% in 2022 to 2026 (t 1.0), still not distinguishable from zero
- [x] Split at the paper trader's existing limit (gap at the purchase of 1% or less, `max_spread_pct`, set on 2026-12-09; no other threshold tried), own cost taken off: +0.59% early and +0.20% late (t 0.7) under the limit; -0.41% early and -1.31% late (t -2.6) above it. The limit helps but does not rescue the signal; the paper results will show whether it holds
- [ ] Decide what follows the failed test (the rule forbids re-tuning on the same data and calling it a pass)
- [ ] Study weaknesses to fix: bankrupt companies are valued at their last price; results are before costs; 14,000 filings dropped by the price check have not been inspected
- [x] Live filter: reported price must be within 30% of the market price (the history shows preferred shares and typing errors reported as purchases)
- [x] Live filter: purchases whose footnotes mention an offering do not alert (they lost in both periods of the study)
- [x] Fixed: filings that write the trade date with a time zone were silently left out of the research signals (1 of 17 on day one)
- [x] Research was paused on 2026-12-09 and resumed the same day for one experiment: buying within minutes of the filing
- [x] Four differentiators tested on the daily study, exploratory, definitions fixed before the run (`python -m trade_signal.research.differentiators`; 20-day return above IWM, before costs). Only "finance chief" held in both periods under the live filter (+1.33% early, +1.66% late, on 309 and 251 events). Past record, price fall and chief executive did not; "after a silence" was positive in both periods but not above the rest in the early one
- [ ] Candidates only, not yet usable: finance chief, and first purchase after a year's silence. Confirm on filings after 2026-09-30 or on paper results before using either
- [x] Pass rule for the barred-window study (assume insiders are not honest): agreed 2026-12-10 and recorded in the document, section 12, before any earnings date was downloaded
- [x] Earnings dates from the SEC's bulk file of company filing lists (`python -m trade_signal.research.company_filings`): 897,945 8-K, 10-Q and 10-K filings for 7,434 of 8,039 companies
- [x] Barred-window study run on 2026-12-10 (`python -m trade_signal.research.barred_window`): **FAIL** on both tests, in the opposite direction. After 0.4% costs, 2022 to 2026: inside the window -1.84% (t -4.6) against -0.42% outside; late filings -1.51% (t -4.2) against -0.70% on time. Inside-window purchases did worse in every role and were followed by news at the usual rate. Three events checked by hand
- [ ] Candidates only, for excluding purchases: inside the barred window, and late filing. Confirm on filings after 2026-09-30 or on paper results
- [ ] Research paused on 2026-12-10 after five failed pass rules. Next: in early January, when the SEC publishes the 2026 Q4 data set, check every candidate (finance chief, after a silence, 1% gap limit, barred window, late filing, House $50K or more) once on the untouched filings
- [x] Pass rule for the combined model: agreed 2026-12-10 and recorded in the document, section 13, with 33 inputs including ten signs of noise
- [x] New inputs built: Form 3 dates and open-market sales (`insider_activity`), share counts (`company_shares`), industry codes (`company_filings`), daily volume (`daily_volume`)
- [x] Combined model run on 2026-12-10 (`python -m trade_signal.research.combined_model`): **FAIL**. After 0.4% costs, 2022 to September 2026: selections -1.25% (t -5.0) against -0.78% for the post's filter. The rounds chosen on 2021 were 1; the 300-round model's scores had no relation to returns. No reinforcement-learning agent built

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
- [x] Hardening (2026-12-10): stops and sales carry our own order id, so an order placed but not recorded after a crash is found again and not placed twice; an order that ends partly filled is counted and only the remaining shares are sold. Tested with a fake broker only, not yet seen on the paper account
- [x] Baseline rule: limit buy at the ask within 30 minutes of the filing, skipped while bid and ask are more than 1% apart; 5% trailing stop; sale before the close of session 5
- [ ] **You:** run `python -m trade_signal.run_trader` in a second terminal, next to the alert loop
- [x] Cost report built: `python -m trade_signal.trading.costs` measures each paper purchase and sale against the prices the studies assume, and counts alerts not bought by reason (quotes, too late, budget, not tradable)
- [ ] Replace the assumed 0.4% round trip with the measured cost once 30 trades are complete (first two purchases: +0.11% and +0.23%; no sales yet). Regulatory fees of about 1 cent on a $110 sale are not in the report
- [ ] Quotes: the free real-time quotes come from one exchange and jump for thinly traded stocks; read the count of alerts missed because of it from the cost report before considering paid data
- [ ] The trader must run at each open: on 2026-12-10, 14 alerts were waiting that it had never looked at
- [ ] Push a phone alert when the trader buys or sells
- [ ] Parameter study on history: best parameters per signal group, chosen on early years, judged on later years
- [ ] Compare paper results with the replay over 4 to 8 weeks
- [ ] Decide whether any real money is justified (day-trade limit checked: Alpaca removed the 3-day-trades rule on 2026-06-04)

## 4. House members

Built on 2026-12-10 and run once against the live site into a throwaway database. Alerts only; nothing here trades.

- [x] Collector: yearly index, new periodic transaction reports (`trade_signal/collectors/house_ptr.py`); the index is re-read only when it has changed
- [x] PDF parser for report tables; scanned reports are counted, not read. On all 509 reports of 2026: 442 read, 4,130 trades, matching an independent count of rows in every report; 67 scanned (13%)
- [x] Alerts for House trades (`python -m trade_signal.run_house`, hourly): purchases of a stock or its options whose range starts at $15,001 or more, in reports filed in the last 7 days. In 2026 that is 59 reports, about one a week
- [x] Trades of every report read are stored for research (tables `house_reports`, `house_trades`)
- [x] Live House collector running since 2026-12-10 (`python -m trade_signal.run_house`)
- [x] Decided 2026-12-10: alerts start at the $15,001 range; scanned reports are counted and send nothing
- [ ] Known limits: the index seems to change about once a day, so a report can be a day old when seen; the median purchase is filed 27 days after the trade; amounts are ranges
- [x] Pass rule agreed 2026-12-10, before any report was downloaded; recorded in the document, section 14
- [x] All 5,300 electronic reports from 2016 to October 2026 downloaded and read (`python -m trade_signal.research.house_history`): 49,720 trades. Older reports give no asset type; a ticker with no option words counts as a stock (decided before any return)
- [x] House purchases study run on 2026-12-10 (`python -m trade_signal.research.house_study`): **FAIL**. After 0.2% costs, above SPY: -0.72% in 2016 to 2021 (t -2.2), +0.01% in 2022 to 2026 (t 0.0). Bought the day after the trade (not possible in practice) it is no better, so members show no edge to copy. Two events checked by hand
- [ ] Candidates only: purchases of $50,001 or more were positive in 2022 to 2026 on small samples (152 and 42 events), not in 2016 to 2021
- [ ] Parser: older reports leak field labels into the asset description and write some codes in odd case. Not needed for the live 2026 layout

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
