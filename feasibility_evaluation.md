# Trade Signal: feasibility and profit-claim evaluation

Date: 2026-12-09
Source: two screenshots of one Reddit post (`62929.png`, `62930.png`)

## 1. Summary

- **The alert system is buildable.** Every data source named is public and free. A first version (Form 4 alerts to Discord) takes about a day; all five parts take about a week. These are my estimates.
- **The profit claim cannot be confirmed or disproved from the post.** You are right that only data and experiments can settle whether an edge exists.
- **What can be said today:** the claimed result (+764% in 8 hours) is roughly a thousand times larger than the best edge published research has found for these signals, and the post leaves out everything needed to check it.
- **Recommended path:** test the signal on free historical data (2 to 4 days of work) before building anything that trades.

## 2. The process the post describes

The post describes five scheduled jobs. None of them needs a special "bot" product; a Python script on a scheduler does the same work.

| Step | What it does | Source | Effort (estimate) |
|---|---|---|---|
| 1. Form 4 Watch | Every 5 minutes, pull new insider filings. Keep only open-market purchases (transaction code P) over $250K. Drop grants and pre-planned (10b5-1) trades. | SEC EDGAR | 0.5 to 1 day |
| 2. Congress Radar | Detect new periodic transaction reports from House and Senate members. | House Clerk, Senate eFD | 2 to 4 days |
| 3. Whale Tracker | Watch 50 chosen wallets; fire when 3 or more enter the same market within 15 minutes. | On-chain / prediction-market data | 1 to 2 days |
| 4. Convergence | Score each event (cluster buys, committee match, whale overlap). Drop anything under 80/100. | Own rules | 1 to 2 days |
| 5. Brief | Send a 5-line Discord message with size, price and filing link. | Discord webhook | About 1 hour |

How the data flows:

1. A scheduler triggers the three collectors (steps 1 to 3).
2. Each collector stores raw events in a local database, so nothing is alerted twice.
3. The scorer (step 4) reads new events and assigns a score.
4. Events above the threshold go to Discord (step 5).
5. **There is no step 6.** The post never says what was bought, where, in what size, or when it was sold.

Practical notes:

- A closed laptop runs nothing. This needs a small always-on server or a cloud scheduler.
- SEC asks automated clients to identify themselves and stay under 10 requests per second.
- Congress reports give dollar ranges only, with no price. "Exact size and entry price" is only possible for Form 4.
- Some Congress reports are scanned paper, which needs text recognition and will be the most fragile part.

## 3. Why the profit claim does not hold up as evidence

The claim: $100 became $864 between 23:00 and 07:00, from 19 alerts.

I cannot prove this did not happen. The points below are reasons it should not be treated as evidence that the system makes money.

### 3.1 The size of the return against published research

| Signal | Study | Period | Finding |
|---|---|---|---|
| Insider purchases | Jeng, Metrick, Zeckhauser | 1975 to 1996 | About 0.4% per month above market. One-sixth of that arrives in the first 5 days. |
| "Opportunistic" insider trades | Cohen, Malloy, Pomorski | 1986 to 2007 | About 0.82% per month. Routine trades: about zero. |
| Senate purchases | Ziobrowski et al. | 1993 to 1998 | About 0.85% per month above market. |
| House purchases | Ziobrowski et al. | 1985 to 2001 | About 0.55% per month above market. |
| Congress portfolios | Eggers, Hainmueller | 2004 to 2008 | About 2.8% per year *below* market. |
| All Congress trades | NBER working paper 35041 | 2012 to 2023 | Slightly below market on average. Larger trades: about +1.15% over a year. |

What this shows:

- **Insider purchases:** there is a documented edge, but it is under 1% per month and builds over weeks.
- **Congress trades:** this is the contested part. Older studies found an edge; studies of the period since disclosure became mandatory mostly do not.
- **The post:** +764% in one night. Even the most favourable study is three orders of magnitude short of that.
- **A follower earns less than the study figures.** The insider studies measure from the day after the trade. A follower can only buy after the filing, up to 2 business days later.

### 3.2 The arithmetic

To turn $100 into $864 with 19 trades:

- **Trading one after another, reinvesting everything:** about +12% on every trade, 19 wins in a row, in 8 hours.
- **Splitting $100 evenly across 19 positions:** an average gain of +764% per position.

Neither pattern looks like buying stocks that an executive bought. Both look like one or two very high-variance bets paying off.

### 3.3 The clock

EDGAR publishes filings 06:00 to 22:00 Eastern, Monday to Friday. The poster's time zone is unknown, so here are three cases:

| If the poster is in | Window in Eastern time | EDGAR publishing | Regular US stock session open |
|---|---|---|---|
| US Eastern | 23:00 to 07:00 | 1 hour | 0 minutes |
| US Pacific | 02:00 to 10:00 | 4 hours | 30 minutes |
| Central Europe | 17:00 to 01:00 | 5 hours | 0 minutes |

- In every case, the regular stock market is closed for almost the whole session. Extended-hours trading exists but is thin.
- So the gain most likely did not come from stocks. It would have to come from something that trades around the clock, such as prediction markets or crypto.
- If that is so, the SEC and Congress feeds had little to do with the result, and the "whale" part carried it.
- Whether 1,027 filings and 19 qualifying purchases fit in one of these windows is unknown. I have not measured it; step 1 of the test plan does.

### 3.4 The information is already old and public

- A Form 4 can arrive up to 2 business days after the trade.
- A Congress report can arrive up to 45 days after the trade.
- Everyone gets the filing at the same moment. Professional firms read it in under a second; a 5-minute poll beats social media, not them.

### 3.5 What one night can and cannot show

- One session is a sample of one. A lucky high-variance bet produces the same screenshot as a real edge.
- We only see the post that reports a win. Nights that lost do not get posted.
- No broker statement, trade log or timestamps are given, so the result cannot be checked.
- The post ends by sending readers to a Discord server. That is a reason for caution, not proof of anything.

### 3.6 Where your objection is right

- Nothing above proves the signal is worthless. The insider-purchase research suggests a small real edge may exist.
- The filter in the post (large open-market purchases, no pre-planned trades) is in the same spirit as the "opportunistic" filter that performed best in research.
- The honest position is: **a small, slow edge is plausible and testable; an 8x overnight edge is not supported by anything in the post.**

## 4. How to find out

All of this uses free data. The SEC publishes every Form 4 since 2006 as quarterly downloads, including the 10b5-1 flag from 2023.

| Step | Question it answers | Effort (estimate) |
|---|---|---|
| 1. Base rates | How many Form 4s per day and per hour? What share are purchases over $250K? Is "96% noise" and "19 in a night" realistic? | 0.5 day |
| 2. Event study | If you buy at the next open after each qualifying filing, what is the return above the market after 1, 5, 20 and 60 trading days, after costs? | 2 to 3 days |
| 3. Congress (optional) | Same test, measured from the disclosure date. | 3 to 5 days |
| 4. Forward paper test | Does the live alert bot reproduce the backtest? Alerts and hypothetical fills are logged with timestamps. | 4 to 8 weeks elapsed, little work |
| 5. Small real money | Only if steps 2 and 4 agree. | Open |

Rules to set before looking at results:

- **Split the data.** Choose the filters on 2015 to 2021 and judge them on 2022 to 2026.
- **Define a pass.** For example: average return above market, after costs, is positive and statistically distinguishable from zero in the later period.
- **Watch for missing companies.** Free price data often drops delisted stocks, which makes results look better than they were.

## 5. Who and what can be monitored

Anyone legally required to publish their trades can be monitored, plus anyone trading on a public blockchain.

