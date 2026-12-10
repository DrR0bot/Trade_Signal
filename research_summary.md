# Trade Signal: what the research has shown

Written on 10 December 2026. The full method, figures and limits are in `feasibility_evaluation.md` (sections 9 to 14).

Returns are measured above small companies (the IWM fund). "Early" means 2016 to 2021 and "late" means 2022 to 2026.

## What we have learned

1. **The insider-purchase signal was real in 2016 to 2021 and has not paid since 2022.** That holds for every way we bought it: next morning, within minutes, and the same evening. Four tests on insider purchases agreed in advance have failed: within minutes, after hours, the barred window, and a model combining all 33 variables.
2. **Timing adds little.** Buying faster, or the same evening, gains about 0.4 points before costs, and costs take most of it.
3. **Holding beat every exit rule tried.** Trailing stops and both elevator versions did worse. The tighter the stop, the worse the result.
4. **The assumed costs were about right.** The measured round trip averages 0.38% in 2022 to 2026, against the 0.4% assumed. Stocks whose bid and ask were more than 1% apart lost after their real cost.
5. **A few large gains carry the averages.** Medians are at or below zero in almost every row for 2022 to 2026.
6. **Three filters held up:**
   - Offerings mentioned in the footnotes were bad in both periods. They have been excluded from the live filter since 9 December.
   - A gap above 1% between bid and ask at the purchase lost after its real cost in both periods. The paper trader already refuses to buy those.
   - Purchases by finance chiefs held in both periods. This is a candidate only.
7. **Insiders who buy when they are expected not to do not profit.** Purchases inside the barred window before results, and Form 4s filed late, did worse than the rest in both periods. Both are candidates for excluding purchases, found after the fact.
8. **Machine learning does not rescue it.** A model combining every variable, including ten signs of noise, found nothing in 2016 to 2021 that predicts 2022 to 2026. A reinforcement-learning agent would learn from the same returns, so it would learn noise.
9. **House members show no edge to copy.** Their stock purchases did not beat SPY after costs, even if bought the day after the trade rather than after the report.
10. **The 2022 to 2026 period is no longer clean.** It has been looked at many times, so any new filter needs filings after 30 September 2026, or paper results, to confirm it.

## Variables considered in each analysis

### 1. Daily study (buy at the next morning's open; section 9)

| Variable | Groups | Held in both periods? |
|---|---|---|
| Post's filter | $250K or more and not pre-planned, or not | No: +0.84% early, -0.38% late at 20 days |
| Role of buyer | officer, director, 10% owner only, other | No |
| Insiders buying within 30 days | 1, 2, 3 or more | No |
| Trader type | routine, opportunistic, unclassified | No |
| Size of purchase | five bands from under $25K to $1M or more | No |
| Increase in stake | under 1%, 1% to 10%, 10% to 50%, 50% or more | No |
| Days from trade to filing | 0 to 2, 3 to 4, 5 or more | No |
| Offering mentioned in footnotes | yes, no | **Yes: bad in both periods** |
| Holding period | 1, 5, 20, 60 days | Only day 1 was positive every year, and it is below the cost |

### 2. Within-minutes study (pass rule agreed in advance; section 10)

**Result: fail.** After 0.4% costs: +0.53% early, +0.03% late.

| Variable explored | Values tried | Finding |
|---|---|---|
| Delay before buying | 1 and 5 minutes | Buying after 1 minute adds about 0.1 points |
| When to sell | same-day close, close of session 5 | Selling at the same-day close lost in both periods |
| Trailing stop | 3%, 5%, 8% | All worse than holding |
| Elevator exit, fixed | 1.5% drop, 0.5% minimum profit, 2% hard stop | Worse than holding |
| Elevator exit, scaled | 0.5, 0.25 and 2 times the stock's typical daily move over 20 days | Worse after costs; better per session only if a round trip costs under about 0.25% |
| Filing outside market hours | bought at the next open | +0.51% early, -0.06% late |

### 3. After-hours study (pass rule agreed in advance; section 11)

**Result: fail.** After 0.7% costs: +0.55% early, +0.01% late.

| Variable explored | Values tried | Finding |
|---|---|---|
| When to buy | that evening, next open | Buying that evening is better by about 0.4 points before costs |
| Cost assumed | 0%, 0.4%, 0.7%, 1.0% | The late mean is +0.31% at 0.4% and -0.29% at 1.0% |
| Did the stock trade that evening? | yes, no | Stocks with no evening trade did worse |

### 4. Four published differentiators (daily study; section 9)

