"""Feed and Form 4 parsing."""

from pathlib import Path

import pytest

from trade_signal.collectors.sec_form4 import (
    extract_ownership_xml,
    parse_feed,
    parse_form4,
    submission_url,
)

FIXTURES = Path(__file__).parent / "fixtures"
PURCHASE_XML = (FIXTURES / "form4_purchase.xml").read_text(encoding="utf-8")


def test_feed_keeps_one_entry_per_filing():
    entries = parse_feed((FIXTURES / "feed.xml").read_bytes())
    assert [e.accession for e in entries] == [
        "0002005037-26-000018",
        "0001234567-26-000002",
        "0000833444-26-000126",
    ]


def test_feed_reads_form_time_and_link():
    first, amended, no_category = parse_feed((FIXTURES / "feed.xml").read_bytes())
    assert first.form == "4"
    assert first.accepted_at == "2026-12-09T13:30:25-05:00"
    assert first.index_url.endswith("/0002005037-26-000018-index.htm")
    assert amended.form == "4/A"
    assert no_category.form == "4"  # falls back to the title when category is missing


def test_submission_url():
    index = "https://www.sec.gov/Archives/edgar/data/1/000200503726000018/0002005037-26-000018-index.htm"
    assert submission_url(index) == (
        "https://www.sec.gov/Archives/edgar/data/1/000200503726000018/0002005037-26-000018.txt"
    )
    with pytest.raises(ValueError):
        submission_url("https://www.sec.gov/somewhere-else")


def test_extract_ownership_xml_from_submission_text():
    body = PURCHASE_XML.split("?>", 1)[1].strip()
    submission = (
        "<SEC-DOCUMENT>0001.txt : 20261209\n<DOCUMENT>\n<TYPE>4\n<SEQUENCE>1\n"
        f"<FILENAME>primary_doc.xml\n<TEXT>\n<XML>\n<?xml version=\"1.0\"?>\n{body}\n"
        "</XML>\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>\n"
    )
    assert extract_ownership_xml(submission) == body
    with pytest.raises(ValueError):
        extract_ownership_xml("<SEC-DOCUMENT>no xml here</SEC-DOCUMENT>")


def test_parse_real_form4():
    form4 = parse_form4(PURCHASE_XML)
    assert form4.document_type == "4"
    assert (form4.issuer_name, form4.ticker) == ("MEXICO FUND INC", "MXF")
    assert form4.aff10b5one is False

    (owner,) = form4.owners
    assert owner.name == "Saba Capital Management, L.P."
    assert owner.is_ten_percent_owner and not owner.is_director and not owner.is_officer

    first, second = form4.transactions
    assert (first.code, first.acquired_disposed) == ("P", "A")
    assert (first.shares, first.price, first.date) == (17921.0, 20.0, "2026-10-01")
    assert (second.shares, second.price, second.date) == (1573.0, 19.74, "2026-10-02")


def test_parse_reads_true_false_flags_and_missing_price():
    xml = PURCHASE_XML.replace("<aff10b5One>0<", "<aff10b5One>true<").replace(
        "<value>19.74</value>", '<footnoteId id="F1"/>'
    )
    form4 = parse_form4(xml)
    assert form4.aff10b5one is True
    assert form4.transactions[1].price is None


def test_parse_rejects_bad_xml():
    with pytest.raises(ValueError):
        parse_form4("<ownershipDocument><issuer>")
    with pytest.raises(ValueError):
        parse_form4("<somethingElse/>")


def test_transaction_date_with_a_time_zone_is_read_as_a_date():
    from pathlib import Path

    from trade_signal.research.features import signal_from

    xml = (Path(__file__).parent / "fixtures" / "form4_purchase.xml").read_text(encoding="utf-8")
    form4 = parse_form4(xml.replace("<value>2026-10-02</value>", "<value>2026-10-02-05:00</value>"))
    assert sorted({t.date for t in form4.transactions}) == ["2026-10-01", "2026-10-02"]
    signal = signal_from(form4, "a-1", "2026-10-05T16:45:10-04:00", "alert")
    assert signal is not None and signal.filing_delay_days == 3