| Who | What you see | Delay after the trade | How to get it | Difficulty |
|---|---|---|---|---|
| Company insiders (CEOs, other officers, directors, owners of 10%+) | Exact shares, price, date, type of trade | Up to 2 business days | SEC EDGAR feed of Form 4 filings, structured data | Easy |
| House members (and spouses, dependent children) | Stock, buy or sell, date, dollar range | Up to 45 days | Yearly index file from the House Clerk, then one PDF per report | Medium: PDF parsing, some scanned |
| Senators (same family coverage) | Same as the House | Up to 45 days | Senate eFD search site; no bulk download | Hard: terms page each session, reported bot blocking |
| Whales, meaning prediction-market wallets | Every trade, size, price, time | Seconds | Polymarket public API: profit leaderboard and trades per wallet | Easy to medium |
| Whales, meaning big stock investors | Stakes over 5% (Schedule 13D); full holdings of funds over $100M (Form 13F) | 5 business days for 13D; up to 45 days after quarter-end for 13F | SEC EDGAR, same feed as Form 4 | Easy |

Each collector works the same way:

1. **Poll:** check the source on a schedule (every few minutes for SEC and wallets; hourly is enough for Congress).
2. **Deduplicate:** store what has been seen so nothing is alerted twice.
3. **Filter:** keep only what matters, for example open-market purchases over $250K.
4. **Alert:** push the result to your phone through ntfy and record it in a local file.

Limits:

- Congress reports give ranges such as $15,001 to $50,000, with no price.
- "Top 50 profitable wallets" is a choice. A wallet at the top of a leaderboard may have been lucky, and wallet names are pseudonyms.
- Private accounts, and any trade before it is disclosed, cannot be seen.

Suggested build order: SEC insiders, then House, then wallets, with the Senate last.

### House collector: built and checked on 10 December 2026

It sends alerts and stores trades. It does not trade.

- **Source:** the Clerk's yearly index file, then one PDF per periodic transaction report. No key is needed. The index is re-read only when it has changed.
- **Alert rule:** a purchase of a stock, or of options on one, whose range starts at $15,001 or more, in a report filed in the last 7 days. Scanned reports are counted and send nothing.
- **Reading the reports:** of the 509 reports of 2026, 442 were filed electronically and all were read: 4,130 trades, equal in every report to an independent count of rows in the form. The other 67 (13%) are scanned paper and are not read.
- **How often it alerts:** 59 reports in 2026 had a qualifying purchase, about one a week, from 20 members. At $1,001 it would be 183 reports from 42 members; at $50,001, 22 reports from 8 members.
- **How old the information is:** the median purchase was filed 27 days after the trade, and 19% were filed more than 45 days after.
- **Live check:** a first poll against the Clerk's site read the 509 reports and produced 2 alerts for the last 7 days; a second poll fetched nothing. One alert was compared with the report text by hand.

Limits:

- **The index may lag by a day.** It was last changed on 9 December and its newest report was filed on 8 December. That is one observation.
- **Only the format seen in 2026 is known to parse.** Earlier years were not tried.
- **Not tested:** whether House purchases are followed by a rise in the share price.

## 6. APIs, services and tools needed

No paid API or data service is needed. No data source requires an API key. Alpaca, used for paper trading and price history, needs a free key.

| Need | What it is | Cost | Needed from you |
|---|---|---|---|
| SEC EDGAR | Public feed, plain web requests | Free | A name and contact email to send in each request (SEC rule) |
| House Clerk | Public file downloads | Free | Nothing |
| Senate eFD | Public search site | Free | Read the terms page the script will accept for you |
| Polymarket Data API | Public, no key | Free | Nothing |
| ntfy (chosen instead of Discord) | Push notifications, no account | Free, 250 messages a day on the public server | Install the app and subscribe to the topic; keep the topic name private |
| Somewhere to run | Your PC left on, or a small cloud server | Free, or a few dollars a month (not priced) | Choose one |
| Alpaca | Paper trading account and price history (minute prices back to 2016) | Free | Paper API keys in `.env` |

Software, all free and open source:

- Python with a web-request library and the built-in SQLite database.
- A PDF text library for House reports.
- A headless browser, only if the Senate site blocks plain requests.

Not needed: paid alert apps, paid data feeds, an AI model API (optional, for summaries or scanned reports).

### Headless browser: Obscura

