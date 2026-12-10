"""Unit tests for formatting, Indian number words, dates, and tax calculations."""

import pytest

from app.utils import (
    DEFAULT_CANCELLATION_TIERS,
    DEFAULT_GST_SLABS,
    amount_in_words_indian,
    build_whatsapp_url,
    calculate_bill_totals,
    calculate_cancellation_charge,
    calculate_room_line,
    calculate_service_line,
    calculate_stay_days,
    format_display_date,
    format_display_datetime,
    format_inr,
    format_invoice_number,
    lookup_gst_slab_rate,
    validate_contact_and_email,
    validate_gstin,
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


def test_gstin_checksum_contact_slabs_services_discount_round_off_and_cancel() -> None:
    # Known valid Indian GSTIN (check digit computed via Mod-36)
    ok_empty, state_empty, _ = validate_gstin("")
    assert ok_empty and state_empty == ""
    ok_valid, state_name, _ = validate_gstin("27AAPFU0939F1ZV")
    assert ok_valid is True
    assert state_name == "Maharashtra"

    bad_chk, bad_state, bad_msg = validate_gstin("27AAPFU0939F1ZA")
    assert bad_chk is False
    assert bad_state == "Maharashtra"
    assert "checksum" in bad_msg.lower()

    assert len(validate_contact_and_email("9876543210", "guest@hotel.in")) == 0
    assert len(validate_contact_and_email("123", "bad-email")) == 2

    # Tariff GST slabs
    assert lookup_gst_slab_rate(900, DEFAULT_GST_SLABS) == (0.0, 0.0)
    assert lookup_gst_slab_rate(3500, DEFAULT_GST_SLABS) == (6.0, 6.0)
    assert lookup_gst_slab_rate(9000, DEFAULT_GST_SLABS) == (9.0, 9.0)

    # Services + Discount + Round-off
    room = calculate_room_line(
        days=1, rate=1000.50, extra_bed_amount=0.0, gst_enabled=True, cgst_rate=2.5, sgst_rate=2.5
    )
    svc = calculate_service_line(qty=2, rate=250.0, gst_enabled=True, gst_rate=5.0)
    assert svc["amount"] == 500.0
    assert svc["line_total"] == 525.0

    totals = calculate_bill_totals(
        [room],
        [],
        service_lines=[svc],
        discount_type="percent",
        discount_value=10.0,
        round_off_enabled=True,
    )
    # 1500.50 - 150.05 = 1350.45 before tax; + 5% GST (67.52) = 1417.97 -> round off +0.03 = 1418.00
    assert totals["discount_amount"] == 150.05
    assert totals["total_before_tax"] == 1350.45
    assert totals["grand_total"] == 1418.0
    assert totals["round_off"] == 0.03

    # Cancellation tiers
    c_free = calculate_cancellation_charge(10000.0, "2026-12-30", "2026-11-20", DEFAULT_CANCELLATION_TIERS)
    assert c_free["charge_amount"] == 0.0
    c_half = calculate_cancellation_charge(10000.0, "2026-12-30", "2026-12-10", DEFAULT_CANCELLATION_TIERS)
    assert c_half["charge_amount"] == 5000.0
    c_full = calculate_cancellation_charge(10000.0, "2026-12-30", "2026-12-25", DEFAULT_CANCELLATION_TIERS)
    assert c_full["charge_amount"] == 10000.0

    wa = build_whatsapp_url("9876543210", "Hello Guest")
    assert wa.startswith("https://wa.me/919876543210?")


def test_decimal_multiline_gst_rounding_and_fy_helpers() -> None:
    from datetime import date
    from app.utils import get_financial_year_label, get_financial_year_range

    # Half-up tie cases across multiple lines (1000.50 @ 2.5% = 25.0125 -> 25.01; 500.20 @ 2.5% = 12.505 -> 12.51)
    l1 = calculate_room_line(
        days=1, rate=1000.50, extra_bed_amount=0.0, gst_enabled=True, cgst_rate=2.5, sgst_rate=2.5
    )
    l2 = calculate_room_line(
        days=1, rate=500.20, extra_bed_amount=0.0, gst_enabled=True, cgst_rate=2.5, sgst_rate=2.5
    )
    assert l1["cgst_amount"] == 25.01
    assert l2["cgst_amount"] == 12.51
    assert l2["line_total"] == 525.22

    totals = calculate_bill_totals([l1, l2], [], round_off_enabled=False)
    assert totals["total_before_tax"] == 1500.70
    assert totals["total_cgst"] == 37.52
    assert totals["total_sgst"] == 37.52
    assert totals["gst_amount"] == 75.04
    assert totals["grand_total"] == 1575.74

    # Financial Year boundary on 31 March vs 1 April
    assert get_financial_year_label(date(2026, 3, 31)) == "2025-26/"
    assert get_financial_year_label(date(2026, 4, 1)) == "2026-27/"
    assert get_financial_year_range(date(2026, 3, 31)) == ("2025-04-01", "2026-03-31")
    assert get_financial_year_range(date(2026, 4, 1)) == ("2026-04-01", "2027-03-31")


def test_extra_bed_basis_terms_placeholders_and_seasonal_split() -> None:
    from app.utils import (
        calculate_extra_bed_amount,
        format_terms_text,
        lookup_seasonal_rate,
        split_stay_by_seasons,
    )

    assert calculate_extra_bed_amount(2, 3, 500.0, per_night=True) == 3000.0
    assert calculate_extra_bed_amount(2, 3, 500.0, per_night=False) == 1000.0

    terms_tpl = "Hotel: {hotel_name}\n{gst_note}\nCheck-in {checkin_time} / {unknown_token}"
    res_on = format_terms_text(
        terms_tpl,
        {
            "hotel_name": "Desert Camp",
            "gst_enabled": 1,
            "cgst_rate": 6.0,
            "sgst_rate": 6.0,
            "default_checkin_time": "02:00 PM",
        },
    )
    assert "Hotel: Desert Camp" in res_on
    assert "GST @ 12% (CGST 6% + SGST 6%)" in res_on
    assert "Check-in 02:00 PM / {unknown_token}" in res_on

    res_off = format_terms_text("{gst_note}", {"gst_enabled": 0})
    assert "No GST charged" in res_off

    seasons = [
        {
            "season_name": "Peak Xmas",
            "room_type": "Swiss Tent",
            "start_date": "2026-12-20",
            "end_date": "2026-12-31",
            "nightly_rate": 8000.0,
        }
    ]
    assert lookup_seasonal_rate("Swiss Tent", "2026-12-18", seasons, 5000.0) == 5000.0
    assert lookup_seasonal_rate("Swiss Tent", "2026-12-22", seasons, 5000.0) == 8000.0

    # Stay from 2026-12-18 to 2026-12-22 spans 2 regular nights (5000) + 2 peak nights (8000)
    segs = split_stay_by_seasons(
        "Swiss Tent",
        "9963",
        "2026-12-18 12:00",
        "2026-12-22 10:00",
        seasons,
        default_rate=5000.0,
    )
    assert len(segs) == 2
    assert segs[0]["days"] == 2.0 and segs[0]["rate"] == 5000.0
    assert segs[0]["checkin_datetime"] == "2026-12-18 12:00"
    assert segs[1]["days"] == 2.0 and segs[1]["rate"] == 8000.0
    assert segs[1]["checkout_datetime"] == "2026-12-22 10:00"
