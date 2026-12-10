"""Combined model: the pass rule of section 13 of feasibility_evaluation.md.

Usage (from the project root, with the virtual environment active):
    python -m trade_signal.research.insider_activity   (once)
    python -m trade_signal.research.company_shares     (once)
    python -m trade_signal.research.daily_volume       (once)
    python -m trade_signal.research.combined_model

Gradient-boosted trees with fixed settings predict the 20-day return above small companies
(IWM). The number of rounds is chosen on 2021, the model is trained on filings to
30 November 2021, and it buys when its score reaches the 90th percentile of its training
scores. Judged once on 2022 to September 2026, after 0.4% costs: the selected purchases must
average above zero with t >= 2, beat the post's filter by 0.5 points or more, and number 300
or more.
"""

from __future__ import annotations

import sqlite3
import sys

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance

from trade_signal.research import barred_window as bw
from trade_signal.research.event_study import summarise
from trade_signal.research.history import HISTORY_DB
from trade_signal.research.model_features import FEATURES, load_model_events
from trade_signal.scoring.insider_filter import DEFAULT_MIN_USD

SETTINGS = {"max_depth": 3, "learning_rate": 0.05, "min_samples_leaf": 200, "l2_regularization": 1.0, "random_state": 0}
MAX_ROUNDS = 300
TRAIN_FROM, TRAIN_TO = "2016-01-01", "2021-11-30"
CHOOSE_TRAIN_TO, CHOOSE_FROM, CHOOSE_TO = "2020-11-30", "2021-01-01", "2021-11-30"
TEST_FROM, TEST_TO = "2022-01-01", "2026-09-30"
CUTOFF_PERCENTILE = 90
POST_MIN_USD = 250_000
MIN_EVENTS = 300
TARGET = "capped_20"


def new_model(rounds: int) -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(max_iter=rounds, early_stopping=False, categorical_features="from_dtype", **SETTINGS)


def between(events: pd.DataFrame, first: str, last: str) -> pd.Series:
    return (events["filing_date"] >= first) & (events["filing_date"] <= last)


def choose_rounds(events: pd.DataFrame) -> tuple[int, list[float]]:
    """The number of rounds with the lowest squared error on 2021, trained on 2016 to November 2020."""
    train = events[between(events, TRAIN_FROM, CHOOSE_TRAIN_TO)]
    check = events[between(events, CHOOSE_FROM, CHOOSE_TO)]
    model = new_model(MAX_ROUNDS).fit(train[FEATURES], train[TARGET])
    errors = [float(np.mean((check[TARGET].to_numpy() - p) ** 2)) for p in model.staged_predict(check[FEATURES])]
    return int(np.argmin(errors)) + 1, errors


def fit_and_cutoff(train: pd.DataFrame, rounds: int) -> tuple[HistGradientBoostingRegressor, float]:
    model = new_model(rounds).fit(train[FEATURES], train[TARGET])
    return model, float(np.percentile(model.predict(train[FEATURES]), CUTOFF_PERCENTILE))


def verdict(selected: pd.DataFrame, post: pd.DataFrame) -> dict:
    """The rule's conditions on after-cost events."""
    group, base = summarise(selected), summarise(post)
    lead = group["mean_20"] - base["mean_20"]
    conditions = {
        "mean above zero": group["mean_20"] > 0,
        "t of 2 or more": bool(group["t_20"] >= 2),
        "beats the post's filter by 0.5 or more": lead >= 0.5,
        f"{MIN_EVENTS} or more events": group["events"] >= MIN_EVENTS,
    }
    return {"selected": group, "post": base, "lead": lead, "conditions": conditions, "passes": all(conditions.values())}


def print_row(label: str, row: dict) -> None:
    print(f"  {label:<34}{row['events']:>8,}{row['mean_20']:>9.2f}{row['median_20']:>8.2f}{row['win_20']:>7.1f}{row['t_20']:>6.1f}{row['mean_5']:>8.2f}")


