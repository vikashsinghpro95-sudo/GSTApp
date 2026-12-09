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


def export_bills_to_excel(bills: list[dict[str, Any]], dest_path: Path | str) -> Path:
    """Export bills list to a formatted .xlsx workbook using openpyxl."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Hotel Bills"

    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    total_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    bold_font = Font(bold=True, size=10)

    ws.append(EXPORT_HEADERS)
    for col_idx in range(1, len(EXPORT_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"

    numeric_cols = {14, 15, 16, 17, 18, 19, 20}
    for row_idx, bill in enumerate(bills, start=2):
        vals = _bill_row_values(bill)
        ws.append(vals)
        for col_idx in numeric_cols:
            c = ws.cell(row=row_idx, column=col_idx)
            c.number_format = "#,##0.00"
            c.alignment = Alignment(horizontal="right")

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

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = "12,34,567.00"
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 11), 36)

    wb.save(str(dest))
    return dest


CUSTOMER_HEADERS = ["Name", "Company", "GSTIN", "Contact", "Email", "Address", "State"]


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
        "gstin": ("gstin", "guest gstin", "gst"),
        "contact": ("contact", "phone", "mobile"),
        "email": ("email", "e-mail"),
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
                "address": _val("address"),
                "state": _val("state"),
            }
        )
    return results
