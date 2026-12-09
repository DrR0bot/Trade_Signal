"""Filter rules and alert text."""

from pathlib import Path

import pytest

from trade_signal.alerts.message import format_alert
from trade_signal.collectors.sec_form4 import parse_form4
from trade_signal.scoring.insider_filter import evaluate

PURCHASE_XML = (Path(__file__).parent / "fixtures" / "form4_purchase.xml").read_text(
    encoding="utf-8"
)


def test_large_purchase_alerts_on_filing_total():
    decision = evaluate(parse_form4(PURCHASE_XML))
    assert decision.reason == "alert"
    assert decision.purchase.shares == 19494
    assert decision.purchase.value == pytest.approx(17921 * 20 + 1573 * 19.74)
    assert (decision.purchase.first_date, decision.purchase.last_date) == (
        "2026-10-01",
        "2026-10-02",
    )


def test_below_threshold():
    decision = evaluate(parse_form4(PURCHASE_XML), min_usd=400_000)
    assert decision.reason == "below_threshold"
    assert decision.purchase is not None


@pytest.mark.parametrize(
    "old, new, reason",
    [
        ("<transactionCode>P<", "<transactionCode>S<", "no_purchase"),
        ("<transactionCode>P<", "<transactionCode>A<", "no_purchase"),
        ("<aff10b5One>0<", "<aff10b5One>1<", "plan_10b5_1"),
        ("<documentType>4<", "<documentType>4/A<", "amendment"),
    ],
)
def test_rejections(old, new, reason):
    assert evaluate(parse_form4(PURCHASE_XML.replace(old, new))).reason == reason


def test_purchase_without_any_price_is_rejected():
    xml = PURCHASE_XML.replace("<value>20</value>", "").replace("<value>19.74</value>", "")
    assert evaluate(parse_form4(xml)).reason == "no_price"


def test_alert_is_five_lines_with_size_price_and_link():
    form4 = parse_form4(PURCHASE_XML)
    purchase = evaluate(form4).purchase
    url = "https://www.sec.gov/Archives/edgar/data/65433/x/0001-26-000001-index.htm"
    text = format_alert(form4, purchase, url, "2026-10-05T16:45:10-04:00")
    assert text.splitlines() == [
        "INSIDER BUY: MEXICO FUND INC (MXF)",
        "Who: Saba Capital Management, L.P. (10% owner)",
        "Size: 19,494 shares, $389,471 total",
        "Price: $19.98 average, traded 2026-10-01 to 2026-10-02",
        f"Filing: {url} (accepted 2026-10-05 16:45 ET)",
    ]


def test_purchase_from_the_company_in_an_offering_does_not_alert():
    footnotes = (
        "<footnotes><footnote id=\"F1\">Shares acquired in the Issuer's underwritten "
        "public <b>Offering</b> at the public price.</footnote></footnotes></ownershipDocument>"
    )
    form4 = parse_form4(PURCHASE_XML.replace("</ownershipDocument>", footnotes))
    assert len(form4.footnotes) == 1 and "public Offering at" in form4.footnotes[0]
    decision = evaluate(form4)
    assert decision.reason == "offering" and decision.purchase.shares == 19494
    assert evaluate(form4, min_usd=400_000).reason == "below_threshold"  # size is judged first

    harmless = footnotes.replace("underwritten public <b>Offering</b>", "open market")
    assert evaluate(parse_form4(PURCHASE_XML.replace("</ownershipDocument>", harmless))).reason == "alert"