def walk_forward(events: pd.DataFrame, rounds: int) -> list[dict]:
    """Retrain each year on all earlier years (filings to 30 November) and test on the next year."""
    rows = []
    for year in range(2018, 2027):
        train = events[between(events, TRAIN_FROM, f"{year - 1}-11-30")]
        test = events[between(events, f"{year}-01-01", f"{year}-12-31")]
        if test.empty:
            continue
        model, cutoff = fit_and_cutoff(train, rounds)
        chosen = test[model.predict(test[FEATURES]) >= cutoff]
        rows.append({"year": year, **summarise(bw.after_costs(chosen)), "all_20": test[TARGET].mean() - bw.COST_PCT})
    return rows


def main() -> int:
    conn = sqlite3.connect(HISTORY_DB)
    events = load_model_events(conn)
    conn.close()
    events = events[between(events, TRAIN_FROM, TEST_TO)].reset_index(drop=True)

    rounds, errors = choose_rounds(events)
    train = events[between(events, TRAIN_FROM, TRAIN_TO)]
    test = events[between(events, TEST_FROM, TEST_TO)].copy()
    model, cutoff = fit_and_cutoff(train, rounds)
    test["score"] = model.predict(test[FEATURES])
    costed = bw.after_costs(test)
    selected = costed[test["score"] >= cutoff]
    post = costed[test["value"] >= POST_MIN_USD]
    result = verdict(selected, post)

    print("Return above small companies (IWM), %, after 0.4% costs.")
    print(f"Events: {len(train):,} for training (2016 to Nov 2021), {len(test):,} for the test (2022 to Sep 2026).")
    print(f"Rounds chosen on 2021: {rounds} (squared error {errors[rounds - 1]:.2f}; at 1 round {errors[0]:.2f}, at {MAX_ROUNDS} {errors[-1]:.2f}).")
    print(f"Cut-off: score of {cutoff:.3f} or more (90th percentile of training scores).")
    print("\n=== Pass rule, 2022 to September 2026 ===")
    print(f"  {'group':<34}{'events':>8}{'mean 20':>9}{'median':>8}{'% up':>7}{'t':>6}{'mean 5':>8}")
    print_row("Selected by the model", result["selected"])
    print_row("Post's filter ($250K or more)", result["post"])
    print_row("All test events", summarise(costed))
    print(f"  Lead over the post's filter: {result['lead']:.2f} points")
    for name, met in result["conditions"].items():
        print(f"    {name}: {'met' if met else 'not met'}")
    print(f"  Result: {'PASS' if result['passes'] else 'FAIL'}")

    print("\n--- Exploratory: cannot change the verdict ---")
    deciles = pd.qcut(test["score"], 10, labels=False, duplicates="drop")
    print("\nTest events by score decile (0 = lowest), after costs:")
    print(f"  {'decile':<8}{'events':>8}{'mean 20':>9}{'median':>8}{'t':>6}")
    for decile in sorted(deciles.unique()):
        row = summarise(costed[deciles == decile])
        print(f"  {decile:<8}{row['events']:>8,}{row['mean_20']:>9.2f}{row['median_20']:>8.2f}{row['t_20']:>6.1f}")

    live = (test["value"] >= DEFAULT_MIN_USD) & (test["mentions_offering"] == 0)
    print(f"\n  {'group':<34}{'events':>8}{'mean 20':>9}{'median':>8}{'% up':>7}{'t':>6}{'mean 5':>8}")
    print_row("Selected, under the live filter", summarise(costed[(test["score"] >= cutoff) & live]))
    print_row("Live filter, all", summarise(costed[live]))

    print("\nWalk-forward: retrained each year, cut-off from its own training scores, after costs:")
    print(f"  {'year':<6}{'selected':>9}{'mean 20':>9}{'median':>8}{'t':>6}{'all events 20':>15}")
    for row in walk_forward(events, rounds):
        print(f"  {row['year']:<6}{row['events']:>9,}{row['mean_20']:>9.2f}{row['median_20']:>8.2f}{row['t_20']:>6.1f}{row['all_20']:>15.2f}")

    importance = permutation_importance(model, test[FEATURES], test[TARGET], n_repeats=3, random_state=0, n_jobs=1)
    order = np.argsort(importance.importances_mean)[::-1]
    print("\nInputs that mattered most on the test years (drop in R-squared when shuffled):")
    for i in order[:12]:
        print(f"  {FEATURES[i]:<26}{importance.importances_mean[i]:>9.4f}")
    r2 = model.score(test[FEATURES], test[TARGET])
    print(f"  Test R-squared of the model: {r2:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
