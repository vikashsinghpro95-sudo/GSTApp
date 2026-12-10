"""Excel (.xlsx) and CSV export helpers for bills."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.utils import format_display_date

EXPORT_HEADERS = [
    "Invoice No",
    "Register No",
    "Bill Date",
    "Guest Name",
    "Company",
    "Guest GSTIN",
    "Contact",
    "Email",
    "Arrival Date",
    "Departure Date",
    "Total Persons",
    "Room Types",
    "Meal Plan",
    "Before Tax",
    "CGST",
    "SGST",
    "GST Amount",
    "Grand Total",
    "Total Paid",
    "Balance Due",
    "Notes",
]


def _bill_row_values(bill: dict[str, Any]) -> list[Any]:
    return [
        bill.get("invoice_no", ""),
        bill.get("register_no", ""),
        format_display_date(str(bill.get("bill_date", ""))),
        bill.get("guest_name", ""),
        bill.get("guest_company", ""),
        bill.get("guest_gstin", ""),
        bill.get("guest_contact", ""),
        bill.get("guest_email", ""),
        format_display_date(str(bill.get("arrival_date", ""))),
        format_display_date(str(bill.get("departure_date", ""))),
        int(bill.get("total_persons", 1)),
        bill.get("room_summary", ""),
        bill.get("meal_plan", ""),
        round(float(bill.get("total_before_tax", 0.0)), 2),
        round(float(bill.get("total_cgst", 0.0)), 2),
        round(float(bill.get("total_sgst", 0.0)), 2),
        round(float(bill.get("gst_amount", 0.0)), 2),
        round(float(bill.get("grand_total", 0.0)), 2),
        round(float(bill.get("total_paid", 0.0)), 2),
        round(float(bill.get("balance_due", 0.0)), 2),
        bill.get("notes", ""),
    ]


def export_bills_to_csv(bills: list[dict[str, Any]], dest_path: Path | str) -> Path:
    """Export bills list to a UTF-8 CSV file (with BOM for clean Excel opening)."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(EXPORT_HEADERS)
        for b in bills:
            writer.writerow(_bill_row_values(b))
    return dest


def _style_header_row(ws: Any, col_count: int) -> None:
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"


def _autosize_sheet(ws: Any, max_width: int = 38) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = "12,34,567.00"
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 11), max_width)