| Variable | Groups | Held in both periods? |
|---|---|---|
| Buyer's earlier purchases | gained, lost, fewer than 2 known | No |
| Change over the 60 days before | fell 20% or more, fell less, rose | No, under the live filter |
| Near the 250-day low | within 10%, higher | No |
| Title | chief executive, finance chief, other officer, not an officer | **Finance chief only**: +1.33% early, +1.66% late |
| Last purchase of this stock | over a year ago, within a year, first on record | Near miss for "over a year ago" |

### 5. Measured gap between bid and ask (section 10)

| Variable | Values | Finding |
|---|---|---|
| Gap at the purchase and at the sale | measured from historical quotes | Round trip: median about 0.2%, mean 0.38% to 0.50% |
| Cost taken off | flat 0.4%, each filing's own, purchase half only | The late result stays between +0.04% and +0.20% |
| Gap at the purchase | 1% or less, above 1% | Above 1% lost in both periods: -0.41% early, -1.31% late |

### 6. Barred window and late filing (pass rule agreed in advance; section 12)

**Result: fail on both tests, in the opposite direction.** After 0.4% costs, 2022 to 2026: inside the window -1.84% (t -4.6) against -0.42% outside; late filings -1.51% (t -4.2) against -0.70% on time.

| Variable | Groups | Finding |
|---|---|---|
| Purchase inside the barred window | inside, outside, unknown | Inside did worse in both periods and in every role |
| Form 4 filed after the 2-business-day deadline | late, on time | Late did worse in both periods |
| Buyer filed a Form 4/A before | yes, no | Small, mixed difference |
| Role of buyer, inside against outside | officer, director, 10% owner only, other | Officers and directors buy inside only 19% to 26% of the time; 10% owners 54% to 56% |
| Days from the purchase to the results | release day, 1-7, 8-21, 22 or more | Most purchases inside the window come 22 or more days before the results |
| 8-K within 30 days after the purchase | material agreement, acquisition or sale, change of officers | Followed at the companies' usual rates: no sign of buying ahead of news |
| House report filed after the 45-day limit | late, on time | 17% of purchase lines; count only |

### 7. Combined model (pass rule agreed in advance; section 13)

**Result: fail.** After 0.4% costs, 2022 to September 2026: the model's selections -1.25% (t -5.0) against -0.78% for the post's filter. Its error on 2021 was lowest after one round and rose after that, and the full 300-round model's scores had no relation to returns (correlation -0.005).

| Variable | Definition |
|---|---|
| All variables of analyses 1, 4 and 6 | as defined there |
| New insider | buyer filed a Form 3 for this company within 180 days |
| Buyer also sells | buyer reported an open-market sale of this company within 365 days |
| Other insiders selling | number of other owners who sold this company within 90 days |
| Same-price group | another owner bought the same company on the same date at a price within 0.1% |
| Price behaviour | 60-day volatility, 5-day change, price level |
| Recent results | days since the last earnings release, and the move since then |
| News before the purchase | officer change or material agreement in an 8-K within 30 days |
| Industry | first two digits of the SIC code |
| Market value | quoted close times the latest share count, and the purchase as a share of it |
| Trading volume | average daily traded value over 20 days, and the purchase as a share of it |

### 8. House purchases (pass rule agreed in advance; section 14)

**Result: fail.** Bought at the open after the report, 20 days above SPY after 0.2% costs: -0.72% in 2016 to 2021 (t -2.2), +0.01% in 2022 to 2026 (t 0.0).

| Variable | Groups | Finding |
|---|---|---|
| When bought | after the report; the day after the trade (not possible in practice) | No edge either way |
| Benchmark | SPY, IWM | No difference to the verdict |
| Amount (lower end, per event) | $15K-50K, $50K-100K, $100K-250K, $250K or more | $50K or more positive in 2022 to 2026 only, on small samples |
| Report filed after the 45-day limit | late, on time | No difference |
| Member's earlier record | gained, lost, fewer than 2 known | No difference |
| Call options, measured on the stock | | 26 events, too few |

### 9. Analyses that measured counts, not returns

- **Duplicate filings:** 12% of filings report the same purchase as another filing, which gave 2,376 extra alerts in the history. Purchases of the same amount by different insiders, like the two at Douglas Emmett, are separate purchases.
- **House reports:** how often each minimum amount would alert, and the delay: the median purchase is filed 27 days after the trade. No House returns have been tested.

## What has not been considered

- **Company traits:** market value, analyst coverage and sector. These need data we do not have.
- **Insider sales:** only purchases were studied.
- **Combinations of variables:** each was tested on its own. Published work suggests combinations work best over short holding periods.
- **Returns after Senate trades and prediction-market wallets:** both untested.
