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
- **Some stocks barely trade.** Of the 16 purchase filings on day one, 3 (from two companies, CBKM and CWGL) had no trade at all between the filing and 14:46 Eastern: 109 minutes for CBKM and about 40 minutes for CWGL. None of the three was large enough to alert.
- **Price history is available.** Minute prices go back to 2016, which allows stop rules to be tested on past filings.
- **The day-trade limit is gone.** Alpaca removed the three-day-trades rule on 4 June 2026, so a stop may sell on the day of purchase.

## 8. Strategy: separating real insider moves from noise

Agreed on 2026-12-09. The aim is to follow insiders who are acting on what they know, and to ignore filings that only look like that.

**Where it stands:** the live bot applies only the filter from the post: open-market purchase (code P), $250,000 or more, not a pre-planned (10b5-1) trade, not an amendment. Everything below is planned and not yet built. Live alerts stay as they are until the historical study reports.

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

## 9. What I verified and what I did not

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
- Whether Alpaca's price history includes companies that have since been delisted.
- Cloud server prices.

## 10. Sources

- [SEC: EDGAR hours and filing dates](https://www.sec.gov/submit-filings/filer-support-resources/how-do-i-guides/determine-status-my-filing)
- [17 CFR 240.16a-3: Form 4 deadline](https://www.ecfr.gov/current/title-17/section-240.16a-3)
- [SEC: Insider Transactions Data Sets](https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets)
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
- [Obscura repository](https://github.com/h4ckf0r0day/obscura)
- [Alpaca: brokerage fee schedule](https://files.alpaca.markets/disclosures/library/BrokFeeSched.pdf)
- [Alpaca: regulatory fees](https://docs.alpaca.markets/us/docs/regulatory-fees)
- [Alpaca: the intraday margin rule](https://docs.alpaca.markets/us/docs/the-intraday-margin-rule)
- [FINRA Regulatory Notice 26-10](https://www.finra.org/rules-guidance/notices/26-10)
- [Alpaca: orders](https://docs.alpaca.markets/docs/orders-at-alpaca)