def export_bills_to_excel(
    bills: list[dict[str, Any]],
    dest_path: Path | str,
    db: Any | None = None,
) -> Path:
    """Export bills list to a formatted .xlsx workbook with Bills, Line Items, and GST Summary sheets."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Hotel Bills"

    total_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    bold_font = Font(bold=True, size=10)

    ws.append(EXPORT_HEADERS)
    _style_header_row(ws, len(EXPORT_HEADERS))

    numeric_cols = {14, 15, 16, 17, 18, 19, 20}
    detailed_bills: list[dict[str, Any]] = []
    for row_idx, bill in enumerate(bills, start=2):
        vals = _bill_row_values(bill)
        ws.append(vals)
        for col_idx in numeric_cols:
            c = ws.cell(row=row_idx, column=col_idx)
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
        full = bill
        if db is not None and bill.get("id") is not None and ("room_lines" not in bill and "service_lines" not in bill):
            loaded = db.get_bill(int(bill["id"]))
            if loaded:
                full = loaded
        detailed_bills.append(full)

    if bills:
        total_row = len(bills) + 2
        ws.cell(row=total_row, column=1, value="TOTAL").font = bold_font
        for col_idx in range(1, len(EXPORT_HEADERS) + 1):
            ws.cell(row=total_row, column=col_idx).fill = total_fill
        for col_idx in numeric_cols:
            col_letter = ws.cell(row=1, column=col_idx).column_letter
            c = ws.cell(
                row=total_row,
                column=col_idx,
                value=f"=SUM({col_letter}2:{col_letter}{total_row - 1})",
            )
            c.font = bold_font
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")

    _autosize_sheet(ws)

    # Sheet 2: Line Items
    ws_lines = wb.create_sheet(title="Line Items")
    line_headers = [
        "Invoice No",
        "Bill Date",
        "Guest Name",
        "Guest GSTIN",
        "Item Type",
        "Description / Room Type",
        "HSN / SAC",
        "Check-In",
        "Check-Out",
        "Days / Qty",
        "Rate",
        "Extra Bed Amt",
        "Taxable Amt",
        "CGST Rate %",
        "CGST Amt",
        "SGST Rate %",
        "SGST Amt",
        "Line Total",
    ]
    ws_lines.append(line_headers)
    _style_header_row(ws_lines, len(line_headers))

    gst_rate_buckets: dict[tuple[float, float], dict[str, float]] = {}
    b2b_b2c: dict[str, dict[str, float]] = {
        "B2B (With GSTIN)": {"count": 0, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "total": 0.0},
        "B2C (Without GSTIN)": {"count": 0, "taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "total": 0.0},
    }

    line_row_idx = 2
    for full in detailed_bills:
        inv_no = full.get("invoice_no", "")
        b_date = format_display_date(str(full.get("bill_date", "")))
        g_name = full.get("guest_name", "")
        g_gstin = str(full.get("guest_gstin", "") or "").strip()
        bucket_key = "B2B (With GSTIN)" if g_gstin else "B2C (Without GSTIN)"
        if str(full.get("status", "")) != "Cancelled":
            b2b_b2c[bucket_key]["count"] += 1
            b2b_b2c[bucket_key]["taxable"] += float(full.get("total_before_tax", 0.0))
            b2b_b2c[bucket_key]["cgst"] += float(full.get("total_cgst", 0.0))
            b2b_b2c[bucket_key]["sgst"] += float(full.get("total_sgst", 0.0))
            b2b_b2c[bucket_key]["total"] += float(full.get("grand_total", 0.0))

        rooms = list(full.get("room_lines") or [])
        services = list(full.get("service_lines") or [])
        for r in rooms:
            cgst_r = float(r.get("cgst_rate", 0.0))
            sgst_r = float(r.get("sgst_rate", 0.0))
            taxable = float(r.get("taxable_amount", 0.0))
            cgst_a = float(r.get("cgst_amount", 0.0))
            sgst_a = float(r.get("sgst_amount", 0.0))
            ws_lines.append(
                [
                    inv_no,
                    b_date,
                    g_name,
                    g_gstin,
                    "Room",
                    r.get("room_type", ""),
                    r.get("hsn_code", ""),
                    format_display_date(str(r.get("checkin_datetime", r.get("checkin_date", "")))[:10]),
                    format_display_date(str(r.get("checkout_datetime", r.get("checkout_date", "")))[:10]),
                    int(r.get("days", 1)),
                    round(float(r.get("rate", 0.0)), 2),
                    round(float(r.get("extra_bed_amount", 0.0)), 2),
                    round(taxable, 2),
                    round(cgst_r, 2),
                    round(cgst_a, 2),
                    round(sgst_r, 2),
                    round(sgst_a, 2),
                    round(float(r.get("line_total", 0.0)), 2),
                ]
            )
            for c_idx in (11, 12, 13, 14, 15, 16, 17, 18):
                c = ws_lines.cell(row=line_row_idx, column=c_idx)
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right")
            line_row_idx += 1
            if str(full.get("status", "")) != "Cancelled":
                rk = (round(cgst_r, 2), round(sgst_r, 2))
                bkt = gst_rate_buckets.setdefault(rk, {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
                bkt["taxable"] += taxable
                bkt["cgst"] += cgst_a
                bkt["sgst"] += sgst_a

        for sv in services:
            gst_pct = float(sv.get("gst_rate", 0.0))
            cgst_r = float(sv.get("cgst_rate", gst_pct / 2.0))
            sgst_r = float(sv.get("sgst_rate", gst_pct / 2.0))
            taxable = float(sv.get("amount", sv.get("taxable_amount", 0.0)))
            cgst_a = float(sv.get("cgst_amount", 0.0))
            sgst_a = float(sv.get("sgst_amount", 0.0))
            ws_lines.append(
                [
                    inv_no,
                    b_date,
                    g_name,
                    g_gstin,
                    "Service",
                    sv.get("description", ""),
                    sv.get("hsn_code", ""),
                    "",
                    "",
                    round(float(sv.get("qty", 1.0)), 2),
                    round(float(sv.get("rate", 0.0)), 2),
                    0.0,
                    round(taxable, 2),
                    round(cgst_r, 2),
                    round(cgst_a, 2),
                    round(sgst_r, 2),
                    round(sgst_a, 2),
                    round(float(sv.get("line_total", 0.0)), 2),
                ]
            )
            for c_idx in (10, 11, 12, 13, 14, 15, 16, 17, 18):
                c = ws_lines.cell(row=line_row_idx, column=c_idx)
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right")
            line_row_idx += 1
            if str(full.get("status", "")) != "Cancelled":
                rk = (round(cgst_r, 2), round(sgst_r, 2))
                bkt = gst_rate_buckets.setdefault(rk, {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
                bkt["taxable"] += taxable
                bkt["cgst"] += cgst_a
                bkt["sgst"] += sgst_a

        if not rooms and not services and str(full.get("status", "")) != "Cancelled":
            rk = (0.0, 0.0)
            bkt = gst_rate_buckets.setdefault(rk, {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0})
            bkt["taxable"] += float(full.get("total_before_tax", 0.0))
            bkt["cgst"] += float(full.get("total_cgst", 0.0))
            bkt["sgst"] += float(full.get("total_sgst", 0.0))

    _autosize_sheet(ws_lines)

    # Sheet 3: GST Summary
    ws_gst = wb.create_sheet(title="GST Summary")
    gst_headers = [
        "Category / GST Slab",
        "CGST Rate %",
        "SGST Rate %",
        "Total GST Rate %",
        "Taxable Amount",
        "CGST Amount",
        "SGST Amount",
        "Total Tax",
    ]
    ws_gst.append(gst_headers)
    _style_header_row(ws_gst, len(gst_headers))

    g_row = 2
    for (cg_r, sg_r) in sorted(gst_rate_buckets.keys()):
        bkt = gst_rate_buckets[(cg_r, sg_r)]
        taxable = round(bkt["taxable"], 2)
        cgst_a = round(bkt["cgst"], 2)
        sgst_a = round(bkt["sgst"], 2)
        ws_gst.append(
            [
                f"Slab {cg_r + sg_r:.2f}%",
                cg_r,
                sg_r,
                round(cg_r + sg_r, 2),
                taxable,
                cgst_a,
                sgst_a,
                round(cgst_a + sgst_a, 2),
            ]
        )
        for c_idx in range(2, 9):
            c = ws_gst.cell(row=g_row, column=c_idx)
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
        g_row += 1

    g_row += 1
    ws_gst.cell(row=g_row, column=1, value="B2B vs B2C Summary").font = bold_font
    g_row += 1
    for col_idx, label in enumerate(["Segment", "Bills Count", "Taxable Amount", "CGST", "SGST", "Total Billed"], start=1):
        c = ws_gst.cell(row=g_row, column=col_idx, value=label)
        c.font = bold_font
        c.fill = total_fill
    g_row += 1
    for seg_name in ("B2B (With GSTIN)", "B2C (Without GSTIN)"):
        seg = b2b_b2c[seg_name]
        ws_gst.cell(row=g_row, column=1, value=seg_name)
        ws_gst.cell(row=g_row, column=2, value=int(seg["count"]))
        for c_idx, key in ((3, "taxable"), (4, "cgst"), (5, "sgst"), (6, "total")):
            c = ws_gst.cell(row=g_row, column=c_idx, value=round(seg[key], 2))
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
        g_row += 1

    _autosize_sheet(ws_gst)
    wb.save(str(dest))
    return dest


def export_report_section_to_csv(
    headers: list[str],
    rows: list[list[Any]],
    dest_path: Path | str,
) -> Path:
    """Write a report section table to a UTF-8 CSV file."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
    return dest


