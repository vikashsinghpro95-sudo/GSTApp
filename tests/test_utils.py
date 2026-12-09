"""Unit tests for formatting, Indian number words, dates, and tax calculations."""

import pytest

from app.utils import (
    amount_in_words_indian,
    calculate_bill_totals,
    calculate_room_line,
    calculate_stay_days,
    format_display_date,
    format_display_datetime,
    format_inr,
    format_invoice_number,
    validate_invoice_no,
)


def test_amount_in_words_indian_examples() -> None:
    assert amount_in_words_indian(28350) == "Rupees Twenty Eight Thousand Three Hundred Fifty Only"
    assert amount_in_words_indian(0) == "Rupees Zero Only"
    assert amount_in_words_indian(1) == "Rupees One Only"
    assert amount_in_words_indian(100000) == "Rupees One Lakh Only"
    assert amount_in_words_indian(10000000) == "Rupees One Crore Only"
    assert amount_in_words_indian(125432.50) == (
        "Rupees One Lakh Twenty Five Thousand Four Hundred Thirty Two and Fifty Paise Only"
    )
    assert amount_in_words_indian(100.999) == "Rupees One Hundred One Only"


def test_format_inr() -> None:
    assert format_inr(0) == "0.00"
    assert format_inr(999) == "999.00"
    assert format_inr(28350) == "28,350.00"
    assert format_inr(1234567.5) == "12,34,567.50"
    assert format_inr(-4500.25) == "-4,500.25"


def test_format_invoice_number_and_validation() -> None:
    assert format_invoice_number("037-", 813, 5) == "037-00813"
    assert format_invoice_number("INV-", 1, 4) == "INV-0001"
    assert validate_invoice_no("2026-27/001") == "2026-27/001"
    assert validate_invoice_no("037-00813") == "037-00813"

    with pytest.raises(ValueError):
        validate_invoice_no("")
    with pytest.raises(ValueError):
        validate_invoice_no("A" * 17)
    with pytest.raises(ValueError):
        validate_invoice_no("037 00813")
    with pytest.raises(ValueError):
        validate_invoice_no("INV@123")


def test_calculate_stay_days_and_display_dates() -> None:
    assert calculate_stay_days("2026-12-09 12:00", "2026-12-11 10:00") == 2
    assert calculate_stay_days("2026-12-09 12:00", "2026-12-09 18:00") == 1
    assert calculate_stay_days("2026-12-11 12:00", "2026-12-09 10:00") == 1
    assert format_display_date("2026-12-09") == "09-12-2026"
    assert format_display_datetime("2026-12-09 12:00") == ("09-12-2026", "12:00 PM")


def test_room_line_and_bill_totals_with_and_without_gst() -> None:
    line_gst = calculate_room_line(
        days=2,
        rate=3500.0,
        extra_bed_amount=500.0,
        gst_enabled=True,
        cgst_rate=2.5,
        sgst_rate=2.5,
    )
    assert line_gst["amount"] == 7000.0
    assert line_gst["taxable_amount"] == 7500.0
    assert line_gst["cgst_amount"] == 187.5
    assert line_gst["sgst_amount"] == 187.5
    assert line_gst["line_total"] == 7875.0

    line_nogst = calculate_room_line(
        days=2,
        rate=3500.0,
        extra_bed_amount=500.0,
        gst_enabled=False,
        cgst_rate=2.5,
        sgst_rate=2.5,
    )
    assert line_nogst["cgst_amount"] == 0.0
    assert line_nogst["sgst_amount"] == 0.0
    assert line_nogst["line_total"] == 7500.0

    totals = calculate_bill_totals(
        [line_gst],
        [{"amount": 3000.0}, {"amount": 2000.0}],
    )
    assert totals["total_before_tax"] == 7500.0
    assert totals["gst_amount"] == 375.0
    assert totals["grand_total"] == 7875.0
    assert totals["total_paid"] == 5000.0
    assert totals["balance_due"] == 2875.0
