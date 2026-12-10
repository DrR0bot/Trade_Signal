"""Tests for the House purchases study: which trades count, and how they become events."""

import pandas as pd

from trade_signal.research import house_study as hs


def test_stock_definition_handles_old_layouts_and_odd_case():
    assert hs.is_stock("ST", "Apple Inc. (AAPL) [ST]")
    assert hs.is_stock("", "Home Depot, Inc. (HD) [sT] FIlINg sTaTus: New")
    assert hs.is_stock("", "Microsoft Corporation (MSFT) FIlINg STaTuS: New")  # 2016 layout: no code
    assert not hs.is_stock("", "Apple Inc. (AAPL) Call Option, strike $150")
    assert not hs.is_stock("OP", "Apple Inc. (AAPL) [OP]")
    assert not hs.is_stock("", "US Treasury Bill [GS]")


def test_calls_are_options_with_the_word_call():
    assert hs.is_call("OP", "NVIDIA Corporation (NVDA) [OP] DESCRIPTION: Purchased 50 call options")
    assert hs.is_call("", "Apple Inc. (AAPL) Calls expiring 2017")
    assert not hs.is_call("OP", "Tesla, Inc. (TSLA) [OP] DESCRIPTION: Purchased 10 put options")
    assert not hs.is_call("ST", "Callaway Golf (ELY) [ST]")


def trades(*rows) -> pd.DataFrame:
    columns = ["doc_id", "row", "kind", "amount_low", "filing_date", "asset_type", "asset", "ticker", "name", "trade_date"]
    return pd.DataFrame(rows, columns=columns)


def test_qualifying_and_events():
    table = trades(
        ("1", 0, "P", 15_001, "2020-03-01", "ST", "Apple (AAPL) [ST]", "AAPL", "A", "2020-02-10"),
        ("1", 1, "P", 50_001, "2020-03-01", "ST", "Apple (AAPL) [ST]", "AAPL", "A", "2020-02-05"),
        ("1", 2, "P", 1_001, "2020-03-01", "ST", "Intel (INTC) [ST]", "INTC", "A", "2020-02-05"),  # too small
        ("1", 3, "S", 15_001, "2020-03-01", "ST", "Intel (INTC) [ST]", "INTC", "A", "2020-02-05"),  # a sale
        ("2", 0, "P", 15_001, "2015-12-30", "ST", "Intel (INTC) [ST]", "INTC", "B", "2015-12-01"),  # before 2016
        ("3", 0, "P", 15_001, "2021-05-01", "", "Fund (FXN)", "FXN", "C", "2021-04-01"),
        ("3", 1, "P", 15_001, "2021-05-01", "ST", "Bad ticker [ST]", "", "C", "2021-04-01"),  # no ticker
    )
    chosen = hs.qualifying(table)
    assert chosen["symbol"].tolist() == ["AAPL", "AAPL", "FXN"]
    events = hs.to_events(chosen)
    first = events.iloc[0]
    assert (first["doc_id"], first["symbol"], first["amount_low"], first["n_trades"], first["trade_date"]) == ("1", "AAPL", 65_002, 2, "2020-02-05")


def test_record_uses_only_events_known_35_days_before():
    events = pd.DataFrame({
        "name": ["A"] * 4 + ["B"],
        "filing_date": ["2020-01-01", "2020-01-10", "2020-02-20", "2020-02-21", "2020-03-01"],
        "capped_20": [1.0, 2.0, -50.0, 0.0, 5.0],
    })
    assert hs.record_groups(events).tolist() == [
        "fewer than 2 known", "fewer than 2 known",
        "gained",  # 1 and 10 January are 35 or more days before 20 February
        "gained",  # 20 February is too recent to count on the 21st
        "fewer than 2 known",
    ]
