"""Tests for ReportLab PDF generation (single/multi-page layouts) and Excel/CSV export."""

from __future__ import annotations

import csv
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from PIL import Image
from PySide6 import QtCore, QtPdf, QtWidgets

from app.db import Database
from app.exporter import (
    export_bills_to_csv,
    export_bills_to_excel,
    export_customers_to_csv,
    export_customers_to_excel,
    export_report_section_to_csv,
    export_reports_to_excel,
    parse_customers_import_file,
)
from app.pdf_generator import (
    build_upi_uri,
    ensure_pdf_fonts,
    generate_booking_voucher_pdf,
    generate_booking_voucher_qt_pdf,
    generate_payment_receipt_pdf,
)


def _sample_logo_bytes() -> bytes:
    img = Image.new("RGBA", (180, 90), (30, 58, 95, 255))
    bio = BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


def test_pdf_generation_with_and_without_payments(tmp_path: Path) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    settings = db.get_settings()
    settings["hotel_name"] = "Grand Heritage & Spa"
    settings["address"] = "12 MG Road, Mumbai 400001"
    settings["phones"] = "+91 98765 43210, 022-22223333"
    settings["email"] = "desk@grandheritage.example"
    settings["website"] = "www.grandheritage.example"
    settings["gstin"] = "27AABCU9603R1ZM"
    settings["logo_data"] = _sample_logo_bytes()
    settings["terms_policy"] = "1. Check-in 12:00 PM & Check-out 10:00 AM.\n2. Valid ID <Required>."
    db.save_settings(settings)

    bill_id = db.save_bill(
        {
            "invoice_no": "037-00813",
            "register_no": "R-55",
            "bill_date": "2026-12-09",
            "guest_name": "Vikram & Priya Mehta",
            "guest_gstin": "27XYZDE1234F1Z2",
            "guest_company": "Mehta Travels",
            "guest_contact": "9988776655",
            "guest_email": "vikram@mehta.example",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-12",
            "total_persons": 3,
            "meal_plan": "MAP (Room + Breakfast + Dinner)",
            "notes": "Airport pickup & extra pillows requested",
            "gst_enabled": True,
            "cgst_rate": 2.5,
            "sgst_rate": 2.5,
            "room_lines": [
                {
                    "room_type": "Super Deluxe Room",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-12 10:00",
                    "days": 3,
                    "rate": 4500.0,
                    "extra_bed_qty": 1,
                    "extra_bed_amount": 1500.0,
                },
                {
                    "room_type": "Standard Room",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-12 10:00",
                    "days": 3,
                    "rate": 4000.0,
                    "extra_bed_qty": 0,
                    "extra_bed_amount": 0.0,
                },
            ],
            "payments": [],
        }
    )

    bill = db.get_bill(bill_id)
    assert bill is not None
    assert bill["grand_total"] == 28350.0

    pdf_no_pay = tmp_path / "voucher_no_payment.pdf"
    generate_booking_voucher_pdf(bill, db.get_settings(), pdf_no_pay)
    assert pdf_no_pay.exists() and pdf_no_pay.stat().st_size > 2000

    doc = QtPdf.QPdfDocument()
    assert doc.load(str(pdf_no_pay)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1

    # Check rendered page is a crisp non-null image
    img = doc.render(0, QtCore.QSize(595, 842))
    assert not img.isNull()

    # Now add payments and verify PDF with payments stays 1 page under default 'auto'
    bill["payments"] = [
        {"payment_date": "2026-12-09", "payment_type": "UPI", "amount": 10000.0},
        {"payment_date": "2026-12-10", "payment_type": "Card", "amount": 8350.0},
    ]
    pdf_with_pay = tmp_path / "voucher_with_payment.pdf"
    generate_booking_voucher_pdf(bill, db.get_settings(), pdf_with_pay)
    assert doc.load(str(pdf_with_pay)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()


def test_excel_and_csv_export(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    db.save_bill(
        {
            "invoice_no": "037-00001",
            "register_no": "R1",
            "bill_date": "2026-12-09",
            "guest_name": "Anita Desai",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [
                {
                    "room_type": "Standard Room",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-10 10:00",
                    "days": 1,
                    "rate": 2500.0,
                    "extra_bed_qty": 0,
                    "extra_bed_amount": 0.0,
                }
            ],
            "payments": [{"payment_date": "2026-12-09", "payment_type": "Cash", "amount": 1000.0}],
        }
    )

    bills = db.list_bills()
    xlsx_path = export_bills_to_excel(bills, tmp_path / "bills.xlsx")
    wb = load_workbook(xlsx_path)
    ws = wb.active
    assert ws["A1"].value == "Invoice No"
    assert ws["A2"].value == "037-00001"
    assert ws["D2"].value == "Anita Desai"
    assert ws["R2"].value == 2625.0
    assert ws["T2"].value == 1625.0
    assert ws["A3"].value == "TOTAL"

    csv_path = export_bills_to_csv(bills, tmp_path / "bills.csv")
    with csv_path.open("r", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "Invoice No"
    assert rows[1][0] == "037-00001"
    assert rows[1][3] == "Anita Desai"


def test_pdf_unicode_classic_modern_indic_qr_signature_and_long_terms(tmp_path: Path) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    reg_font, bold_font = ensure_pdf_fonts()
    assert reg_font == "NotoSans"
    assert bold_font == "NotoSans-Bold"

    uri = build_upi_uri("hotel@okicici", "Grand Heritage", 1234.5)
    assert uri.startswith("upi://pay?")
    assert "pa=hotel%40okicici" in uri
    assert "am=1234.50" in uri
    assert "cu=INR" in uri

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    settings = db.get_settings()
    settings["hotel_name"] = "Shree Palace"
    settings["pdf_layout"] = "classic"
    settings["footer_text"] = "E. & O.E.\nBank: SBI, A/c 99887766"
    settings["upi_id"] = "shreepalace@okicici"
    settings["upi_payee_name"] = "Shree Palace"
    settings["logo_data"] = _sample_logo_bytes()
    settings["signature_data"] = _sample_logo_bytes()
    # Long multi-section markup terms that should flow across multiple pages
    long_terms = [
        "**Check-In & Check-Out Policy**",
        "Check-In Rules:",
        "- Standard check-in is **12:00 PM** and check-out is **10:00 AM**.",
        "• Government photo ID is mandatory for all adult guests.",
    ] + [f"- Clause {i}: Additional hotel occupancy, tariff, and safety regulation details." for i in range(1, 75)]
    settings["terms_policy"] = "\n".join(long_terms)
    db.save_settings(settings)

    room_lines = [
        {
            "room_type": f"Deluxe Room {i}",
            "hsn_code": "9963",
            "checkin_datetime": "2026-12-09 12:00",
            "checkout_datetime": "2026-12-10 10:00",
            "days": 1,
            "rate": 3000.0,
            "extra_bed_qty": 1 if i == 1 else 0,
            "extra_bed_amount": 500.0 if i == 1 else 0.0,
        }
        for i in range(1, 14)
    ]
    bill_id = db.save_bill(
        {
            "invoice_no": "037-00901",
            "bill_date": "2026-12-09",
            "guest_name": "राजेश शर्मा / હર્ષદ પટેલ",
            "guest_company": "શ્રી ટ્રાવેલ્સ",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": room_lines,
            "payments": [{"payment_date": "2026-12-09", "payment_type": "UPI", "amount": 5000.0}],
        }
    )
    bill = db.get_bill(bill_id)
    assert bill is not None

    classic_pdf = tmp_path / "classic_long.pdf"
    generate_booking_voucher_pdf(bill, db.get_settings(), classic_pdf, layout="classic")
    doc = QtPdf.QPdfDocument()
    assert doc.load(str(classic_pdf)) == QtPdf.QPdfDocument.Error.None_
    # 13 rooms + 78 compact clauses: KeepTogether moves terms block cleanly to Page 2
    assert doc.pageCount() >= 2
    doc.close()

    # In 'separate' (9pt) mode, 78 long terms flow onto Page 3+
    s_sep = db.get_settings()
    s_sep["terms_mode"] = "separate"
    classic_sep_pdf = tmp_path / "classic_sep_long.pdf"
    generate_booking_voucher_pdf(bill, s_sep, classic_sep_pdf, layout="classic")
    assert doc.load(str(classic_sep_pdf)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() >= 3
    doc.close()

    modern_pdf = tmp_path / "modern_long.pdf"
    generate_booking_voucher_pdf(bill, s_sep, modern_pdf, layout="modern")
    assert doc.load(str(modern_pdf)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() >= 3
    doc.close()

    qt_pdf = tmp_path / "qt_fallback.pdf"
    generate_booking_voucher_qt_pdf(bill, db.get_settings(), qt_pdf)
    assert qt_pdf.exists() and qt_pdf.stat().st_size > 1000
    assert doc.load(str(qt_pdf)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() >= 2
    doc.close()


def test_services_discount_cancellation_receipt_pdf_and_customer_import_export(tmp_path: Path) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    bid = db.save_bill(
        {
            "invoice_no": "037-00777",
            "status": "Cancelled",
            "cancellation_charge": 1500.0,
            "cancellation_note": "15-day tier",
            "guest_name": "Meera Nair",
            "guest_address": "MG Road",
            "guest_state": "Kerala",
            "booking_source": "Direct",
            "arrival_date": "2026-12-15",
            "departure_date": "2026-12-17",
            "discount_type": "fixed",
            "discount_value": 200.0,
            "round_off_enabled": True,
            "room_lines": [
                {
                    "room_type": "Suite",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-15 12:00",
                    "checkout_datetime": "2026-12-17 10:00",
                    "days": 2,
                    "rate": 5000.0,
                    "extra_bed_qty": 1,
                    "extra_bed_rate": 500.0,
                    "extra_bed_amount": 1000.0,
                    "cgst_rate": 6.0,
                    "sgst_rate": 6.0,
                }
            ],
            "service_lines": [
                {"description": "Airport Transfer", "hsn_code": "9964", "qty": 1, "rate": 800.0, "gst_rate": 5.0}
            ],
            "payments": [{"payment_date": "2026-12-10", "payment_type": "UPI", "amount": 3000.0}],
        }
    )
    bill = db.get_bill(bid)
    assert bill is not None

    cancel_pdf = tmp_path / "cancel_voucher.pdf"
    generate_booking_voucher_pdf(bill, db.get_settings(), cancel_pdf)
    doc = QtPdf.QPdfDocument()
    assert doc.load(str(cancel_pdf)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    rcpt_pdf = tmp_path / "payment_receipt.pdf"
    generate_payment_receipt_pdf(bill, bill["payments"][0], 1, db.get_settings(), rcpt_pdf)
    assert doc.load(str(rcpt_pdf)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    # Customers CSV / Excel round-trip
    custs = db.list_customers()
    csv_c = export_customers_to_csv(custs, tmp_path / "custs.csv")
    xlsx_c = export_customers_to_excel(custs, tmp_path / "custs.xlsx")
    assert len(parse_customers_import_file(csv_c)) == 1
    assert len(parse_customers_import_file(xlsx_c)) == 1


def test_phase4_multisheet_bills_excel_and_reports_exports(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    db.save_bill(
        {
            "invoice_no": "2026-27/00001",
            "bill_date": "2026-04-10",
            "guest_name": "Corporate Guest",
            "guest_gstin": "27AAPFU0939F1ZV",
            "arrival_date": "2026-04-10",
            "departure_date": "2026-04-11",
            "room_lines": [
                {
                    "room_type": "Executive",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-04-10 12:00",
                    "checkout_datetime": "2026-04-11 10:00",
                    "days": 1,
                    "rate": 4000.0,
                    "cgst_rate": 6.0,
                    "sgst_rate": 6.0,
                }
            ],
            "service_lines": [
                {"description": "Laundry", "hsn_code": "9997", "qty": 1, "rate": 200.0, "gst_rate": 5.0}
            ],
            "payments": [{"payment_date": "2026-04-10", "payment_type": "Card", "amount": 2000.0}],
        }
    )

    bills_xlsx = export_bills_to_excel(db.list_bills(), tmp_path / "full_bills.xlsx", db=db)
    wb = load_workbook(bills_xlsx)
    assert wb.sheetnames == ["Hotel Bills", "Line Items", "GST Summary"]
    assert wb["Line Items"].max_row == 3  # Header + 1 room + 1 service
    assert "B2B vs B2C Summary" in [c.value for col in wb["GST Summary"].iter_rows(values_only=False) for c in col]

    rep = db.get_reports_data()
    rep_xlsx = export_reports_to_excel(rep, tmp_path / "reports.xlsx", period_label="2026-27")
    rwb = load_workbook(rep_xlsx)
    assert rwb.sheetnames == [
        "Revenue Summary",
        "GST by Rate",
        "Collections by Mode",
        "Outstanding Customers",
        "Revenue Trend",
    ]
    csv_sec = export_report_section_to_csv(
        ["Payment Mode", "Amount"], [["Card", 2000.0]], tmp_path / "modes.csv"
    )
    assert csv_sec.exists()


def test_terms_mode_auto_separate_none_and_45_rooms(tmp_path: Path) -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    settings = db.get_settings()
    assert settings["terms_mode"] == "auto"
    settings["hotel_name"] = "Compact Stay Inn"
    settings["terms_policy"] = "1. Standard check-in 12:00 PM & check-out 10:00 AM.\n2. Valid Photo ID required."
    db.save_settings(settings)

    one_room_id = db.save_bill(
        {
            "invoice_no": "037-00011",
            "bill_date": "2026-12-09",
            "guest_name": "Single Room Guest",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [
                {
                    "room_type": "Deluxe Room",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-10 10:00",
                    "days": 1,
                    "rate": 3500.0,
                }
            ],
            "payments": [],
        }
    )
    one_room = db.get_bill(one_room_id)
    assert one_room is not None

    doc = QtPdf.QPdfDocument()
    # Default 'auto' fits 1 room + short terms cleanly on 1 page
    p_auto = tmp_path / "one_room_auto.pdf"
    generate_booking_voucher_pdf(one_room, db.get_settings(), p_auto)
    assert doc.load(str(p_auto)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    # With payments included, still 1 page in 'auto'
    one_room["payments"] = [
        {"payment_date": "2026-12-09", "payment_type": "UPI", "amount": 2000.0}
    ]
    p_auto_pay = tmp_path / "one_room_auto_pay.pdf"
    generate_booking_voucher_pdf(one_room, db.get_settings(), p_auto_pay)
    assert doc.load(str(p_auto_pay)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    # 'none' omits terms -> 1 page
    s_none = db.get_settings()
    s_none["terms_mode"] = "none"
    p_none = tmp_path / "one_room_none.pdf"
    generate_booking_voucher_pdf(one_room, s_none, p_none)
    assert doc.load(str(p_none)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    # 'separate' forces Page 2 -> 2 pages
    s_sep = db.get_settings()
    s_sep["terms_mode"] = "separate"
    p_sep = tmp_path / "one_room_separate.pdf"
    generate_booking_voucher_pdf(one_room, s_sep, p_sep)
    assert doc.load(str(p_sep)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 2
    doc.close()

    # 45 room lines overflows across >= 2 pages cleanly (with KeepTogether totals+sig+payment)
    many_rooms = [
        {
            "room_type": f"Room {i}",
            "hsn_code": "9963",
            "checkin_datetime": "2026-12-09 12:00",
            "checkout_datetime": "2026-12-10 10:00",
            "days": 1,
            "rate": 2500.0,
        }
        for i in range(1, 46)
    ]
    big_id = db.save_bill(
        {
            "invoice_no": "037-00045",
            "bill_date": "2026-12-09",
            "guest_name": "Bulk Booking",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": many_rooms,
            "payments": [{"payment_date": "2026-12-09", "payment_type": "Bank", "amount": 50000.0}],
        }
    )
    big_bill = db.get_bill(big_id)
    assert big_bill is not None
    p_big = tmp_path / "many_rooms_45.pdf"
    generate_booking_voucher_pdf(big_bill, db.get_settings(), p_big)
    assert doc.load(str(p_big)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() >= 2
    doc.close()


def test_voucher_terms_placeholder_bill_to_lead_guest_and_smoke_test(tmp_path: Path) -> None:
    import main as app_main

    assert app_main.run_smoke_test() == 0

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    s = db.get_settings()
    s["hotel_name"] = "Desert Camp Retreat"
    s["gst_enabled"] = 0
    s["terms_policy"] = "1. {gst_note}\n2. Check-in {checkin_time}."
    db.save_settings(s)

    bid = db.save_bill(
        {
            "invoice_no": "037-00200",
            "guest_name": "Lead Guest Singh",
            "guest_contact": "9810010010",
            "guest_company": "Wanderlust Agencies",
            "guest_gstin": "08AAPFU0939F1ZV",
            "guest_state": "Rajasthan",
            "booker_contact": "9820020020",
            "booker_email": "desk@wanderlust.in",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [
                {
                    "room_type": "Camp Tent",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-10 10:00",
                    "days": 1,
                    "rate": 4000.0,
                }
            ],
            "payments": [
                {
                    "payment_date": "2026-12-01",
                    "payment_type": "Bank",
                    "reference": "NEFT-8812",
                    "is_advance": 1,
                    "amount": 1500.0,
                }
            ],
        }
    )
    bill = db.get_bill(bid)
    assert bill is not None
    pdf_p = tmp_path / "camp_voucher.pdf"
    generate_booking_voucher_pdf(bill, db.get_settings(), pdf_p)
    doc = QtPdf.QPdfDocument()
    assert doc.load(str(pdf_p)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()

    # Payment receipt with advance & reference renders clean 1-page PDF
    rcpt_p = tmp_path / "adv_receipt.pdf"
    generate_payment_receipt_pdf(bill, bill["payments"][0], 1, db.get_settings(), rcpt_p)
    assert doc.load(str(rcpt_p)) == QtPdf.QPdfDocument.Error.None_
    assert doc.pageCount() == 1
    doc.close()