You proposed [Obscura](https://github.com/h4ckf0r0day/obscura). I read its README and repository data; I have not run it.

- **What it is:** a headless browser engine written in Rust, Apache-2.0 licence, with a Windows 64-bit build.
- **How it fits:** it exposes the same control interface as Chrome, so the standard Playwright library can drive it.
- **Maturity:** created April 2026, about 39,000 stars, 338 open issues, updated today.
- **Risk:** it is its own engine, not Chrome. Its README says browser feature support varies by build, so the Senate site may or may not render correctly.

Where it is needed:

- **Only the Senate.** SEC, House, Polymarket and ntfy all work with plain web requests.
- **Possibly not even there.** Two open-source Senate scrapers use plain requests; a third reports being blocked. Try plain requests first.

How to use it safely:

- **Keep it swappable.** Drive it through Playwright, so regular Chromium can replace it with a one-line change if a page fails.
- **Go slowly.** Poll the Senate hourly with pauses between requests; the published scrapers wait 1.5 to 2 seconds.
- **Read the terms.** The Senate site makes each visitor accept a statement restricting how the reports may be used. A script that accepts it does so in your name.
- **Stealth mode is a grey area.** Reading public records is fine. Disguising a script to get past bot protection may be against a site's terms. Use it only if plain access fails, and never to raise the request rate.
- **No proxy needed at this volume, probably.** The reported blocking was from cloud server addresses. This is untested from a home connection.

## 7. Trading through Alpaca: fees and costs

Checked on 2026-12-09 against Alpaca's published fee schedule and the paper account.

### What Alpaca charges

| Item | When | Amount |
|---|---|---|
| Commission on US shares | Purchases and sales | $0 for normal retail orders |
| SEC fee | Sales only | $20.60 per $1 million sold |
| FINRA trading activity fee | Sales only | Unresolved: the fee schedule dated 17 November 2026 shows $0 per share; a July 2026 write-up quotes $0.000195 per share |
| Audit trail (CAT) fee | Purchases and sales | $0.000003 per share |

- The day's fees are rounded up to the next cent.
- On a $110 sale this comes to about 1 cent, or about 0.01%.
- Funding a dollar account from pounds carries a conversion fee. I noted 1.5% each way earlier and have not rechecked it. It applies to real money only.
- The trader never spends more than the cash in the account, so no margin interest arises.

### The cost that matters: the gap between bid and ask

A purchase pays the higher (ask) price and a sale receives the lower (bid) price. Gaps measured on 2026-12-09 for the three alerted stocks:

| Stock | Gap, one exchange (real time) | Gap, whole market (15 minutes old) |
|---|---|---|
| BULL | 0.25% | 0.25% |
| DGICA | 0.34% | 0.17% |
| LKFN | 0.69% | 0.42% |

- About half the gap is lost on each side, so roughly 0.1% to 0.35% per side for these stocks.
- The rule replay assumes 0.2% per side. The report accepts `--cost-pct` to change it, including 0.
- This is three stocks at one moment. The paper trader records bid and ask at every purchase, so the assumption can be replaced by measurements.
- **Why it matters (my inference):** the published edge for insider purchases is 0.4% to 0.8% per month. A round trip at 0.2% per side costs 0.4%. A rule that sells within hours has to earn that back within hours.

### Other findings from the paper account

- **Paper fills are optimistic.** A paper order fills at the quoted price without moving it. Real orders in thinly traded stocks may not.
- **Free quotes are patchy.** Real-time quotes on the free plan come from one exchange. For DGICA the gap read 28.72% and then 0.34% twenty seconds later. The trader waits and retries, so some alerts are missed.
- **Some stocks cannot be traded at Alpaca.** Of the 17 purchase filings on day one, 3 (from two companies, CBKM and CWGL) were for stocks traded off-exchange, which Alpaca lists as not tradable and has no prices for. None of the three was large enough to alert.
- **Price history is available.** Minute prices go back to 2016, which allows stop rules to be tested on past filings.
- **The day-trade limit is gone.** Alpaca removed the three-day-trades rule on 4 June 2026, so a stop may sell on the day of purchase.

## 8. Strategy: separating real insider moves from noise

Agreed on 2026-12-09. The aim is to follow insiders who are acting on what they know, and to ignore filings that only look like that.

**Where it stands:** the live bot applies the filter from the post: open-market purchase (code P), $250,000 or more, not a pre-planned (10b5-1) trade, not an amendment. Since the first historical study (section 9) it also drops purchases whose footnotes mention an offering, and purchases whose reported price is more than 30% away from the market price. The scoring in layer 2 is not built: the study did not support it.

### Layer 1: exclude buyers who are not acting on inside knowledge

- Buyers who are only 10% owners, such as funds and parent companies. One of the three alerts on day one (DGICA) was a 10% owner adding 0.1% to its stake.
- Purchases made in the company's own share offering.
- Stocks too thinly traded to buy.

### Layer 2: score what remains, in place of a flat dollar threshold

| Feature | Evidence | Data |
|---|---|---|
| Cluster: several insiders of one company buying within days | 3.80% against 1.95% above benchmark over 21 trading days (Kang, Kim, Wang; working paper, 1986 to 2016) | Stored filings |
| Not a routine buyer (one who buys in the same month every year) | About 0.82% per month against about zero (Cohen, Malloy, Pomorski) | SEC history, to be downloaded |
| Executive rather than director | Executives earn more than directors (Kang, Kim, Wang) | Already stored |
| Purchase large relative to the buyer's existing stake | My hypothesis; no source checked | Already stored |
| Short delay between trade and filing | My hypothesis; no source checked | Already stored |

A flat threshold misses part of this. On day one a director doubled a stake with about $40,000 (WSBK), which did not alert.

### Layer 3: test each feature on history before using it

- **Data:** SEC insider filings since 2006 and Alpaca prices since 2016.
- **Method:** measure the return after the filing date, above the market, for each feature separately.
- **Split:** choose features and weights on the early years and judge them on the later years.
- **Weights:** set from the results. The post's cut-off of 80 out of 100 has no stated basis.

### Layer 4: choose the exit for each signal group

Trailing stop, holding time and entry delay are parameters to be optimised per group, on the same early and late split.

### Known issues

- **The research figures overstate what a follower gets.** They are measured from the trade date. A follower can only buy after the filing, up to two business days later.
- **The edge builds over weeks.** Selling as soon as the price drops may cut it short. The study decides this, not an assumption.
- **Few signals.** About 3 alerts a day on day one. A stricter filter means fewer trades and slower learning, and a higher risk of fitting rules to chance.
- **Cost.** See section 7: a round trip at 0.2% per side uses up 0.4%.

## 9. Historical study: method and first results

Run on 2026-12-09. Decision taken after it: pause the research, fix the live filter, and let the paper trader collect results.

### What the study is for

Everyone in the data is an insider in the legal sense (officer, director or owner of 10% or more) reporting a legal trade. The study does not look for illegal trading. It asks which reported purchases were followed by a rise in the share price, that is, which insiders appear to have bought on better knowledge.

### Data

- **Filings:** the SEC's quarterly insider data sets, 2012 Q1 to 2026 Q3. From 2016 these hold 1,945,386 Form 4 filings, of which 166,210 report an open-market purchase.
- **Prices:** Alpaca daily prices from 2016 for 8,221 tickers. Companies that have since left the market are included (checked for Twitter and Silicon Valley Bank).
- **Base rates per filing day, 2016 to 2026:** 725 Form 4 filings, 61 with a purchase, 12 with a purchase of $250,000 or more (1.7% of all Form 4s). The post's 19 out of 1,027 is in line with this.

### Method

1. Keep purchase filings whose ticker has prices: 147,129.
2. Keep those whose reported price is within 30% of the market close on the trade day: 133,240. This removes preferred shares, typing errors, private deals and tickers later reused by another company.
3. Merge filings into one event per stock and filing day: 99,539.
4. Keep events where the stock opened at $2 or more the next day: 92,341.
5. Buy at the open of the first trading day after the filing day. The data sets give the day of a filing, not the time, so a same-day purchase cannot be tested.
6. Sell at the close 1, 5, 20 and 60 trading days later, counting the purchase day as day 1.
7. Result: the stock's return minus the return of small US companies (the IWM fund) over the same days, before costs. Averages cap each return at the 1st and 99th percentile.
8. Two periods: early (2016 to 2021) and late (2022 onwards).

I recomputed two events by hand from the price tables and they matched.

### Results (return above small companies, %)

| Group | Period | Events | 1 day | 20 days | 60 days |
|---|---|---|---|---|---|
| All purchases | Early | 53,504 | +0.22 | +0.26 | -0.30 |
| All purchases | Late | 38,837 | +0.21 | -0.33 | -1.61 |
| Post's filter ($250K or more, not pre-planned) | Early | 13,193 | +0.42 | +0.84 | +0.58 |
| Post's filter | Late | 10,025 | +0.19 | -0.38 | -1.57 |
| Three or more buyers in 30 days | Early | 16,689 | +0.23 | +0.33 | +0.02 |
| Three or more buyers in 30 days | Late | 10,602 | +0.17 | -0.55 | -1.98 |
| Buyer is only a 10% owner | Early | 7,834 | +0.33 | +0.90 | +0.48 |
| Buyer is only a 10% owner | Late | 6,850 | +0.13 | -0.81 | -2.80 |
| Footnote mentions an offering | Early | 1,066 | +0.28 | -0.37 | -0.51 |
| Footnote mentions an offering | Late | 649 | -0.29 | -2.55 | -8.39 |

- **The post's filter worked in the early period and failed in the late one.**
- **No scoring feature held in both periods.** Clusters, role, routine against opportunistic buyers, size and stake increase all changed sign or showed no useful difference.
- **Offerings were bad in both periods.** This is the one consistent finding, on about 1,700 events.
- **The first day was positive in every year** (+0.11% to +0.41%). It is the only robust gain, and it is smaller than a round trip at 0.2% per side.

### What it means

- Buying the morning after a filing and holding for days or weeks has not paid since 2022.
- Buying within minutes of the filing, which is what the live bot does, was tested afterwards and failed its pass rule (section 10).

### Weaknesses

- **Before costs.** Subtract about 0.4% for a round trip.
- **Bankruptcies flatter the results.** A stock that stopped trading is valued at its last price.
- **No untouched check period.** Both periods were seen at once, without a pass rule written first. The late period is no longer a clean test for anything tuned from here on.
- **Dropped filings not inspected.** Step 2 removed about 14,000 filings; I have not looked at what they were.
- **One benchmark.** Against large companies (SPY) the 20-day figures are +0.03% early and -0.62% late.

### Other differentiators found in published work

The first four were tested on 10 December 2026; see the next heading.

| Differentiator | Source | Testable with the data we have |
|---|---|---|
| Insiders whose earlier purchases were profitable | Cline, Gokkaya, Liu (2017) | Yes |
| Purchase after a fall in the share price, or near the 52-week low | Lasfer, Ye; a UK study of 2000 to 2010 | Yes |
| Chief executive rather than finance chief | Study of 88,868 trades, 2004 to 2012: 0.78% against 0.33% short term | Yes, from the officer title |
| First purchase after a silence of a year or more | InsiderTape, a commercial site; its own table shows under half beat the Russell 2000 | Yes |
| Small companies, few analysts, heavy research spending | Aboody, Lev (2000); Heckmann, Jacobs, Schwarz | No: needs company data |
| Independent directors on the audit committee | Ravina, Sapienza (2009) | No: needs committee data |

Two findings bear on timing:

- **Most of the price reaction comes at the moment of publication.** Rogers, Skinner and Zechman (2017) found that for insider purchases most of the reaction occurred when the filing was posted, and that some paying subscribers received filings seconds before the public. A 5-minute poll buys after that first move. I have not checked whether early delivery to subscribers still happens.
- **A combination of signals worked best over short holding periods.** Heckmann, Jacobs and Schwarz find this for purchases, which agrees with the first-day result above.

Given the result above, each of these would need to hold in both periods before being used.

### Exploratory: four differentiators (run on 10 December 2026)

Same events and method as above. The definitions were fixed before the run:

- **Past record:** the buyer's earlier purchases, one per stock and calendar month, filed 35 or more days before, so their 20-day result was known. "Gained" means two or more with an average above zero.
- **Price fall:** the stock's change over the 60 trading days up to the filing day, and whether it closed within 10% of its lowest close of the last 250 trading days.
- **Title:** chief executive or finance chief, read from the officer title.
- **Silence:** the buyer's previous purchase filing for the same company was more than 365 days before (records from 2012).
- **Holds:** the group's 20-day mean is above zero and above the mean of all other events, in both periods.

20-day return above IWM, %, before costs, for the 21,976 events that pass the live filter. "Others" is the mean of all other events in that period.

| Group | 2016 to 2021 | Others | 2022 to 2026 | Others | Holds |
|---|---|---|---|---|---|
| Finance chief | +1.33 | +0.87 | +1.66 | -0.35 | Yes |
| Chief executive | +0.73 | +0.92 | -0.08 | -0.36 | No |
| Buyer's past purchases gained | +0.72 | +0.98 | +0.08 | -0.59 | No |
| Buyer's past purchases lost | +1.37 | +0.74 | -0.78 | -0.10 | No |
| Stock fell 20% or more in 60 days | +1.01 | +0.85 | -0.50 | -0.23 | No |
| Stock rose in 60 days | +1.22 | +0.66 | -0.09 | -0.42 | No |
| Within 10% of the 250-day low | +0.03 | +1.09 | -0.11 | -0.37 | No |
| First purchase after a year's silence | +0.76 | +0.90 | +0.85 | -0.52 | No |

- **Finance chief is the only group that held,** on 309 and 251 events (t 2.0 and 2.2). The 2022 to 2026 median is +0.08%, so a few large gains carry the mean, and 2024 was negative.
- **The opposite of the published claim.** Chief executives did not beat finance chiefs. Across all 92,341 events, chief executives lost 1.00% in 2022 to 2026 (t -3.4).
- **Buying after a fall did not help.** Across all events, stocks that had fallen 20% or more lost 0.80% in 2022 to 2026 (t -3.4). Stocks that had risen held across all events (+0.68%, +0.24%) but not under the live filter.
- **After a silence is a near miss.** Positive in both periods, 0.14 points below the others in the early one.
- **Past record is inconsistent.** Buyers whose earlier purchases lost did best in the early period and worst in the late one.

Limits:

- **Chance.** About 17 groups were tested on two sets of events; one or two would hold by luck.
- **The late period is not untouched.** Finance chief and after a silence are candidates only. They need filings after 30 September 2026, or paper results, to confirm.
- **Titles are per event.** An event counts as "finance chief" if any buyer that day held the title, even when a larger buyer did not.

## 10. Within-minutes study: pass rule

Agreed on 9 December 2026, before any within-minutes result was computed. The rule is not to be changed once results are seen.

### The question

Does buying within minutes of a filing, as the live bot does, pay after costs?

### The test

- **Filings:** since 2016, passing the live filter on their own: $250,000 or more, not pre-planned, no offering mention, reported price within 30% of the market, stock at $2 or more.
- **Time of filing:** accepted by the SEC on a trading day between 09:30 and 15:30 Eastern. The earliest such filing per stock per day.
- **Buy:** at the open of the first minute that starts 5 or more minutes after acceptance. The bot polls every 5 minutes.
- **Sell:** at the close of session 5; the purchase day is session 1. This is the paper trader's time limit.
- **Measure:** the stock's return minus the return of small companies (IWM) over the same minutes, minus 0.4% for the round trip. Means cap each return at the 1st and 99th percentile.

### Pass or fail

- **Pass:** the 2022 to 2026 mean is above zero with a t-statistic of 2 or more, taken from monthly means, and the 2016 to 2021 mean is also above zero.
- **Fail:** anything else.

### Reported but not part of the rule

These are exploratory. They cannot turn a fail into a pass.

- Selling at the close of the purchase day.
- Buying 1 minute after acceptance.
- Trailing stops of 3%, 5% and 8% against holding.
- Filings accepted outside market hours.

### Known limits before the results

- **The late period is not untouched.** The daily study in section 9 already showed 2022 to 2026 for next-morning purchases.
- **Few filings qualify.** Of the first 16,453 filing times fetched (2016 to May 2021), 18.2% fall between 09:30 and 15:30 Eastern and 73.3% come at 16:00 or later.
- **Prices are trades, not quotes.** Minute prices show what traded, not the ask the bot would have paid. The 0.4% stands in for that gap and is an assumption.

### Data used

- **Filing times:** the acceptance time in each filing's header on EDGAR, for 32,990 filings; 102 have no file there.
- **Minute prices:** Alpaca, regular hours only, adjusted like the daily prices. Day-end minute prices are within 1% of the daily close on 98.5% of days checked.
- **Filings after the checks of the rule:** 20,516. Of these 3,613 (17.6%) were accepted between 09:30 and 15:30 Eastern, 1,486 (7.2%) before the open and 15,417 (75.1%) later.
- **Bought:** 3,611 of the 3,613. For 3.1% the first trade came more than 30 minutes after the 5-minute mark.

### Result: fail (run on 10 December 2026)

Return above small companies (IWM), %, after 0.4% costs.

| Period | Filings | Mean | Median | % positive | t |
|---|---|---|---|---|---|
| 2016 to 2021 | 2,180 | +0.53 | +0.01 | 50.2 | 3.7 |
| 2022 to 2026 | 1,431 | +0.03 | -0.18 | 47.7 | 0.1 |

- **The rule is not met.** The 2022 to 2026 mean is not distinguishable from zero.
- **Checked by hand.** Two filings recomputed from fresh price requests match the study.

### Exploratory results

These cannot change the verdict. Mean return above IWM, %, after 0.4% costs.

| Variant | 2016 to 2021 | 2022 to 2026 |
|---|---|---|
| Sell at the close of the purchase day | -0.18 | -0.31 |
| Buy 1 minute after acceptance | +0.66 | +0.09 |
| 3% trailing stop | -0.09 | -0.23 |
| 5% trailing stop (the paper trader's setting) | +0.04 | -0.09 |
| 8% trailing stop | +0.22 | -0.02 |
| Accepted outside the window, bought at the next open | +0.51 | -0.06 |

- **Trailing stops did worse than holding in both periods.** The 3%, 5% and 8% stops sold 64%, 42% and 24% of positions. The tighter the stop, the worse the result.
- **Speed adds little.** Buying after 1 minute instead of 5 adds about 0.1 points.
- **A minority of large gains carries the mean.** The median is at or below zero in every row of 2022 to 2026.
- **Costs decide the outcome.** For 2022 to 2026 the mean is +0.43% before costs (t 2.4) and +0.23% at 0.2% for the round trip (t 1.2).

### Exploratory: the "elevator" exit

The idea: ride a rising price and sell when it drops from its high, but only at a profit; a hard stop limits losses. More and shorter trades would then compound faster. The settings were fixed before the run.

- **File defaults:** hard stop 2% below the purchase price; sell 1.5% below the high since purchase if that sale is 0.5% or more above the purchase price; otherwise the close of session 5.
- **Scaled to the stock:** the same with 2, 0.5 and 0.25 times the stock's typical daily move (average absolute daily change over the 20 trading days before). This stands in for ATR; the daily data has no highs and lows.

Return above IWM, %, after 0.4% costs, same filings.

| Exit | 2016 to 2021 | 2022 to 2026 | Median 2022 to 2026 | Sessions held |
|---|---|---|---|---|
| Hold to the close of session 5 | +0.53 | +0.03 | -0.18 | 5 |
| Elevator, file defaults | -0.12 | -0.26 | -0.34 | 2.9 |
| Elevator, scaled to the stock | -0.02 | -0.07 | +0.01 | 2.3 |

- **Neither version beat holding after costs.** With the file defaults the hard stop sold 34% of positions: fixed levels of 1.5% and 2% are inside the normal noise of these stocks.
- **The scaled version earns more per session before costs.** For 2022 to 2026 it made +0.33% in 2.3 sessions against +0.43% in 5 for holding. Each extra trade pays the cost again, which reverses the order.
- **Break-even cost.** By rough arithmetic on these averages, the scaled version beats holding per session only if a round trip costs under about 0.25%.
- **Limits.** None of the 2022 to 2026 figures is distinguishable from zero. Sessions held is an average over both periods. 45 early filings lacked the price history to scale.

### Exploratory: the measured gap between bid and ask (run on 10 December 2026)

The rule assumed 0.4% for a round trip. Alpaca serves past full-market quotes, so the gap was measured for the filings the study bought. The choices were fixed before any gap was seen:

- **Purchase:** the last usable quote at or before the start of the purchase minute. **Sale:** the last usable quote at or before the close of session 5.
- **Usable:** both sides present and the bid not above the ask. 3,607 of the 3,611 filings have one on both sides.
- **Cost of a round trip:** half the gap at the purchase plus half the gap at the sale, in % of the midpoint.

| Period | Median gap at purchase | Median round trip | Mean round trip | Gap at purchase above 1% |
|---|---|---|---|---|
| 2016 to 2021 | 0.20% | 0.18% | 0.50% | 9.2% of filings |
| 2022 to 2026 | 0.24% | 0.22% | 0.38% | 10.5% of filings |

Return above IWM, %, held to the close of session 5, same 3,607 filings.

| Cost taken off | 2016 to 2021 | 2022 to 2026 | t, 2022 to 2026 |
|---|---|---|---|
| Flat 0.4% (the rule) | +0.53 | +0.04 | 0.2 |
| Each filing's own cost | +0.54 | +0.06 | 0.1 |
| Own cost, purchase half only | +0.68 | +0.20 | 1.0 |

- **The assumption was about right on average.** Measuring the cost does not change the picture: the 2022 to 2026 result stays indistinguishable from zero.
- **The typical stock costs half the average.** About 1 filing in 10 has a gap above 1% at the purchase, and those pull the mean up.
- **The purchase half only** is shown because the study sells at the closing auction, where there is no gap to pay.

The paper trader does not buy while the gap is above 1%, a limit set on 9 December before this data. The same results split at that limit, each filing's own cost taken off; no other threshold was tried:

| Gap at the purchase | Filings | 2016 to 2021 | 2022 to 2026 | t, 2022 to 2026 |
|---|---|---|---|---|
| 1% or less | 3,256 | +0.59 | +0.20 | 0.7 |
| Above 1% | 351 | -0.41 | -1.31 | -2.6 |

- **Wide-gap stocks lost after their real cost in both periods.** At a flat 0.4% they looked like the best group of 2016 to 2021 (+1.85%); the flat cost hid what they cost to trade.
- **The limit helps but does not rescue the signal.** Under it, 2022 to 2026 is +0.20% with a median of +0.01%.

Limits:

- **A quote is a snapshot.** The gap a moment later can differ, and the size on offer was not checked.
- **The sale quote may overstate the cost.** Some are stamped exactly at the close.
- **The trader waits rather than skips.** It keeps trying for 30 minutes while the gap is wide, so its purchases are not exactly the "1% or less" group.
- **Exploratory.** The rule fixed 0.4% in advance, and its verdict stands.

### What follows

- The cost actually paid on the paper account replaces the assumed 0.4%.
- Nothing found in this data may be re-tuned and called a pass. A new filter needs later filings or paper results to confirm it.

## 11. After-hours study: pass rule

Agreed on 10 December 2026, before any after-hours price was downloaded or any result computed. The rule is not to be changed once results are seen.

### The question

Three in four qualifying filings arrive after the close. Does buying them the same evening, in after-hours trading, pay after costs?

### The test

- **Filings:** the same checks as section 10. The $2 check uses that day's close.
- **Time of filing:** accepted by the SEC between 16:00 and 19:30 Eastern on a trading day with a full session. The earliest such filing per stock per day.
- **Buy:** at the open of the first after-hours minute that starts 5 or more minutes after acceptance and before 20:00 Eastern that evening. A stock with no such trade is not bought, and those are counted.
- **Sell:** at the close of session 5; the next trading day is session 1.
- **Measure:** the stock's return minus the return of small companies (IWM) from the minute of purchase to the same close, minus 0.7% for the round trip: 0.5% for the evening purchase and 0.2% for the sale. Means cap each return at the 1st and 99th percentile.

### Pass or fail

- **Pass:** the 2022 to 2026 mean is above zero with a t-statistic of 2 or more, taken from monthly means, and the 2016 to 2021 mean is also above zero.
- **Fail:** anything else.

### Reported but not part of the rule

These are exploratory. They cannot turn a fail into a pass.

- The same filings bought at the next open, at 0.4% for the round trip.
- The result at other cost levels.

### Known limits before the results

- **The 0.7% is a guess.** After-hours bid-ask gaps are wider than in the day and none has been measured here.
- **Only stocks that traded that evening can be tested.** That favours the more liquid ones, so the result does not describe all evening filings.
- **Prices are trades, not quotes,** and an after-hours trade can be a few shares.
- **The late period is not untouched.** Section 10 already showed these filings bought at the next open.
- **The evening filing is not always the first news.** A stock can have had another filing earlier the same day.
- **The paper trader cannot do this today.** It buys in regular hours only.

### Data used

- **Filings after the checks of the rule:** 12,743 accepted between 16:00 and 19:30 Eastern on a full trading day.
- **Prices:** Alpaca minute prices from the close to 20:00 Eastern, for the stock and for IWM.
- **Bought:** 6,326 of the 12,743 (49.6%) had an after-hours trade 5 or more minutes after acceptance: 2,773 of 7,147 (39%) in 2016 to 2021 and 3,553 of 5,596 (63%) in 2022 to 2026. The median wait from acceptance to the purchase was 11 minutes.

### Result: fail (run on 10 December 2026)

Return above small companies (IWM), %, after 0.7% costs.

| Period | Filings | Mean | Median | % positive | t |
|---|---|---|---|---|---|
| 2016 to 2021 | 2,773 | +0.55 | -0.05 | 49.6 | 4.0 |
| 2022 to 2026 | 3,553 | +0.01 | -0.57 | 45.6 | -0.8 |

- **The rule is not met.** The 2022 to 2026 mean is not distinguishable from zero. Its t-statistic is negative because it is taken from monthly means, whose average is below zero.
- **Checked by hand.** Two filings recomputed from fresh price requests match the study.

### Exploratory results

These cannot change the verdict. Mean return above IWM, %.

| Variant | 2016 to 2021 | 2022 to 2026 |
|---|---|---|
| Bought that evening, before costs | +1.25 | +0.71 |
| Bought that evening, 0.4% costs | +0.85 | +0.31 |
| Bought that evening, 1.0% costs | +0.25 | -0.29 |
| The same filings bought at the next open, 0.4% costs | +0.53 | -0.06 |
| Filings with no evening trade, bought at the next open, 0.4% costs | +0.27 | -0.31 |
| All evening filings bought at the next open, 0.4% costs | +0.37 | -0.17 |

- **Buying the same evening beat waiting for the open by about 0.4 points before costs** in 2022 to 2026: +0.71% (t 3.2) against +0.34% for the same filings.
- **The assumed extra cost takes most of that.** After costs the evening purchase made +0.01% and the next open -0.06%.
- **Costs decide the outcome.** At 0.4% the 2022 to 2026 mean is +0.31% (t 0.9); at 1.0% it is -0.29% (t -2.5). The real after-hours gap has not been measured.
- **Filings with no evening trade did worse.** The less liquid stocks are not a hidden opportunity.
- **The two periods are not alike.** Far more filings had an evening trade in the later years, so the early sample leans more towards liquid stocks.

## 12. Barred-window study: pass rule

Agreed on 10 December 2026, before any earnings date was downloaded or any result computed. The rule is not to be changed once results are seen.

### The question

Most companies bar insiders from trading from around the end of each quarter until shortly after the results are published. Assume insiders are not honest: a purchase made inside that window, or reported after the legal deadline, may be someone acting on what they know. Do those purchases do better?

### Definitions

Both are known when the Form 4 arrives, so a live filter could use them.

- **Barred window:** from 14 days before a quarter's end until that quarter's earnings release, both days included.
  - **Quarter ends:** the period dates of the company's 10-Q and 10-K filings.
  - **Earnings release:** the first 8-K with item 2.02 after the quarter's end, or the 10-Q or 10-K filing date if that comes first or no such 8-K exists.
  - **Inside:** any purchase date in the filing (first to last) falls inside a window. A purchase made before the release came out is inside, even if the Form 4 arrives after it.
  - **Unknown:** the company has no 10-Q or 10-K quarter end within 120 days before and after the purchase, for example foreign companies.
- **Late filing:** the Form 4 is filed more than 2 business days after the earliest purchase in it. Business days skip weekends and US federal holidays.
- **Events:** as in section 9, filings of the same stock on the same day form one event. An event is inside if any of its filings is inside, and late if any is late. It is unknown only if all of its filings are unknown.

### The test

- **Events:** the daily study of section 9, without those marked as pre-planned.
- **Measure:** the 20-day return above small companies (IWM), bought at the open after the filing day, minus 0.4% for the round trip. Means cap each return at the 1st and 99th percentile; t comes from monthly means.

### Pass or fail

- **Barred-window test, pass:** in both periods (2016 to 2021 and 2022 to 2026), purchases inside the window average above zero after costs, with a t-statistic of 2 or more, and beat purchases outside it (unknown left out) by 0.5 points or more.
- **Late-filing test, pass:** the same three conditions, for late filings against filings made on time.
- **Fail:** anything else. Each test is judged on its own.

### Reported but not part of the rule

These are exploratory. They cannot turn a fail into a pass.

- The same split under the live filter ($250K or more, no offering mention), and the 60-day return.
- Filings after 30 September 2026, the only data not looked at before. There will be few.
- **Amended Form 4s:** whether the buyer filed a 4/A before.
- **News after the purchase:** how often an 8-K reporting a material agreement (item 1.01), an acquisition or sale (item 2.01) or a change of officers (item 5.02) follows within 30 days, against the company's usual rate. This is for understanding only: the news is not known when we buy.
- **Late House reports:** the share filed more than 45 days after the trade. A count only; House returns are not tested.

### Known limits before the results

- **Company policies differ.** The 14 days and the release date are a common pattern, not each company's rule.
- **Pre-planned purchases have only been marked since April 2023.** Before then, some plan purchases are among the others. They are rare (1,578 of 234,525 filings).
- **The gain may come before we can buy.** If the results come out between the purchase and the Form 4, part of the move has happened. Measuring from the filing accounts for this.
- **Dates on Form 4s contain errors.** A wrong purchase date can make a filing look late or move it into or out of a window.
- **The late period is not untouched.** Sections 9 to 11 have used these filings.

### Data used

- **Earnings dates:** the SEC's bulk file of company filing lists, downloaded on 10 December 2026. 897,945 8-K, 10-Q and 10-K filings since 2015 for 7,434 of the 8,039 companies with a purchase filing since December 2015.
- **Events:** 91,320 daily-study events from 2016 to September 2026, without those marked as pre-planned.
  - **Inside:** 13,552 in 2016 to 2021 and 8,488 in 2022 to 2026.
  - **Outside:** 35,152 and 24,319.
  - **Unknown:** 4,800 and 5,009.
- **Cleaning:** purchase dates before 2000 are Form 4 typos (such as year 0024). They count as unknown for the window and are not called late.
- **Checked by hand:** three events inside a window (CMPO, GPMT, AGR), with their quarter ends and releases, match the company's filings.

### Result: fail on both tests (run on 10 December 2026)

Return above small companies (IWM) over 20 trading days, %, after 0.4% costs.

| Test | Period | Events | Mean | Median | t | Other group | Lead |
|---|---|---|---|---|---|---|---|
| Inside the window, against outside | 2016 to 2021 | 13,552 | -0.34 | -1.20 | -1.5 | -0.01 | -0.33 |
| | 2022 to 2026 | 8,488 | -1.84 | -2.26 | -4.6 | -0.42 | -1.42 |
| Late filing, against on time | 2016 to 2021 | 3,592 | -0.30 | -1.00 | -1.1 | -0.12 | -0.18 |
| | 2022 to 2026 | 2,344 | -1.51 | -1.41 | -4.2 | -0.70 | -0.81 |

- **Neither rule is met.** Both groups did worse than the rest in both periods, the opposite of the idea.
- **Most insiders respect the window.** Windows cover about 60% of calendar days, but only 27% of purchases fall inside one: 19% to 26% for officers and directors, and 54% to 56% for 10% owners, who are often not bound by a company's policy.

### Exploratory results

These cannot change the verdicts. Mean 20-day return above IWM after 0.4% costs, %.

| Variant | 2016 to 2021 | 2022 to 2026 |
|---|---|---|
| Live filter, inside the window (against outside) | +0.45 (+0.58) | -2.28 (-0.31) |
| Live filter, late (against on time) | +0.00 (+0.51) | -2.96 (-0.59) |
| Officers, inside the window (against outside) | -0.56 (-0.04) | -1.81 (-0.57) |
| Directors, inside the window (against outside) | -0.51 (-0.13) | -1.56 (-0.19) |
| Buyer filed a Form 4/A before (against not) | -0.07 (-0.19) | -0.55 (-0.95) |
| Inside the window and late (against all others) | -0.76 (-0.12) | -2.23 (-0.71) |

- **Purchases inside the window did worse in every role.** Most were made 22 or more days before the results; only 6% were reported after the results came out.
- **No sign of buying ahead of news.** Purchases inside the window were followed within 30 days by an 8-K reporting a material agreement in 14.1% of cases (the companies' usual rate was 14.2%), an acquisition or sale in 2.0% (2.1%) and a change of officers in 16.7% (16.1%).
- **Late House reports:** 333 of 1,985 purchase lines (17%) in 17 of 315 reports were filed more than 45 days after the trade. The median was 26 days.
- **No untouched filings yet.** The SEC data set ends on 30 September 2026.

### What follows

- **Insiders who buy when they are expected not to do not profit from it** in these data.
- **"Inside the window" and "late filing" are candidates for excluding purchases, found after the fact.** They need filings after 30 September 2026 or paper results before any use. Even outside the window, the 2022 to 2026 mean stays below zero.
- **Both are inputs for the combined model,** which needs its own pass rule.

## 13. Combined model: pass rule

Agreed on 10 December 2026, before any new input was built or any model trained. The rule is not to be changed once results are seen.

### The question

No single variable has held in 2022 to 2026. Does a model that combines every variable, including signs of noise, select purchases that pay after costs?

### Events and target

- **Events:** the daily study of section 9 (one per stock and filing day), 2016 to September 2026, without those marked as pre-planned.
- **Target:** the 20-day return above small companies (IWM), bought at the open after the filing day, capped at the 1st and 99th percentile.
- **Known at the time:** every input uses only what was public by the end of the filing day, because the purchase is at the next open.

### Inputs

From earlier studies, as defined there:

- Purchase value (log), insiders buying within 30 days, number of filings that day, role, title, trader type, increase in stake, days from trade to filing, offering mentioned.
- Buyer's earlier record and its count, buyer's last purchase of this stock, 60-day change, within 10% of the 250-day low.
- Inside the barred window, late filing, buyer filed a Form 4/A before (section 12).

New noise signs. For an event with several filings, the flags are true if any filing has them, and counts take the largest value.

1. **New insider:** an owner filed a Form 3 for this company within the 180 days up to and including the filing day.
2. **Buyer also sells:** an owner reported an open-market sale (code S) of this company in a Form 4 filed within the 365 days up to and including the filing day.
3. **Other insiders selling:** the number of other owners who reported an open-market sale of this company in a Form 4 filed within the 90 days up to and including the filing day.
4. **Same-price group:** another owner's purchase filing for the same company has the same first purchase date and an average price within 0.1%.
5. **Price behaviour:** the standard deviation of daily returns over the 60 trading days to the filing day, the change over the last 5 trading days, and the log of the quoted close on the filing day.
6. **Recent results:** days from the last earnings release (as defined in section 12) on or before the filing day, and the stock's change from the close before that release to the filing day's close.
7. **News before the purchase:** an 8-K with item 5.02 (change of officers), and separately one with item 1.01 (material agreement), filed within the 30 days up to and including the filing day.
8. **Industry:** the first two digits of the company's SIC code in the SEC's filing list (today's value, not the historical one).
9. **Market value:** the quoted close on the filing day times the latest shares outstanding filed on or before the filing day (cover-page shares, or else balance-sheet shares, from the SEC's financial data), as a log. Also the purchase value as a share of market value.
10. **Trading volume:** the average daily traded value (volume times average price) over the 20 trading days to the filing day, as a log. Also the purchase value as a share of it.

A missing input stays missing; the model handles gaps itself.

### Model

- **Method:** gradient-boosted trees (scikit-learn's histogram version), with fixed settings: depth 3, learning rate 0.05, at least 200 events per leaf, L2 penalty 1.0, up to 300 rounds, random seed 0. Industry is a category; everything else is a number or a flag.
- **Training:** filings from 2016 to 30 November 2021, so no 20-day return reaches into the test years. The number of rounds (up to 300) is the one with the lowest squared error on 2021 filings to 30 November when trained on filings from 2016 to 30 November 2020; the final model is then trained on 2016 to November 2021 with that number.
- **Buying rule:** buy when the model's score is at or above the 90th percentile of its scores on the training events. The cut-off is fixed before the test.

### Pass or fail

Judged once, on filings from 2022 to September 2026, after 0.4% costs:

- **Pass:** the selected purchases average above zero with a t-statistic of 2 or more (from monthly means), beat the post's filter ($250K or more, not pre-planned) by 0.5 points or more, and number at least 300.
- **Fail:** anything else.

### Reported but not part of the rule

These are exploratory. They cannot turn a fail into a pass.

- Retraining each year on all earlier years and testing on the next year.
- Which inputs mattered most (permutation importance on the test years).
- The 5-day return, and the model's selections under the live filter.

### Known limits before the results

- **The test years are not clean.** The choice of inputs was shaped by results seen in 2022 to 2026. A pass would still need filings after 30 September 2026 or paper results.
- **A model can fit noise.** The fixed settings, the 200-event leaves and the single test are the guard.
- **The cost is a flat 0.4%.** Measured quotes exist for only 3,611 filings.
- **Industry is today's value.** A company that changed industry is placed in its current one.
- **Share counts and volumes can contain errors,** such as share counts reported in thousands.

### Data used

- **Events:** 52,308 for training (2016 to November 2021) and 37,816 for the test (2022 to September 2026).
- **New data, downloaded on 10 December 2026:**
  - Form 3 filings and open-market sales: 259,934 and 660,554 owner rows from the SEC quarterly files.
  - Share counts: 676,754, for 6,769 of 8,039 companies, from the SEC's bulk financial data.
  - Industry codes: for 7,128 companies.
  - Daily volume: 7,326 stocks from Alpaca.
- **Coverage, checked before training without looking at returns:**
  - Market value is known for 82% of events, industry for 88%, and traded value for 98%.
  - Median market value about $360 million; median traded value about $2.2 million a day.
- **Details fixed before any result:** "within N days" includes the filing day, the L2 penalty and seed are fixed, and the best number of rounds is the lowest squared error. Two runs stopped with errors before any output.

### Result: fail (run on 10 December 2026)

Return above small companies (IWM) over 20 trading days, %, after 0.4% costs, 2022 to September 2026.

| Group | Events | Mean | Median | % positive | t |
|---|---|---|---|---|---|
| Selected by the model | 18,293 | -1.25 | -1.96 | 43.1 | -5.0 |
| Post's filter ($250K or more) | 10,025 | -0.78 | -0.98 | 45.0 | -3.0 |
| All test events | 37,816 | -0.75 | -0.99 | 45.1 | -3.9 |

- **The rule is not met.** The selection averaged below zero and trailed the post's filter by 0.46 points.
- **The model found nothing that carried forward.** On 2021, the squared error was lowest after one round (142.6) and rose with every round after it (148.1 at 300). What it learned from 2016 to 2020 did not hold in 2021.
- **A flaw in the rule.** One round gives only 8 distinct scores, so ties at the cut-off selected 48% of test events instead of 10%. The 300-round check below shows that this does not change the verdict.

### Exploratory results

These cannot change the verdict.

- **The full 300-round model fails too.** Its top tenth of scores averaged -1.77% (t -3.3). Its scores have almost no correlation with the test returns (-0.005). Both the top and bottom tenths did worst; the middle tenths were near zero.
- **The single-round tree split on industry, the move since the last results, and the 60-day change.**
- **Walk-forward:** retrained each year, the model's selections averaged +0.36%, +0.48% and +1.74% in 2018 to 2020, then -1.44%, -1.24%, -0.80%, -1.38%, -0.29% and -0.49% in 2021 to 2026.
- **Under the live filter:** the selections averaged -0.72% against -0.70% for all live-filter events.

### What follows

- **No combination of the 33 inputs, learned on 2016 to 2021, picks purchases that pay in 2022 to 2026.**
- **A reinforcement-learning agent trained on the same returns would learn noise,** so none was built.
- **The paper trader and filings after 30 September 2026** remain the only clean evidence for the candidate filters.

## 14. House purchases study: pass rule and result

The rule was agreed on 10 December 2026, before any report was downloaded or any return computed. It is not to be changed once results are seen.

### The question

Do House members' stock purchases rise after the report is public, enough to pay for copying them?

### The test

- **Reports:** electronic transaction reports filed from 2016 to October 2026. Scanned reports hold no text and are left out.
- **Trades:** purchases of a stock with a ticker whose range starts at $15,001 or more, as in the live House filter. Options are left out, because a put purchase is a bet on a fall.
- **Events:** one per report and stock, bought at the open of the first trading day after the report's filing date.
- **Measure:** the 20-day return above large companies (SPY), minus 0.2% for the round trip. Means cap each return at the 1st and 99th percentile; t comes from monthly means.
- **Pass:** the 2022 to 2026 mean is above zero with a t-statistic of 2 or more, and the 2016 to 2021 mean is also above zero.
- **Fail:** anything else.

### Decided after the download, before any return

- **Older reports give no asset type.** Reports from 2016 and 2017, and part of 2018 to 2022, have no "[ST]" code, and some write it in odd letter case ("[sT]"). A stock is therefore asset type ST in any letter case or, where no type is given, a ticker with no option words (call, put, option) in the description. 44 of 741 qualifying purchases without a code were left out as options.

### Known limits

- **Scanned reports are left out:** 41% of reports in 2016, falling to 13% in 2026. The early years lean towards members who file electronically.
- **About 10% of rows in 2016 to 2020 could not be read** (340 to 550 a year; none from 2021 on).
- **Amounts are ranges,** so each event counts the same.
- **The filing date is a day, not a time.** If a report becomes public late in the day, the next-open purchase is slightly optimistic.

### Data used

- **Reports:** all 5,300 electronic reports from 2016 to October 2026 were downloaded and read, with 49,720 trades.
- **Qualifying stock purchases:** 3,201 rows in 872 reports. That gives 2,705 events, of which 2,489 have prices. 343 House tickers were added to the daily prices.
- **Delay:** the median from trade to filing was 28 days; the 75th percentile 39.
- **Checked by hand:** two events recomputed from fresh price requests (CC 2023, VB 2018) match the study.

### Result: fail (run on 10 December 2026)

Return above large companies (SPY) over 20 trading days, %, after 0.2% costs.

| Period | Events | Mean | Median | % positive | t |
|---|---|---|---|---|---|
| 2016 to 2021 | 1,375 | -0.72 | -0.72 | 43.7 | -2.2 |
| 2022 to 2026 | 1,114 | +0.01 | -0.48 | 47.3 | 0.0 |

- **The rule is not met.** The 2022 to 2026 mean is indistinguishable from zero, and the 2016 to 2021 mean is negative.

### Exploratory results

These cannot change the verdict. Mean return above SPY after 0.2% costs, %.

| Variant | 2016 to 2021 | 2022 to 2026 |
|---|---|---|
| Bought the day after the trade (not possible in practice) | -0.30 | -0.61 |
| Above small companies (IWM) instead | -0.55 | +0.14 |
| At 0.4% costs | -0.92 | -0.19 |
| $15,001 to $50,000 | -0.76 | -0.33 |
| $50,001 to $100,000 | -0.38 | +1.53 (152 events, t 1.7) |
| $100,001 to $250,000 | -1.17 | -0.67 |
| $250,001 or more | +0.01 | +2.53 (42 events, t 1.0) |
| Report filed after 45 days | -0.76 | +0.06 |
| Member's earlier events gained | -0.54 | +0.01 |

- **Members show no edge even at the trade itself.** Purchases bought the day after the trade did no better, so the reporting delay is not what removes the gain.
- **The larger amounts were positive in 2022 to 2026 only,** on small samples. They are candidates at most.
- **Call options:** 71 rows in 26 events, too few to judge.

### What follows

- **Copying House purchases does not pay** in these data, whether bought on the report or, hypothetically, on the trade.
- **The House alerts are information, not a buy signal.**

## 15. What I verified and what I did not

Verified today from the sources below:

- EDGAR hours and the Form 4 two-business-day deadline.
- The 45-day Congress deadline and range-only amounts.
- The research figures in section 3.1, and the cluster and executive figures in section 8 (from the working paper itself).
- The free SEC insider data sets (2006 to 2026 Q3).
- The 13D and 13F deadlines.
- That the Polymarket Data API is public, needs no key, and offers a leaderboard and trades per wallet (from its documentation).
- Alpaca's $0 commission and pass-through fees (fee schedule), and the end of the day-trade rule (Alpaca and FINRA notices).
- On the paper account: minute price history back to 2016, the bid-ask gaps in section 7, and two paper purchases with trailing stops.

Checked from third-party write-ups and open-source code only, not by running anything:

- The House Clerk index file and report PDF addresses.
- The Senate eFD session steps and the reports of bot blocking.

Not verified:

- That "Polygon" in the post means prediction-market wallets. This is my reading.
- The exact wording of the Senate terms page.
- Whether Obscura renders the Senate site.
- Form 4 volume per hour.
- Whether the FINRA trading activity fee is currently zero.
- The 1.5% currency conversion fee.
- Whether Alpaca's price history includes every delisted company (two that I checked are there).
- The differentiators in section 9: taken from abstracts and search summaries, not from reading each paper in full.
- Cloud server prices.

## 16. Sources

- [SEC: EDGAR hours and filing dates](https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing)
- [17 CFR 240.16a-3: Form 4 deadline](https://www.ecfr.gov/current/title-17/section-240.16a-3)
- [SEC: Insider Transactions Data Sets](https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets)
- [SEC: EDGAR application programming interfaces (company filing lists)](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- [SEC: Form 8-K and its items](https://www.sec.gov/files/form8-k.pdf)
- [Jeng, Metrick, Zeckhauser: returns to insider trading](https://www.nber.org/papers/w6913)
- [Cohen, Malloy, Pomorski: Decoding Inside Information](https://www.nber.org/papers/w16454)
- [Ziobrowski et al.: Senate](https://www.cambridge.org/core/journals/journal-of-financial-and-quantitative-analysis/article/abs/abnormal-returns-from-the-common-stock-investments-of-the-us-senate/A39406479940758D59E09FDCB8EE9BEC)
- [Ziobrowski et al.: House](https://www.cambridge.org/core/journals/business-and-politics/article/abs/abnormal-returns-from-the-common-stock-investments-of-members-of-the-us-house-of-representatives/BC6C6A524BBE96738BB94D37EF0FD1A5)
- [Eggers, Hainmueller: Capitol Losses](https://andy.egge.rs/papers/Eggmueller_CapitolLosses.pdf)
- [NBER w35041: Capital in the Capitol](https://doi.org/10.3386/w35041)
- [House Clerk: financial disclosure portal](https://disclosures-clerk.house.gov/FinancialDisclosure/)
- [Roll Call Track: House and Senate data files](https://rollcalltrack.com/breaking-news/stock-act-data-download-house-clerk-senate-efd)
- [Open-source Senate scraper (plain requests)](https://github.com/neelsomani/senator-filings/blob/master/main.py)
- [Report of Senate bot blocking](https://dev.to/fatihbuilds/i-built-two-apify-actors-that-scrape-us-congress-trading-data-directly-from-government-sources-47m1)
- [Polymarket Data API](https://docs.polymarket.com/api-reference/data-api/overview)
- [17 CFR 240.13d-1: Schedule 13D deadline](https://www.ecfr.gov/current/title-17/section-240.13d-1)
- [SEC: Form 13F FAQ](https://www.sec.gov/rules-regulations/staff-guidance/frequently-asked-questions-about-form-13f)
- [Kang, Kim, Wang: Cluster Trading of Corporate Insiders (working paper, 2018)](https://apjfs.org/file/download/6531?view=1)
- [Cline, Gokkaya, Liu: The Persistence of Opportunistic Insider Trading](https://onlinelibrary.wiley.com/doi/10.1111/fima.12177)
- [Lasfer, Ye: insiders at the 52-week high and low](https://livrepository.liverpool.ac.uk/3176528/11/17852985.pdf)
- [Are CEOs more Informative than CFOs? (conference paper, 2015)](https://efmaefm.org/0EFMAMEETINGS/EFMA%20ANNUAL%20MEETINGS/2015-Amsterdam/papers/EFMA2015_0367_fullpaper.pdf)
- [Informative content of insider purchases: evidence from the financial crisis (UK)](https://doi.org/10.1108/rbf-01-2014-0008)
- [InsiderTape: first insider buy study](https://www.insidertape.com/first-insider-buy-study)
- [Aboody, Lev: Information Asymmetry, R&D, and Insider Gains](https://onlinelibrary.wiley.com/doi/10.1111/0022-1082.00305)
- [Ravina, Sapienza: What Do Independent Directors Know?](https://doi.org/10.1093/rfs/hhp027)
- [Heckmann, Jacobs, Schwarz: synthesizing insider trade signals](https://jfqa.org/wp-content/uploads/2026/08/26810_Synthesizing_insider_trade_signals.pdf)
- [Rogers, Skinner, Zechman: Run EDGAR Run](https://onlinelibrary.wiley.com/doi/10.1111/1475-679X.12167)
- [Obscura repository](https://github.com/h4ckf0r0day/obscura)
- [Alpaca: brokerage fee schedule](https://files.alpaca.markets/disclosures/library/BrokFeeSched.pdf)
- [Alpaca: regulatory fees](https://docs.alpaca.markets/us/docs/regulatory-fees)
- [Alpaca: the intraday margin rule](https://docs.alpaca.markets/us/docs/the-intraday-margin-rule)
- [FINRA Regulatory Notice 26-10](https://www.finra.org/rules-guidance/notices/26-10)
- [Alpaca: orders](https://docs.alpaca.markets/docs/orders-at-alpaca)