def export_reports_to_excel(
    reports_data: dict[str, Any],
    dest_path: Path | str,
    period_label: str = "",
) -> Path:
    """Export all analytics tables from ReportsPage into a multi-sheet .xlsx workbook."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # Sheet 1: Revenue Summary & B2B/B2C
    ws_sum = wb.active
    ws_sum.title = "Revenue Summary"
    ws_sum.append(["Metric", "Value", "Period", period_label or "All Time"])
    _style_header_row(ws_sum, 4)
    rev = reports_data.get("revenue_summary", {})
    summary_rows = [
        ("Active Bills Count", int(rev.get("bill_count", 0))),
        ("Total Before Tax", round(float(rev.get("before_tax", 0.0)), 2)),
        ("Total Discount", round(float(rev.get("total_discount", 0.0)), 2)),
        ("Total CGST", round(float(rev.get("total_cgst", 0.0)), 2)),
        ("Total SGST", round(float(rev.get("total_sgst", 0.0)), 2)),
        ("Total GST", round(float(rev.get("total_gst", 0.0)), 2)),
        ("Total Round-Off", round(float(rev.get("total_round_off", 0.0)), 2)),
        ("Grand Total Billed", round(float(rev.get("grand_total", 0.0)), 2)),
        ("Total Collected", round(float(rev.get("total_collected", 0.0)), 2)),
        ("Outstanding Balance", round(float(rev.get("outstanding_balance", 0.0)), 2)),
    ]
    for r_idx, (k, v) in enumerate(summary_rows, start=2):
        ws_sum.cell(row=r_idx, column=1, value=k)
        c = ws_sum.cell(row=r_idx, column=2, value=v)
        if isinstance(v, float):
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")

    start_b2b = len(summary_rows) + 4
    ws_sum.cell(row=start_b2b - 1, column=1, value="B2B vs B2C Breakdown").font = Font(bold=True, size=10)
    b2b_headers = ["Segment", "Bills", "Taxable", "CGST", "SGST", "Total GST", "Grand Total"]
    for c_i, h in enumerate(b2b_headers, start=1):
        c = ws_sum.cell(row=start_b2b, column=c_i, value=h)
        c.font = Font(bold=True, size=10)
    for offset, row in enumerate(reports_data.get("b2b_b2c", []), start=1):
        r = start_b2b + offset
        ws_sum.cell(row=r, column=1, value=row["segment"])
        ws_sum.cell(row=r, column=2, value=int(row["bills_count"]))
        for c_i, key in ((3, "taxable_amount"), (4, "cgst_amount"), (5, "sgst_amount"), (6, "gst_amount"), (7, "grand_total")):
            c = ws_sum.cell(row=r, column=c_i, value=round(float(row[key]), 2))
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
    _autosize_sheet(ws_sum)

    # Sheet 2: GST by Rate
    ws_gst = wb.create_sheet("GST by Rate")
    ws_gst.append(["GST Rate %", "Lines", "Taxable", "CGST", "SGST", "Total Tax"])
    _style_header_row(ws_gst, 6)
    for r_i, row in enumerate(reports_data.get("gst_by_rate", []), start=2):
        pct = float(row["gst_pct"])
        ws_gst.append(
            [
                f"{pct:.2f}%",
                int(row["line_count"]),
                round(float(row["taxable_amount"]), 2),
                round(float(row["cgst_amount"]), 2),
                round(float(row["sgst_amount"]), 2),
                round(float(row["total_gst"]), 2),
            ]
        )
        for c_i in range(3, 7):
            c = ws_gst.cell(row=r_i, column=c_i)
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
    _autosize_sheet(ws_gst)

    # Sheet 3: Collections by Payment Mode
    ws_modes = wb.create_sheet("Collections by Mode")
    ws_modes.append(["Payment Mode", "Transactions", "Amount Collected"])
    _style_header_row(ws_modes, 3)
    for r_i, row in enumerate(reports_data.get("collections_by_mode", []), start=2):
        ws_modes.append([row["payment_type"], int(row["payment_count"]), round(float(row["total_amount"]), 2)])
        c = ws_modes.cell(row=r_i, column=3)
        c.number_format = "#,##0.00"
        c.alignment = Alignment(horizontal="right")
    _autosize_sheet(ws_modes)

    # Sheet 4: Outstanding by Customer
    ws_out = wb.create_sheet("Outstanding Customers")
    ws_out.append(["Customer Name", "Contact", "Bills", "Total Billed", "Paid", "Balance Due"])
    _style_header_row(ws_out, 6)
    for r_i, row in enumerate(reports_data.get("outstanding_by_customer", []), start=2):
        ws_out.append(
            [
                row["guest_name"],
                row.get("guest_contact", ""),
                int(row["bill_count"]),
                round(float(row["total_billed"]), 2),
                round(float(row["total_paid"]), 2),
                round(float(row["balance_due"]), 2),
            ]
        )
        for c_i in (4, 5, 6):
            c = ws_out.cell(row=r_i, column=c_i)
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")
    _autosize_sheet(ws_out)

    # Sheet 5: Daily & Monthly Revenue
    ws_trend = wb.create_sheet("Revenue Trend")
    ws_trend.append(["Granularity", "Period", "Grand Total"])
    _style_header_row(ws_trend, 3)
    t_row = 2
    for period, tot in reports_data.get("daily_series", []):
        ws_trend.append(["Daily", period, round(float(tot), 2)])
        c = ws_trend.cell(row=t_row, column=3)
        c.number_format = "#,##0.00"
        c.alignment = Alignment(horizontal="right")
        t_row += 1
    for period, tot in reports_data.get("monthly_series", []):
        ws_trend.append(["Monthly", period, round(float(tot), 2)])
        c = ws_trend.cell(row=t_row, column=3)
        c.number_format = "#,##0.00"
        c.alignment = Alignment(horizontal="right")
        t_row += 1
    _autosize_sheet(ws_trend)

    wb.save(str(dest))
    return dest


CUSTOMER_HEADERS = [
    "Name",
    "Company",
    "GSTIN",
    "Contact",
    "Email",
    "Booker Contact",
    "Booker Email",
    "Address",
    "State",
]


def export_customers_to_csv(customers: list[dict[str, Any]], dest_path: Path | str) -> Path:
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(CUSTOMER_HEADERS)
        for c in customers:
            writer.writerow(
                [
                    c.get("name", ""),
                    c.get("company", ""),
                    c.get("gstin", ""),
                    c.get("contact", ""),
                    c.get("email", ""),
                    c.get("booker_contact", ""),
                    c.get("booker_email", ""),
                    c.get("address", ""),
                    c.get("state", ""),
                ]
            )
    return dest


def export_customers_to_excel(customers: list[dict[str, Any]], dest_path: Path | str) -> Path:
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Customers"
    ws.append(CUSTOMER_HEADERS)
    for col_idx in range(1, len(CUSTOMER_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
        cell.font = Font(color="FFFFFF", bold=True, size=10)
    for c in customers:
        ws.append(
            [
                c.get("name", ""),
                c.get("company", ""),
                c.get("gstin", ""),
                c.get("contact", ""),
                c.get("email", ""),
                c.get("booker_contact", ""),
                c.get("booker_email", ""),
                c.get("address", ""),
                c.get("state", ""),
            ]
        )
    for col in ws.columns:
        col_letter = col[0].column_letter
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 40)
    wb.save(str(dest))
    return dest


def parse_customers_import_file(source_path: Path | str) -> list[dict[str, str]]:
    """Parse CSV or Excel (.xlsx) file into normalized customer dicts."""
    src = Path(source_path)
    rows: list[list[str]] = []
    if src.suffix.lower() in (".xlsx", ".xlsm"):
        wb = load_workbook(str(src), read_only=True, data_only=True)
        try:
            ws = wb.active
            for r in ws.iter_rows(values_only=True):
                rows.append([str(v or "").strip() for v in r])
        finally:
            wb.close()
    else:
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.reader(fh):
                rows.append([str(v or "").strip() for v in r])

    if not rows:
        return []
    header = [h.lower().strip() for h in rows[0]]
    col_map: dict[str, int] = {}
    aliases = {
        "name": ("name", "guest name", "customer name"),
        "company": ("company", "organization"),
        "gstin": ("gstin", "guest gstin", "gst", "company gstin"),
        "contact": ("contact", "phone", "mobile", "guest contact"),
        "email": ("email", "e-mail", "guest email"),
        "booker_contact": ("booker contact", "agent phone", "booker phone"),
        "booker_email": ("booker email", "agent email"),
        "address": ("address",),
        "state": ("state",),
    }
    for key, names in aliases.items():
        for idx, h in enumerate(header):
            if h in names:
                col_map[key] = idx
                break

    if "name" not in col_map:
        col_map["name"] = 0

    results: list[dict[str, str]] = []
    for row in rows[1:]:
        def _val(k: str) -> str:
            idx = col_map.get(k)
            if idx is None or idx >= len(row):
                return ""
            return row[idx].strip()

        name = _val("name")
        if not name:
            continue
        results.append(
            {
                "name": name,
                "company": _val("company"),
                "gstin": _val("gstin").upper(),
                "contact": _val("contact"),
                "email": _val("email"),
                "booker_contact": _val("booker_contact"),
                "booker_email": _val("booker_email"),
                "address": _val("address"),
                "state": _val("state"),
            }
        )
    return results
