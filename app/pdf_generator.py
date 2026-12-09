"""ReportLab 2-page BOOKING VOUCHER PDF generator."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    Image,
    Paragraph,
    PageBreak,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.utils import (
    amount_in_words_indian,
    calculate_bill_totals,
    calculate_room_line,
    format_display_date,
    format_display_datetime,
    format_inr,
)

# Color palette designed to look sharp in color AND crisp on B&W laser printers
NAVY = colors.HexColor("#1E3A5F")
SLATE_DARK = colors.HexColor("#1E293B")
SLATE_MUTED = colors.HexColor("#475569")
BORDER_COLOR = colors.HexColor("#CBD5E1")
BORDER_STRONG = colors.HexColor("#64748B")
HEADER_BG = colors.HexColor("#F1F5F9")
HIGHLIGHT_BG = colors.HexColor("#E2E8F0")
ALT_ROW_BG = colors.HexColor("#F8FAFC")


def _esc(value: Any) -> str:
    return escape(str(value or ""))


def _fmt_days(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.1f}"


def _build_logo_flowable(logo_data: bytes | None, max_w: float = 82.0, max_h: float = 52.0) -> Image | None:
    if not logo_data:
        return None
    try:
        bio = BytesIO(logo_data)
        with PILImage.open(bio) as im:
            im = im.convert("RGBA")
            w, h = im.size
            if w <= 0 or h <= 0:
                return None
            out = BytesIO()
            im.save(out, format="PNG")
            out.seek(0)
        scale = min(max_w / w, max_h / h)
        draw_w = w * scale
        draw_h = h * scale
        return Image(out, width=draw_w, height=draw_h)
    except Exception:
        return None


def _draw_page_footer(canvas, doc, hotel_name: str, invoice_no: str) -> None:
    canvas.saveState()
    page_w, _ = A4
    canvas.setStrokeColor(BORDER_COLOR)
    canvas.setLineWidth(0.5)
    canvas.line(20, 26, page_w - 20, 26)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(SLATE_MUTED)
    canvas.drawString(22, 15, f"{hotel_name or 'Hotel Booking Voucher'}  |  Invoice: {invoice_no}")
    canvas.drawRightString(page_w - 22, 15, f"Page {doc.page}")
    canvas.restoreState()


def generate_booking_voucher_pdf(
    bill: dict[str, Any],
    settings: dict[str, Any],
    output_path: Path | str,
) -> Path:
    """Generate a 2-page BOOKING VOUCHER PDF (Page 1: Bill, Page 2: Terms & Policy)."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    usable_width = A4[0] - 40.0  # 20pt left/right margins (~555.27 pt)

    doc = SimpleDocTemplate(
        str(dest),
        pagesize=A4,
        leftMargin=20,
        rightMargin=20,
        topMargin=18,
        bottomMargin=34,
        title=f"Booking Voucher - {bill.get('invoice_no', '')}",
        author=settings.get("hotel_name", "HotelBilling"),
    )

    base = getSampleStyleSheet()
    styles = {
        "hotel_name": ParagraphStyle(
            "hotel_name",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=16,
            textColor=NAVY,
        ),
        "hotel_meta": ParagraphStyle(
            "hotel_meta",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10.5,
            textColor=SLATE_DARK,
        ),
        "voucher_title": ParagraphStyle(
            "voucher_title",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.white,
        ),
        "voucher_sub": ParagraphStyle(
            "voucher_sub",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=10,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "box_head": ParagraphStyle(
            "box_head",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=NAVY,
        ),
        "label": ParagraphStyle(
            "label",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10.5,
            textColor=SLATE_MUTED,
        ),
        "value": ParagraphStyle(
            "value",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10.5,
            textColor=SLATE_DARK,
        ),
        "value_bold": ParagraphStyle(
            "value_bold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=SLATE_DARK,
        ),
        "th_center": ParagraphStyle(
            "th_center",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7,
            leading=8.5,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "th_right": ParagraphStyle(
            "th_right",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7,
            leading=8.5,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "th_left": ParagraphStyle(
            "th_left",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7,
            leading=8.5,
            alignment=TA_LEFT,
            textColor=SLATE_DARK,
        ),
        "td_left": ParagraphStyle(
            "td_left",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            alignment=TA_LEFT,
            textColor=SLATE_DARK,
        ),
        "td_center": ParagraphStyle(
            "td_center",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=9,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "td_right": ParagraphStyle(
            "td_right",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7,
            leading=9,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "td_right_bold": ParagraphStyle(
            "td_right_bold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=9.5,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "words": ParagraphStyle(
            "words",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=SLATE_DARK,
        ),
        "muted_center": ParagraphStyle(
            "muted_center",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8.5,
            leading=11,
            alignment=TA_CENTER,
            textColor=SLATE_MUTED,
        ),
        "sig_top": ParagraphStyle(
            "sig_top",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            alignment=TA_RIGHT,
            textColor=SLATE_MUTED,
        ),
        "sig_label": ParagraphStyle(
            "sig_label",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "terms_body": ParagraphStyle(
            "terms_body",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=14,
            textColor=SLATE_DARK,
        ),
    }

    story: list[Any] = []

    hotel_name = str(settings.get("hotel_name", "")).strip() or "Hotel"
    address = str(settings.get("address", "")).strip()
    phones = str(settings.get("phones", "")).strip()
    email = str(settings.get("email", "")).strip()
    website = str(settings.get("website", "")).strip()
    hotel_gstin = str(settings.get("gstin", "")).strip()
    hsn_default = str(settings.get("hsn_code", "9963")).strip() or "9963"

    # ------------------------------------------------------------------
    # 1. HEADER WITH LOGO, HOTEL DETAILS & "BOOKING VOUCHER" TITLE
    # ------------------------------------------------------------------
    logo_img = _build_logo_flowable(settings.get("logo_data"))

    hotel_lines: list[str] = [f"<b>{_esc(hotel_name)}</b>"]
    hotel_info_parts: list[str] = []
    if address:
        hotel_info_parts.append(_esc(address).replace("\n", "<br/>"))
    contact_line: list[str] = []
    if phones:
        contact_line.append(f"Ph: {_esc(phones)}")
    if email:
        contact_line.append(f"Email: {_esc(email)}")
    if contact_line:
        hotel_info_parts.append(" | ".join(contact_line))
    web_gst_line: list[str] = []
    if website:
        web_gst_line.append(f"Web: {_esc(website)}")
    if hotel_gstin:
        web_gst_line.append(f"<b>GSTIN: {_esc(hotel_gstin)}</b>")
    if web_gst_line:
        hotel_info_parts.append(" | ".join(web_gst_line))

    hotel_block: list[Any] = [Paragraph(hotel_lines[0], styles["hotel_name"])]
    if hotel_info_parts:
        hotel_block.append(Paragraph("<br/>".join(hotel_info_parts), styles["hotel_meta"]))

    title_badge = Table(
        [
            [Paragraph("BOOKING VOUCHER", styles["voucher_title"])],
            [Paragraph(f"SAC / HSN: {_esc(hsn_default)}", styles["voucher_sub"])],
        ],
        colWidths=[132],
    )
    title_badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), NAVY),
                ("BACKGROUND", (0, 1), (0, 1), HEADER_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, NAVY),
                ("TOPPADDING", (0, 0), (0, 0), 6),
                ("BOTTOMPADDING", (0, 0), (0, 0), 6),
                ("TOPPADDING", (0, 1), (0, 1), 3),
                ("BOTTOMPADDING", (0, 1), (0, 1), 3),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    if logo_img is not None:
        header_table = Table(
            [[logo_img, hotel_block, title_badge]],
            colWidths=[90, usable_width - 90 - 138, 138],
        )
        header_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (0, 0), "CENTER"),
                    ("ALIGN", (2, 0), (2, 0), "RIGHT"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
    else:
        header_table = Table(
            [[hotel_block, title_badge]],
            colWidths=[usable_width - 138, 138],
        )
        header_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )

    story.append(header_table)
    story.append(Spacer(1, 7))

    # ------------------------------------------------------------------
    # 2. GUEST DETAILS BOX & INVOICE DETAILS BOX
    # ------------------------------------------------------------------
    guest_rows = [
        [Paragraph("Guest Name", styles["label"]), Paragraph(_esc(bill.get("guest_name", "-")), styles["value_bold"])],
        [Paragraph("Company", styles["label"]), Paragraph(_esc(bill.get("guest_company") or "-"), styles["value"])],
        [Paragraph("Guest GSTIN", styles["label"]), Paragraph(_esc(bill.get("guest_gstin") or "-"), styles["value"])],
        [Paragraph("Contact", styles["label"]), Paragraph(_esc(bill.get("guest_contact") or "-"), styles["value"])],
        [Paragraph("Email", styles["label"]), Paragraph(_esc(bill.get("guest_email") or "-"), styles["value"])],
    ]
    guest_inner = Table(guest_rows, colWidths=[68, 215])
    guest_inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )

    invoice_rows = [
        [Paragraph("Invoice No", styles["label"]), Paragraph(_esc(bill.get("invoice_no", "")), styles["value_bold"])],
        [Paragraph("Register No", styles["label"]), Paragraph(_esc(bill.get("register_no") or "-"), styles["value"])],
        [Paragraph("Arrival Date", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("arrival_date", "")))), styles["value"])],
        [Paragraph("Departure Date", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("departure_date", "")))), styles["value"])],
        [Paragraph("Total Persons", styles["label"]), Paragraph(str(bill.get("total_persons", 1)), styles["value"])],
    ]
    invoice_inner = Table(invoice_rows, colWidths=[76, 174])
    invoice_inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )

    left_w = usable_width * 0.53
    right_w = usable_width - left_w
    info_box = Table(
        [
            [Paragraph("GUEST DETAILS", styles["box_head"]), Paragraph("INVOICE & STAY DETAILS", styles["box_head"])],
            [guest_inner, invoice_inner],
        ],
        colWidths=[left_w, right_w],
    )
    info_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER_COLOR),
                ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, 0), 4),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
                ("TOPPADDING", (0, 1), (-1, 1), 4),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 5),
            ]
        )
    )
    story.append(info_box)
    story.append(Spacer(1, 7))

    # ------------------------------------------------------------------
    # 3. ROOM CHARGES TABLE
    # ------------------------------------------------------------------
    gst_enabled = bool(bill.get("gst_enabled", True))
    cgst_rate = float(bill.get("cgst_rate", 2.5))
    sgst_rate = float(bill.get("sgst_rate", 2.5))

    raw_lines = bill.get("room_lines", []) or []
    computed_lines: list[dict[str, Any]] = []
    for line in raw_lines:
        calc = calculate_room_line(
            days=float(line.get("days", 1)),
            rate=float(line.get("rate", 0.0)),
            extra_bed_amount=float(line.get("extra_bed_amount", 0.0)),
            gst_enabled=gst_enabled,
            cgst_rate=cgst_rate,
            sgst_rate=sgst_rate,
        )
        computed_lines.append({**line, **calc})

    col_widths = [78, 28, 49, 49, 23, 44, 48, 22, 36, 48, 37, 37, 56]
    # Scale slightly if needed so exact sum matches usable_width
    scale_factor = usable_width / sum(col_widths)
    col_widths = [round(w * scale_factor, 2) for w in col_widths]

    room_headers = [
        Paragraph("Room Type", styles["th_left"]),
        Paragraph("HSN", styles["th_center"]),
        Paragraph("Check-In", styles["th_center"]),
        Paragraph("Check-Out", styles["th_center"]),
        Paragraph("Days", styles["th_center"]),
        Paragraph("Rate", styles["th_right"]),
        Paragraph("Amount", styles["th_right"]),
        Paragraph("Bed<br/>Qty", styles["th_center"]),
        Paragraph("Bed<br/>Amt", styles["th_right"]),
        Paragraph("Taxable<br/>Amt", styles["th_right"]),
        Paragraph("CGST", styles["th_right"]),
        Paragraph("SGST", styles["th_right"]),
        Paragraph("Line<br/>Total", styles["th_right"]),
    ]
    room_table_data: list[list[Any]] = [room_headers]

    sum_amount = 0.0
    sum_bed_amt = 0.0
    for line in computed_lines:
        ci_date, ci_time = format_display_datetime(str(line.get("checkin_datetime", "")))
        co_date, co_time = format_display_datetime(str(line.get("checkout_datetime", "")))
        ci_txt = f"{_esc(ci_date)}<br/>{_esc(ci_time)}" if ci_time else _esc(ci_date)
        co_txt = f"{_esc(co_date)}<br/>{_esc(co_time)}" if co_time else _esc(co_date)

        amt = float(line.get("amount", 0.0))
        bed_qty = int(line.get("extra_bed_qty", 0))
        bed_amt = float(line.get("extra_bed_amount", 0.0))
        sum_amount += amt
        sum_bed_amt += bed_amt

        room_table_data.append(
            [
                Paragraph(_esc(line.get("room_type") or "-"), styles["td_left"]),
                Paragraph(_esc(line.get("hsn_code") or hsn_default), styles["td_center"]),
                Paragraph(ci_txt, styles["td_center"]),
                Paragraph(co_txt, styles["td_center"]),
                Paragraph(_fmt_days(float(line.get("days", 1))), styles["td_center"]),
                Paragraph(format_inr(float(line.get("rate", 0.0))), styles["td_right"]),
                Paragraph(format_inr(amt), styles["td_right"]),
                Paragraph(str(bed_qty), styles["td_center"]),
                Paragraph(format_inr(bed_amt), styles["td_right"]),
                Paragraph(format_inr(float(line.get("taxable_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(line.get("cgst_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(line.get("sgst_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(line.get("line_total", 0.0))), styles["td_right_bold"]),
            ]
        )

    if not computed_lines:
        room_table_data.append(
            [Paragraph("No room lines added", styles["muted_center"])] + [""] * 12
        )

    payments = bill.get("payments", []) or []
    totals = calculate_bill_totals(computed_lines, payments)

    # Sub-total row at bottom of Room Table
    room_table_data.append(
        [
            Paragraph("<b>TOTAL</b>", styles["td_left"]),
            "",
            "",
            "",
            "",
            "",
            Paragraph(format_inr(sum_amount), styles["td_right_bold"]),
            "",
            Paragraph(format_inr(sum_bed_amt), styles["td_right_bold"]),
            Paragraph(format_inr(totals["total_before_tax"]), styles["td_right_bold"]),
            Paragraph(format_inr(totals["total_cgst"]), styles["td_right_bold"]),
            Paragraph(format_inr(totals["total_sgst"]), styles["td_right_bold"]),
            Paragraph(format_inr(totals["grand_total"]), styles["td_right_bold"]),
        ]
    )

    room_table = Table(room_table_data, colWidths=col_widths, repeatRows=1)
    room_style_cmds = [
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_COLOR),
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("BACKGROUND", (0, -1), (-1, -1), HEADER_BG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
        ("TOPPADDING", (0, 0), (-1, 0), 4),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
        ("TOPPADDING", (0, 1), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 3.5),
        ("SPAN", (0, -1), (5, -1)),
    ]
    if not computed_lines:
        room_style_cmds.append(("SPAN", (0, 1), (-1, 1)))
    else:
        for row_idx in range(1, len(computed_lines) + 1):
            if row_idx % 2 == 0:
                room_style_cmds.append(("BACKGROUND", (0, row_idx), (-1, row_idx), ALT_ROW_BG))

    room_table.setStyle(TableStyle(room_style_cmds))
    story.append(room_table)
    story.append(Spacer(1, 7))

    # ------------------------------------------------------------------
    # 4. MEAL PLAN + NOTES + AMOUNT IN WORDS (LEFT) & TOTALS BOX (RIGHT)
    # ------------------------------------------------------------------
    meal_plan = str(bill.get("meal_plan") or "-").strip()
    notes = str(bill.get("notes") or "-").strip()
    amount_words = amount_in_words_indian(totals["grand_total"])

    left_summary_rows = [
        [
            Paragraph("Meal Plan", styles["label"]),
            Paragraph(_esc(meal_plan), styles["value_bold"]),
        ],
        [
            Paragraph("Notes", styles["label"]),
            Paragraph(_esc(notes).replace("\n", "<br/>"), styles["value"]),
        ],
        [
            Paragraph("Amount in Words", styles["label"]),
            Paragraph(_esc(amount_words), styles["words"]),
        ],
    ]
    left_summary_w = usable_width * 0.58
    right_summary_w = usable_width - left_summary_w

    left_inner = Table(left_summary_rows, colWidths=[76, left_summary_w - 88])
    left_inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LINEBELOW", (0, 1), (-1, 1), 0.4, BORDER_COLOR),
            ]
        )
    )

    cgst_lbl = f"CGST ({cgst_rate:g}%)" if gst_enabled else "CGST (Off)"
    sgst_lbl = f"SGST ({sgst_rate:g}%)" if gst_enabled else "SGST (Off)"

    totals_rows = [
        [Paragraph("Total Before Tax", styles["value"]), Paragraph(f"Rs. {format_inr(totals['total_before_tax'])}", styles["td_right"])],
        [Paragraph(cgst_lbl, styles["value"]), Paragraph(f"Rs. {format_inr(totals['total_cgst'])}", styles["td_right"])],
        [Paragraph(sgst_lbl, styles["value"]), Paragraph(f"Rs. {format_inr(totals['total_sgst'])}", styles["td_right"])],
        [Paragraph("Total GST Amount", styles["value_bold"]), Paragraph(f"Rs. {format_inr(totals['gst_amount'])}", styles["td_right_bold"])],
        [Paragraph("<b>Grand Total</b>", styles["value_bold"]), Paragraph(f"Rs. {format_inr(totals['grand_total'])}", styles["td_right_bold"])],
    ]
    totals_inner = Table(totals_rows, colWidths=[right_summary_w * 0.52 - 6, right_summary_w * 0.48 - 6])
    totals_inner.setStyle(
        TableStyle(
            [
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_COLOR),
                ("BACKGROUND", (0, -1), (-1, -1), HIGHLIGHT_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    summary_split = Table(
        [[left_inner, totals_inner]],
        colWidths=[left_summary_w, right_summary_w],
    )
    summary_split.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LINEAFTER", (0, 0), (0, -1), 0.6, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, 0), 6),
                ("RIGHTPADDING", (0, 0), (0, 0), 6),
                ("TOPPADDING", (0, 0), (0, 0), 4),
                ("BOTTOMPADDING", (0, 0), (0, 0), 4),
                ("LEFTPADDING", (1, 0), (1, 0), 3),
                ("RIGHTPADDING", (1, 0), (1, 0), 3),
                ("TOPPADDING", (1, 0), (1, 0), 3),
                ("BOTTOMPADDING", (1, 0), (1, 0), 3),
            ]
        )
    )
    story.append(summary_split)
    story.append(Spacer(1, 8))

    # ------------------------------------------------------------------
    # 5. MANAGER / GUEST SIGNATURE BOXES
    # ------------------------------------------------------------------
    half_w = usable_width / 2.0
    sig_table = Table(
        [
            [
                Paragraph("", styles["sig_top"]),
                Paragraph(f"For {_esc(hotel_name)}", styles["sig_top"]),
            ],
            [
                Paragraph("Guest Signature", styles["sig_label"]),
                Paragraph("Manager / Authorized Signatory", styles["sig_label"]),
            ],
        ],
        colWidths=[half_w, half_w],
        rowHeights=[28, 16],
    )
    sig_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LINEAFTER", (0, 0), (0, -1), 0.6, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, 0), "TOP"),
                ("VALIGN", (0, 1), (-1, 1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, 0), 4),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 5),
            ]
        )
    )
    story.append(sig_table)
    story.append(Spacer(1, 8))

    # ------------------------------------------------------------------
    # 6. PAYMENT RECEIPT TABLE WITH BALANCE
    # ------------------------------------------------------------------
    pay_cols = [38, 120, usable_width - 38 - 120 - 135, 135]
    pay_rows: list[list[Any]] = [
        [Paragraph("PAYMENT RECEIPT", styles["box_head"]), "", "", ""],
        [
            Paragraph("S.No", styles["th_center"]),
            Paragraph("Payment Date", styles["th_center"]),
            Paragraph("Payment Mode", styles["th_left"]),
            Paragraph("Amount", styles["th_right"]),
        ],
    ]

    if payments:
        for idx, p in enumerate(payments, start=1):
            pay_rows.append(
                [
                    Paragraph(str(idx), styles["td_center"]),
                    Paragraph(_esc(format_display_date(str(p.get("payment_date", "")))), styles["td_center"]),
                    Paragraph(_esc(p.get("payment_type", "Cash")), styles["td_left"]),
                    Paragraph(f"Rs. {format_inr(float(p.get('amount', 0.0)))}", styles["td_right"]),
                ]
            )
    else:
        pay_rows.append(
            [Paragraph("No Payment Received...", styles["muted_center"]), "", "", ""]
        )

    pay_rows.append(
        [
            "",
            "",
            Paragraph("<b>Total Paid</b>", styles["td_right_bold"]),
            Paragraph(f"Rs. {format_inr(totals['total_paid'])}", styles["td_right_bold"]),
        ]
    )
    pay_rows.append(
        [
            "",
            "",
            Paragraph("<b>Balance Due</b>", styles["td_right_bold"]),
            Paragraph(f"Rs. {format_inr(totals['balance_due'])}", styles["td_right_bold"]),
        ]
    )

    pay_table = Table(pay_rows, colWidths=pay_cols)
    pay_style = [
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
        ("INNERGRID", (0, 1), (-1, -1), 0.4, BORDER_COLOR),
        ("SPAN", (0, 0), (-1, 0)),
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
        ("BACKGROUND", (0, 1), (-1, 1), ALT_ROW_BG),
        ("BACKGROUND", (0, -1), (-1, -1), HIGHLIGHT_BG),
        ("SPAN", (0, -2), (1, -2)),
        ("SPAN", (0, -1), (1, -1)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if not payments:
        pay_style.append(("SPAN", (0, 2), (-1, 2)))
        pay_style.append(("TOPPADDING", (0, 2), (-1, 2), 8))
        pay_style.append(("BOTTOMPADDING", (0, 2), (-1, 2), 8))

    pay_table.setStyle(TableStyle(pay_style))
    story.append(pay_table)

    # ------------------------------------------------------------------
    # PAGE 2: TERMS & POLICY
    # ------------------------------------------------------------------
    story.append(PageBreak())

    terms_header = Table(
        [
            [
                Paragraph(f"<b>{_esc(hotel_name)}</b>", styles["box_head"]),
                Paragraph(f"<b>TERMS &amp; POLICY</b>", styles["box_head"]),
                Paragraph(
                    f"Invoice No: <b>{_esc(bill.get('invoice_no', ''))}</b>",
                    styles["td_right"],
                ),
            ]
        ],
        colWidths=[usable_width * 0.40, usable_width * 0.30, usable_width * 0.30],
    )
    terms_header.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("BACKGROUND", (0, 0), (-1, -1), HEADER_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(terms_header)
    story.append(Spacer(1, 10))

    raw_terms = str(settings.get("terms_policy", "")).strip() or "No terms and policy configured."
    paragraphs: list[Paragraph] = []
    for line in raw_terms.splitlines():
        stripped = line.strip()
        if stripped:
            paragraphs.append(Paragraph(_esc(stripped), styles["terms_body"]))
        else:
            paragraphs.append(Paragraph("&nbsp;", styles["terms_body"]))

    terms_box_rows = [[p] for p in paragraphs]
    terms_box = Table(terms_box_rows, colWidths=[usable_width])
    terms_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 12),
            ]
        )
    )
    story.append(terms_box)

    inv_no = str(bill.get("invoice_no", ""))
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, hotel_name, inv_no),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, hotel_name, inv_no),
    )
    return dest
