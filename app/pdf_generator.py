"""ReportLab 2+ page BOOKING VOUCHER PDF generator with Noto Sans Unicode, Classic/Modern layouts, UPI QR, and Qt Indic fallback."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from PIL import Image as PILImage
import qrcode
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.paths import get_resource_path
from app.utils import (
    amount_in_words_indian,
    calculate_bill_totals,
    calculate_room_line,
    calculate_service_line,
    format_display_date,
    format_display_datetime,
    format_inr,
    format_terms_text,
)

# Color palette designed to look sharp in color AND crisp on B&W laser printers
NAVY = colors.HexColor("#1E3A5F")
SLATE_DARK = colors.HexColor("#1E293B")
SLATE_MUTED = colors.HexColor("#475569")
BORDER_COLOR = colors.HexColor("#CBD5E1")
BORDER_STRONG = colors.HexColor("#475569")
HEADER_BG = colors.HexColor("#F1F5F9")
HIGHLIGHT_BG = colors.HexColor("#E2E8F0")
ALT_ROW_BG = colors.HexColor("#F8FAFC")

_FONTS_INITIALIZED = False
_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_FONT_ITALIC = "Helvetica-Oblique"
_QT_FONTS_LOADED = False

_INDIC_RE = re.compile(r"[\u0900-\u0D7F]")
_INLINE_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def ensure_pdf_fonts() -> tuple[str, str]:
    """Register bundled Noto Sans TTF fonts in ReportLab via get_resource_path."""
    global _FONTS_INITIALIZED, _FONT_REGULAR, _FONT_BOLD, _FONT_ITALIC
    if _FONTS_INITIALIZED:
        return (_FONT_REGULAR, _FONT_BOLD)

    reg_path = get_resource_path("assets/fonts/NotoSans-Regular.ttf")
    bold_path = get_resource_path("assets/fonts/NotoSans-Bold.ttf")
    if reg_path.exists() and bold_path.exists():
        pdfmetrics.registerFont(TTFont("NotoSans", str(reg_path)))
        pdfmetrics.registerFont(TTFont("NotoSans-Bold", str(bold_path)))
        pdfmetrics.registerFontFamily(
            "NotoSans",
            normal="NotoSans",
            bold="NotoSans-Bold",
            italic="NotoSans",
            boldItalic="NotoSans-Bold",
        )
        _FONT_REGULAR = "NotoSans"
        _FONT_BOLD = "NotoSans-Bold"
        _FONT_ITALIC = "NotoSans"

    # Register optional Indic fonts so raw fallback works even without Qt
    for fname, ttf_rel in (
        ("NotoSansDevanagari", "assets/fonts/NotoSansDevanagari-Regular.ttf"),
        ("NotoSansDevanagari-Bold", "assets/fonts/NotoSansDevanagari-Bold.ttf"),
        ("NotoSansGujarati", "assets/fonts/NotoSansGujarati-Regular.ttf"),
        ("NotoSansGujarati-Bold", "assets/fonts/NotoSansGujarati-Bold.ttf"),
    ):
        p = get_resource_path(ttf_rel)
        if p.exists():
            try:
                pdfmetrics.registerFont(TTFont(fname, str(p)))
            except Exception:
                pass

    _FONTS_INITIALIZED = True
    return (_FONT_REGULAR, _FONT_BOLD)


def _esc(value: Any) -> str:
    return escape(str(value or ""))


def _fmt_days(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.1f}"


def _has_complex_indic(text: str) -> bool:
    return bool(_INDIC_RE.search(text or ""))


def _render_indic_flowable(
    text: str,
    max_width_pt: float,
    font_size_pt: float = 8.5,
    bold: bool = False,
    align: int = TA_LEFT,
) -> Any | None:
    """Shape Hindi/Gujarati/Indic text via Qt HarfBuzz engine into a crisp 300-DPI PNG Image."""
    if not text or not _has_complex_indic(text):
        return None
    try:
        from PySide6 import QtCore, QtGui

        if QtGui.QGuiApplication.instance() is None:
            return None

        global _QT_FONTS_LOADED
        if not _QT_FONTS_LOADED:
            for rel in (
                "assets/fonts/NotoSans-Regular.ttf",
                "assets/fonts/NotoSans-Bold.ttf",
                "assets/fonts/NotoSansDevanagari-Regular.ttf",
                "assets/fonts/NotoSansDevanagari-Bold.ttf",
                "assets/fonts/NotoSansGujarati-Regular.ttf",
                "assets/fonts/NotoSansGujarati-Bold.ttf",
            ):
                fp = get_resource_path(rel)
                if fp.exists():
                    QtGui.QFontDatabase.addApplicationFont(str(fp))
            _QT_FONTS_LOADED = True

        scale = 4.0  # ~288 DPI
        font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.GeneralFont)
        if re.search(r"[\u0900-\u097F]", text):
            font.setFamily("Noto Sans Devanagari")
        elif re.search(r"[\u0A80-\u0AFF]", text):
            font.setFamily("Noto Sans Gujarati")
        font.setPointSizeF(font_size_pt * scale)
        font.setBold(bold)

        metrics = QtGui.QFontMetricsF(font)
        max_px = max(40.0, max_width_pt * scale)
        flags = QtCore.Qt.TextFlag.TextWordWrap
        if align == TA_CENTER:
            flags |= QtCore.Qt.AlignmentFlag.AlignHCenter
        elif align == TA_RIGHT:
            flags |= QtCore.Qt.AlignmentFlag.AlignRight
        else:
            flags |= QtCore.Qt.AlignmentFlag.AlignLeft

        bound = metrics.boundingRect(
            QtCore.QRectF(0, 0, max_px, 2000),
            int(flags),
            text,
        )
        img_w = max(8, int(min(max_px, bound.width() + 8)))
        img_h = max(12, int(bound.height() + 8))

        qimg = QtGui.QImage(img_w, img_h, QtGui.QImage.Format.Format_ARGB32)
        qimg.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(qimg)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing, True)
        painter.setPen(QtGui.QColor("#1E293B"))
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(0, 0, img_w, img_h), int(flags), text)
        painter.end()

        buf = QtCore.QBuffer()
        buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        qimg.save(buf, "PNG")
        bio = BytesIO(bytes(buf.data()))
        buf.close()

        pt_w = img_w / scale
        pt_h = img_h / scale
        if pt_w > max_width_pt:
            ratio = max_width_pt / pt_w
            pt_w *= ratio
            pt_h *= ratio
        h_align = "LEFT"
        if align == TA_CENTER:
            h_align = "CENTER"
        elif align == TA_RIGHT:
            h_align = "RIGHT"
        return Image(bio, width=pt_w, height=pt_h, hAlign=h_align)
    except Exception:
        return None


def _text_flowable(
    text: str,
    style: ParagraphStyle,
    max_width_pt: float,
    bold: bool = False,
) -> Any:
    """Return a Qt-shaped image flowable for Indic scripts or a normal ReportLab Paragraph."""
    txt = str(text or "")
    if _has_complex_indic(txt):
        img = _render_indic_flowable(
            txt,
            max_width_pt=max_width_pt,
            font_size_pt=style.fontSize,
            bold=bold,
            align=style.alignment,
        )
        if img is not None:
            return img
    if bold and not txt.startswith("<b>"):
        return Paragraph(f"<b>{_esc(txt)}</b>", style)
    return Paragraph(_esc(txt), style)


def _image_from_bytes(img_bytes: bytes | None, max_w: float, max_h: float) -> Image | None:
    if not img_bytes:
        return None
    try:
        bio = BytesIO(img_bytes)
        with PILImage.open(bio) as im:
            im = im.convert("RGBA")
            w, h = im.size
            if w <= 0 or h <= 0:
                return None
            out = BytesIO()
            im.save(out, format="PNG")
            out.seek(0)
        scale = min(max_w / w, max_h / h)
        return Image(out, width=w * scale, height=h * scale)
    except Exception:
        return None


def build_upi_uri(upi_id: str, payee_name: str, amount: float) -> str:
    """Build an NPCI-compatible UPI payment URI."""
    params = {
        "pa": upi_id.strip(),
        "pn": (payee_name or "Hotel").strip(),
        "am": f"{max(0.0, float(amount)):.2f}",
        "cu": "INR",
    }
    return f"upi://pay?{urlencode(params)}"


def _build_upi_qr_image(upi_id: str, payee_name: str, amount: float, size_pt: float = 72.0) -> Image | None:
    if not upi_id.strip() or amount <= 0.009:
        return None
    try:
        uri = build_upi_uri(upi_id, payee_name, amount)
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=6,
            border=2,
        )
        qr.add_data(uri)
        qr.make(fit=True)
        pil_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        bio = BytesIO()
        pil_img.save(bio, format="PNG")
        bio.seek(0)
        return Image(bio, width=size_pt, height=size_pt)
    except Exception:
        return None


def _draw_page_footer(canvas, doc, hotel_name: str, invoice_no: str, footer_note: str) -> None:
    reg_font, _ = ensure_pdf_fonts()
    canvas.saveState()
    page_w, _ = A4
    canvas.setStrokeColor(BORDER_COLOR)
    canvas.setLineWidth(0.5)
    canvas.line(16, 26, page_w - 16, 26)
    canvas.setFont(reg_font, 7.5)
    canvas.setFillColor(SLATE_MUTED)
    left_txt = f"{hotel_name or 'Hotel Booking Voucher'}  |  Invoice: {invoice_no}"
    if footer_note:
        left_txt += f"  |  {footer_note.splitlines()[0][:60]}"
    canvas.drawString(18, 14, left_txt)
    canvas.drawRightString(page_w - 18, 14, f"Page {doc.page}")
    canvas.restoreState()


def _inline_markup(text: str) -> str:
    """Escape XML safely and convert **bold** into <b>bold</b>."""
    escaped = escape(text)
    return _INLINE_BOLD_RE.sub(r"<b>\1</b>", escaped)


def build_terms_flowables(
    raw_terms: str,
    styles: dict[str, ParagraphStyle],
    usable_width: float,
    compact: bool = False,
) -> list[Any]:
    """Parse Terms & Policy markup into Paragraphs that flow cleanly or stay compact."""
    text = (raw_terms or "").strip()
    h_key = "terms_compact_heading" if compact else "terms_heading"
    b_key = "terms_compact_body" if compact else "terms_body"
    bul_key = "terms_compact_bullet" if compact else "terms_bullet"
    blank_gap = 2 if compact else 5
    indic_pt = 7.0 if compact else 9.0
    indic_gap = 1.5 if compact else 3

    if not text:
        return [Paragraph("No terms and policy configured.", styles[b_key])]

    flowables: list[Any] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            flowables.append(Spacer(1, blank_gap))
            continue

        if _has_complex_indic(line):
            img = _render_indic_flowable(line, usable_width - 12, font_size_pt=indic_pt)
            if img is not None:
                flowables.append(img)
                flowables.append(Spacer(1, indic_gap))
                continue

        # Bold heading line: ends with ':' or wrapped entirely in **...**
        is_wrapped_bold = line.startswith("**") and line.endswith("**") and len(line) > 4
        if is_wrapped_bold:
            heading_txt = escape(line[2:-2].strip())
            flowables.append(Paragraph(f"<b>{heading_txt}</b>", styles[h_key]))
            continue

        if line.endswith(":") and not line.startswith(("-", "•")):
            flowables.append(Paragraph(f"<b>{_inline_markup(line)}</b>", styles[h_key]))
            continue

        if line.startswith(("- ", "• ")):
            item_txt = line[2:].strip()
            flowables.append(
                Paragraph(_inline_markup(item_txt), styles[bul_key], bulletText="•")
            )
            continue

        flowables.append(Paragraph(_inline_markup(line), styles[b_key]))

    return flowables


def _build_styles(reg_font: str, bold_font: str) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "hotel_name": ParagraphStyle(
            "hotel_name",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=13.5,
            leading=16,
            textColor=NAVY,
        ),
        "hotel_name_center": ParagraphStyle(
            "hotel_name_center",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=13.5,
            leading=16,
            alignment=TA_CENTER,
            textColor=NAVY,
        ),
        "hotel_meta": ParagraphStyle(
            "hotel_meta",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=8,
            leading=10.5,
            textColor=SLATE_DARK,
        ),
        "hotel_meta_center": ParagraphStyle(
            "hotel_meta_center",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.8,
            leading=10.2,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "voucher_title": ParagraphStyle(
            "voucher_title",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=10.5,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.white,
        ),
        "voucher_sub": ParagraphStyle(
            "voucher_sub",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.5,
            leading=9.5,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "box_head": ParagraphStyle(
            "box_head",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=8.2,
            leading=10.5,
            textColor=NAVY,
        ),
        "label": ParagraphStyle(
            "label",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.8,
            leading=10,
            textColor=SLATE_MUTED,
        ),
        "value": ParagraphStyle(
            "value",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.8,
            leading=10,
            textColor=SLATE_DARK,
        ),
        "value_bold": ParagraphStyle(
            "value_bold",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=8,
            leading=10.5,
            textColor=SLATE_DARK,
        ),
        "th_center": ParagraphStyle(
            "th_center",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=6.7,
            leading=8,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "th_right": ParagraphStyle(
            "th_right",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=6.7,
            leading=8,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "th_left": ParagraphStyle(
            "th_left",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=6.7,
            leading=8,
            alignment=TA_LEFT,
            textColor=SLATE_DARK,
        ),
        "td_left": ParagraphStyle(
            "td_left",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.2,
            leading=9,
            alignment=TA_LEFT,
            textColor=SLATE_DARK,
        ),
        "td_center": ParagraphStyle(
            "td_center",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=6.8,
            leading=8.5,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "td_right": ParagraphStyle(
            "td_right",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=6.9,
            leading=8.8,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "td_right_bold": ParagraphStyle(
            "td_right_bold",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.2,
            leading=9,
            alignment=TA_RIGHT,
            textColor=SLATE_DARK,
        ),
        "words": ParagraphStyle(
            "words",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=8.2,
            leading=10.5,
            textColor=SLATE_DARK,
        ),
        "muted_center": ParagraphStyle(
            "muted_center",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=8,
            leading=10.5,
            alignment=TA_CENTER,
            textColor=SLATE_MUTED,
        ),
        "sig_top": ParagraphStyle(
            "sig_top",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.5,
            leading=9.5,
            alignment=TA_CENTER,
            textColor=SLATE_MUTED,
        ),
        "sig_label": ParagraphStyle(
            "sig_label",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=8,
            leading=10,
            alignment=TA_CENTER,
            textColor=SLATE_DARK,
        ),
        "eoe": ParagraphStyle(
            "eoe",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.5,
            leading=9.5,
            alignment=TA_RIGHT,
            textColor=SLATE_MUTED,
        ),
        "terms_heading": ParagraphStyle(
            "terms_heading",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=9.5,
            leading=13,
            spaceBefore=6,
            spaceAfter=2,
            textColor=NAVY,
        ),
        "terms_body": ParagraphStyle(
            "terms_body",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=9.0,
            leading=13,
            spaceAfter=2,
            textColor=SLATE_DARK,
        ),
        "terms_bullet": ParagraphStyle(
            "terms_bullet",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=9.0,
            leading=13,
            leftIndent=14,
            bulletIndent=4,
            spaceAfter=2,
            textColor=SLATE_DARK,
        ),
        "terms_compact_head_bar": ParagraphStyle(
            "terms_compact_head_bar",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.2,
            leading=9.2,
            textColor=NAVY,
        ),
        "terms_compact_heading": ParagraphStyle(
            "terms_compact_heading",
            parent=base["Normal"],
            fontName=bold_font,
            fontSize=7.2,
            leading=9.2,
            spaceBefore=2,
            spaceAfter=0.5,
            textColor=NAVY,
        ),
        "terms_compact_body": ParagraphStyle(
            "terms_compact_body",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.0,
            leading=9.2,
            spaceAfter=0.5,
            textColor=SLATE_DARK,
        ),
        "terms_compact_bullet": ParagraphStyle(
            "terms_compact_bullet",
            parent=base["Normal"],
            fontName=reg_font,
            fontSize=7.0,
            leading=9.2,
            leftIndent=9,
            bulletIndent=2,
            spaceAfter=0.5,
            textColor=SLATE_DARK,
        ),
    }


def _compute_lines_and_totals(
    bill: dict[str, Any],
    settings: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, float], bool, float, float]:
    gst_enabled = bool(bill.get("gst_enabled", True))
    cgst_rate_bill = float(bill.get("cgst_rate", 2.5))
    sgst_rate_bill = float(bill.get("sgst_rate", 2.5))

    raw_lines = bill.get("room_lines", []) or []
    computed_lines: list[dict[str, Any]] = []
    for line in raw_lines:
        l_cgst_rate = float(line.get("cgst_rate", cgst_rate_bill))
        l_sgst_rate = float(line.get("sgst_rate", sgst_rate_bill))
        calc = calculate_room_line(
            days=float(line.get("days", 1)),
            rate=float(line.get("rate", 0.0)),
            extra_bed_amount=float(line.get("extra_bed_amount", 0.0)),
            gst_enabled=gst_enabled,
            cgst_rate=l_cgst_rate,
            sgst_rate=l_sgst_rate,
        )
        computed_lines.append(
            {
                **line,
                "cgst_rate": l_cgst_rate,
                "sgst_rate": l_sgst_rate,
                **calc,
            }
        )

    raw_services = bill.get("service_lines", []) or []
    computed_services: list[dict[str, Any]] = []
    for svc in raw_services:
        s_gst_rate = float(svc.get("gst_rate", cgst_rate_bill + sgst_rate_bill))
        sc = calculate_service_line(
            qty=float(svc.get("qty", 1)),
            rate=float(svc.get("rate", 0.0)),
            gst_enabled=gst_enabled,
            gst_rate=s_gst_rate,
        )
        computed_services.append({**svc, "gst_rate": s_gst_rate, **sc})

    payments = bill.get("payments", []) or []
    default_ro = bool((settings or {}).get("round_off_enabled", 0))
    round_off_enabled = bool(
        bill["round_off_enabled"]
        if "round_off_enabled" in bill
        else (abs(float(bill.get("round_off", 0.0))) > 0.0001 or default_ro)
    )
    totals = calculate_bill_totals(
        computed_lines,
        payments,
        service_lines=computed_services,
        discount_type=str(bill.get("discount_type", "none")),
        discount_value=float(bill.get("discount_value", 0.0)),
        round_off_enabled=round_off_enabled,
    )
    return (computed_lines, computed_services, totals, gst_enabled, cgst_rate_bill, sgst_rate_bill)


def _build_services_table(
    service_lines: list[dict[str, Any]],
    styles: dict[str, ParagraphStyle],
    usable_width: float,
    gst_enabled: bool,
) -> Table | None:
    if not service_lines:
        return None
    base_widths = [24, 196, 48, 36, 56, 56, 38, 44, 44, 62]
    scale = usable_width / sum(base_widths)
    col_widths = [round(w * scale, 2) for w in base_widths]
    col_widths[-1] += round(usable_width - sum(col_widths), 2)

    rows: list[list[Any]] = [
        [Paragraph("ADDITIONAL SERVICES", styles["box_head"]), *[""] * 9],
        [
            Paragraph("No", styles["th_center"]),
            Paragraph("Description", styles["th_left"]),
            Paragraph("SAC/HSN", styles["th_center"]),
            Paragraph("Qty", styles["th_center"]),
            Paragraph("Rate", styles["th_right"]),
            Paragraph("Amount", styles["th_right"]),
            Paragraph("GST %", styles["th_center"]),
            Paragraph("CGST", styles["th_right"]),
            Paragraph("SGST", styles["th_right"]),
            Paragraph("Total", styles["th_right"]),
        ],
    ]
    for idx, svc in enumerate(service_lines, start=1):
        g_rate = f"{float(svc.get('gst_rate', 0.0)):g}%" if gst_enabled else "0%"
        rows.append(
            [
                Paragraph(str(idx), styles["td_center"]),
                _text_flowable(svc.get("description") or "-", styles["td_left"], col_widths[1] - 4),
                Paragraph(_esc(svc.get("hsn_code") or "9963"), styles["td_center"]),
                Paragraph(_fmt_days(float(svc.get("qty", 1))), styles["td_center"]),
                Paragraph(format_inr(float(svc.get("rate", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(svc.get("amount", 0.0))), styles["td_right"]),
                Paragraph(g_rate, styles["td_center"]),
                Paragraph(format_inr(float(svc.get("cgst_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(svc.get("sgst_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(svc.get("line_total", 0.0))), styles["td_right_bold"]),
            ]
        )

    tbl = Table(rows, colWidths=col_widths, repeatRows=2)
    tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("INNERGRID", (0, 1), (-1, -1), 0.4, BORDER_COLOR),
                ("SPAN", (0, 0), (-1, 0)),
                ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
                ("BACKGROUND", (0, 1), (-1, 1), ALT_ROW_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return tbl


def _build_signature_block(
    hotel_name: str,
    settings: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    usable_width: float,
    classic_labels: bool,
) -> Table:
    half_w = usable_width / 2.0
    sig_img = _image_from_bytes(settings.get("signature_data"), max_w=110.0, max_h=34.0)

    if classic_labels:
        left_label = "Guest Signature"
        right_label = "Manager Signature"
    else:
        left_label = "Guest Signature"
        right_label = "Manager / Authorized Signatory"

    sig_top_right: Any = (
        sig_img
        if sig_img is not None
        else Paragraph(f"For {_esc(hotel_name)}", styles["sig_top"])
    )

    sig_table = Table(
        [
            [Paragraph("", styles["sig_top"]), sig_top_right],
            [Paragraph(left_label, styles["sig_label"]), Paragraph(right_label, styles["sig_label"])],
        ],
        colWidths=[half_w, half_w],
        rowHeights=[36, 16],
    )
    sig_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LINEAFTER", (0, 0), (0, -1), 0.6, BORDER_STRONG),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
                ("VALIGN", (0, 1), (-1, 1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, 0), 4),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 5),
            ]
        )
    )
    return sig_table


def _build_payment_receipt_block(
    bill: dict[str, Any],
    settings: dict[str, Any],
    totals: dict[str, float],
    styles: dict[str, ParagraphStyle],
    usable_width: float,
) -> Table:
    payments = bill.get("payments", []) or []
    upi_id = str(settings.get("upi_id", "")).strip()
    payee = str(settings.get("upi_payee_name", "")).strip() or str(settings.get("hotel_name", "")).strip()
    qr_img = _build_upi_qr_image(upi_id, payee, totals["balance_due"], size_pt=68.0)

    pay_width = usable_width - 108.0 if qr_img is not None else usable_width
    pay_cols = [26, 68, 66, pay_width - 26 - 68 - 66 - 92, 92]
    pay_rows: list[list[Any]] = [
        [Paragraph("PAYMENT RECEIPT", styles["box_head"]), "", "", "", ""],
        [
            Paragraph("NO.", styles["th_center"]),
            Paragraph("Date", styles["th_center"]),
            Paragraph("Mode", styles["th_left"]),
            Paragraph("Reference", styles["th_left"]),
            Paragraph("Amount", styles["th_right"]),
        ],
    ]

    if payments:
        for idx, p in enumerate(payments, start=1):
            ref_txt = str(p.get("reference") or "").strip()
            if p.get("is_advance"):
                ref_disp = f"Advance ({ref_txt})" if ref_txt else "Advance"
            else:
                ref_disp = ref_txt or "-"
            pay_rows.append(
                [
                    Paragraph(str(idx), styles["td_center"]),
                    Paragraph(_esc(format_display_date(str(p.get("payment_date", "")))), styles["td_center"]),
                    Paragraph(_esc(p.get("payment_type", "Cash")), styles["td_left"]),
                    Paragraph(_esc(ref_disp), styles["td_left"]),
                    Paragraph(f"₹ {format_inr(float(p.get('amount', 0.0)))}", styles["td_right"]),
                ]
            )
    else:
        pay_rows.append([Paragraph("No Payment Received...", styles["muted_center"]), "", "", "", ""])

    pay_rows.append(
        [
            "",
            "",
            "",
            Paragraph("<b>Total Paid</b>", styles["td_right_bold"]),
            Paragraph(f"₹ {format_inr(totals['total_paid'])}", styles["td_right_bold"]),
        ]
    )
    pay_rows.append(
        [
            "",
            "",
            "",
            Paragraph("<b>Balance</b>", styles["td_right_bold"]),
            Paragraph(f"₹ {format_inr(totals['balance_due'])}", styles["td_right_bold"]),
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
        ("SPAN", (0, -2), (2, -2)),
        ("SPAN", (0, -1), (2, -1)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
    ]
    if not payments:
        pay_style.append(("SPAN", (0, 2), (-1, 2)))
        pay_style.append(("TOPPADDING", (0, 2), (-1, 2), 6))
        pay_style.append(("BOTTOMPADDING", (0, 2), (-1, 2), 6))

    pay_table.setStyle(TableStyle(pay_style))

    if qr_img is None:
        return pay_table

    qr_box = Table(
        [
            [Paragraph("<b>Scan to Pay Balance</b>", styles["th_center"])],
            [qr_img],
            [Paragraph(f"UPI: {_esc(upi_id)}", styles["td_center"])],
        ],
        colWidths=[100],
    )
    qr_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    wrapper = Table([[pay_table, qr_box]], colWidths=[pay_width + 8, 100])
    wrapper.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return wrapper


def _build_classic_page1(
    bill: dict[str, Any],
    settings: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    usable_width: float,
) -> list[Any]:
    story: list[Any] = []
    hotel_name = str(settings.get("hotel_name", "")).strip() or "Hotel"
    address = str(settings.get("address", "")).strip()
    phones = str(settings.get("phones", "")).strip()
    email = str(settings.get("email", "")).strip()
    website = str(settings.get("website", "")).strip()
    hotel_gstin = str(settings.get("gstin", "")).strip()
    hsn_default = str(settings.get("hsn_code", "9963")).strip() or "9963"
    footer_text = str(settings.get("footer_text", "E. & O.E.")).strip() or "E. & O.E."

    # 1. Header: logo left, hotel details centered, "BOOKING VOUCHER" top right
    logo_img = _image_from_bytes(settings.get("logo_data"), max_w=82.0, max_h=54.0)
    center_meta: list[str] = []
    if address:
        center_meta.append(_esc(address).replace("\n", "<br/>"))
    contact_parts = []
    if phones:
        contact_parts.append(f"Ph: {_esc(phones)}")
    if email:
        contact_parts.append(f"Email: {_esc(email)}")
    if contact_parts:
        center_meta.append(" | ".join(contact_parts))
    web_gst = []
    if website:
        web_gst.append(f"Web: {_esc(website)}")
    if hotel_gstin:
        web_gst.append(f"<b>GSTIN: {_esc(hotel_gstin)}</b>")
    if web_gst:
        center_meta.append(" | ".join(web_gst))

    hotel_center_block: list[Any] = [
        _text_flowable(hotel_name, styles["hotel_name_center"], usable_width - 230, bold=True)
    ]
    if center_meta:
        hotel_center_block.append(Paragraph("<br/>".join(center_meta), styles["hotel_meta_center"]))

    inv_date_disp = format_display_date(str(bill.get("bill_date", "")))
    is_cancelled = str(bill.get("status", "")).strip() == "Cancelled"
    voucher_heading = "CANCELLATION VOUCHER" if is_cancelled else "BOOKING VOUCHER"
    title_badge = Table(
        [
            [Paragraph(voucher_heading, styles["voucher_title"])],
            [Paragraph(f"SAC: {_esc(hsn_default)}", styles["voucher_sub"])],
            [Paragraph(f"Date: {_esc(inv_date_disp)}", styles["voucher_sub"])],
        ],
        colWidths=[132],
    )
    title_badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), NAVY),
                ("BACKGROUND", (0, 1), (0, 2), HEADER_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, NAVY),
                ("LINEBELOW", (0, 1), (0, 1), 0.4, BORDER_COLOR),
                ("TOPPADDING", (0, 0), (0, 0), 5),
                ("BOTTOMPADDING", (0, 0), (0, 0), 5),
                ("TOPPADDING", (0, 1), (0, 2), 2.5),
                ("BOTTOMPADDING", (0, 1), (0, 2), 2.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    left_logo_cell: Any = logo_img if logo_img is not None else ""
    header_table = Table(
        [[left_logo_cell, hotel_center_block, title_badge]],
        colWidths=[88, usable_width - 88 - 132, 132],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, 0), "CENTER"),
                ("ALIGN", (1, 0), (1, 0), "CENTER"),
                ("ALIGN", (2, 0), (2, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 6))

    # 2. Bill To (Company/Agent) + Lead Guest Details (Left) & Invoice Details (Right)
    left_w = usable_width * 0.54
    right_w = usable_width - left_w

    company_txt = str(bill.get("guest_company") or "").strip() or "-"
    co_gstin = str(bill.get("guest_gstin") or "").strip()
    co_state = str(bill.get("guest_state") or "").strip()
    gstin_state_disp = f"{co_gstin or '-'} ({co_state})" if co_state else (co_gstin or "-")
    booker_parts = [p for p in [str(bill.get("booker_contact") or "").strip(), str(bill.get("booker_email") or "").strip()] if p]
    booker_disp = " | ".join(booker_parts) or "-"
    guest_parts = [p for p in [str(bill.get("guest_contact") or "").strip(), str(bill.get("guest_email") or "").strip()] if p]
    guest_contact_disp = " | ".join(guest_parts) or "-"

    guest_rows = [
        [Paragraph("<b>BILL TO (COMPANY / AGENT)</b>", styles["th_left"]), ""],
        [Paragraph("Company", styles["label"]), _text_flowable(company_txt, styles["value_bold"], left_w - 86, bold=True)],
        [Paragraph("GSTIN / State", styles["label"]), Paragraph(_esc(gstin_state_disp), styles["value"])],
        [Paragraph("Booker", styles["label"]), _text_flowable(booker_disp, styles["value"], left_w - 86)],
    ]
    if str(bill.get("guest_address") or "").strip():
        guest_rows.append(
            [Paragraph("Address", styles["label"]), _text_flowable(bill.get("guest_address"), styles["value"], left_w - 86)]
        )
    guest_rows.extend(
        [
            [Paragraph("<b>LEAD GUEST</b>", styles["th_left"]), ""],
            [Paragraph("Guest Name", styles["label"]), _text_flowable(bill.get("guest_name", "-"), styles["value_bold"], left_w - 86, bold=True)],
            [Paragraph("Guest Contact", styles["label"]), _text_flowable(guest_contact_disp, styles["value"], left_w - 86)],
        ]
    )
    lead_hdr_idx = 5 if str(bill.get("guest_address") or "").strip() else 4
    guest_inner = Table(guest_rows, colWidths=[68, left_w - 80])
    guest_inner.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("BACKGROUND", (0, 0), (1, 0), HEADER_BG),
                ("SPAN", (0, lead_hdr_idx), (1, lead_hdr_idx)),
                ("BACKGROUND", (0, lead_hdr_idx), (1, lead_hdr_idx), HEADER_BG),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.0),
            ]
        )
    )

    invoice_rows = [
        [Paragraph("Invoice No", styles["label"]), Paragraph(_esc(bill.get("invoice_no", "")), styles["value_bold"])],
        [Paragraph("Invoice Date", styles["label"]), Paragraph(_esc(inv_date_disp), styles["value"])],
        [Paragraph("Register No", styles["label"]), Paragraph(_esc(bill.get("register_no") or "-"), styles["value"])],
        [Paragraph("Arrival", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("arrival_date", "")))), styles["value"])],
        [Paragraph("Departure", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("departure_date", "")))), styles["value"])],
        [Paragraph("Total Person", styles["label"]), Paragraph(str(bill.get("total_persons", 1)), styles["value"])],
    ]
    if str(bill.get("booking_source") or "").strip():
        invoice_rows.append(
            [Paragraph("Source", styles["label"]), Paragraph(_esc(bill.get("booking_source")), styles["value"])]
        )
    invoice_inner = Table(invoice_rows, colWidths=[72, right_w - 84])
    invoice_inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.3),
            ]
        )
    )

    info_box = Table(
        [[guest_inner, invoice_inner]],
        colWidths=[left_w, right_w],
    )
    info_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LINEAFTER", (0, 0), (0, -1), 0.6, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(info_box)
    story.append(Spacer(1, 6))

    # 3. Classic Room Table (16 columns with 2-row grouped header, repeating across pages!)
    computed_lines, computed_services, totals, gst_enabled, _, _ = _compute_lines_and_totals(bill, settings)
    base_widths = [18, 62, 28, 44, 44, 21, 38, 43, 30, 36, 44, 24, 34, 24, 34, 45]
    scale = usable_width / sum(base_widths)
    col_widths = [round(w * scale, 2) for w in base_widths]
    # Correct rounding drift on last col
    col_widths[-1] += round(usable_width - sum(col_widths), 2)

    hdr_row1 = [
        Paragraph("No", styles["th_center"]),
        Paragraph("Room Type", styles["th_left"]),
        Paragraph("HSN<br/>Code", styles["th_center"]),
        Paragraph("Check In", styles["th_center"]),
        Paragraph("Check Out", styles["th_center"]),
        Paragraph("Day", styles["th_center"]),
        Paragraph("Rate", styles["th_right"]),
        Paragraph("Amount", styles["th_right"]),
        Paragraph("Extra Bed", styles["th_center"]),
        "",
        Paragraph("Taxable<br/>Amt", styles["th_right"]),
        Paragraph("CGST", styles["th_center"]),
        "",
        Paragraph("SGST", styles["th_center"]),
        "",
        Paragraph("Total<br/>Price", styles["th_right"]),
    ]
    hdr_row2 = [
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        Paragraph("Price", styles["th_center"]),
        Paragraph("Amt", styles["th_right"]),
        "",
        Paragraph("Rate", styles["th_center"]),
        Paragraph("Amt", styles["th_right"]),
        Paragraph("Rate", styles["th_center"]),
        Paragraph("Amt", styles["th_right"]),
        "",
    ]

    room_data: list[list[Any]] = [hdr_row1, hdr_row2]
    sum_amount = 0.0
    sum_bed = 0.0
    sum_room_taxable = 0.0
    sum_room_cgst = 0.0
    sum_room_sgst = 0.0
    sum_room_total = 0.0

    for idx, line in enumerate(computed_lines, start=1):
        ci_d, ci_t = format_display_datetime(str(line.get("checkin_datetime", "")))
        co_d, co_t = format_display_datetime(str(line.get("checkout_datetime", "")))
        ci_txt = f"{_esc(ci_d)}<br/>{_esc(ci_t)}" if ci_t else _esc(ci_d)
        co_txt = f"{_esc(co_d)}<br/>{_esc(co_t)}" if co_t else _esc(co_d)

        amt = float(line.get("amount", 0.0))
        bed_qty = int(line.get("extra_bed_qty", 0))
        bed_rate = float(line.get("extra_bed_rate", 0.0))
        bed_amt = float(line.get("extra_bed_amount", 0.0))
        bed_price_disp = format_inr(bed_rate) if bed_rate > 0 else (f"x{bed_qty}" if bed_qty else "0")

        sum_amount += amt
        sum_bed += bed_amt
        sum_room_taxable += float(line.get("taxable_amount", 0.0))
        sum_room_cgst += float(line.get("cgst_amount", 0.0))
        sum_room_sgst += float(line.get("sgst_amount", 0.0))
        sum_room_total += float(line.get("line_total", 0.0))

        cg_r = f"{line['cgst_rate']:g}%" if gst_enabled else "0%"
        sg_r = f"{line['sgst_rate']:g}%" if gst_enabled else "0%"

        room_data.append(
            [
                Paragraph(str(idx), styles["td_center"]),
                _text_flowable(line.get("room_type") or "-", styles["td_left"], col_widths[1] - 4),
                Paragraph(_esc(line.get("hsn_code") or hsn_default), styles["td_center"]),
                Paragraph(ci_txt, styles["td_center"]),
                Paragraph(co_txt, styles["td_center"]),
                Paragraph(_fmt_days(float(line.get("days", 1))), styles["td_center"]),
                Paragraph(format_inr(float(line.get("rate", 0.0))), styles["td_right"]),
                Paragraph(format_inr(amt), styles["td_right"]),
                Paragraph(bed_price_disp, styles["td_center"]),
                Paragraph(format_inr(bed_amt), styles["td_right"]),
                Paragraph(format_inr(float(line.get("taxable_amount", 0.0))), styles["td_right"]),
                Paragraph(cg_r, styles["td_center"]),
                Paragraph(format_inr(float(line.get("cgst_amount", 0.0))), styles["td_right"]),
                Paragraph(sg_r, styles["td_center"]),
                Paragraph(format_inr(float(line.get("sgst_amount", 0.0))), styles["td_right"]),
                Paragraph(format_inr(float(line.get("line_total", 0.0))), styles["td_right_bold"]),
            ]
        )

    if not computed_lines:
        room_data.append([Paragraph("No room lines added", styles["muted_center"])] + [""] * 15)

    room_data.append(
        [
            Paragraph("<b>Total</b>", styles["td_left"]),
            "",
            "",
            "",
            "",
            "",
            "",
            Paragraph(format_inr(sum_amount), styles["td_right_bold"]),
            "",
            Paragraph(format_inr(sum_bed), styles["td_right_bold"]),
            Paragraph(format_inr(sum_room_taxable), styles["td_right_bold"]),
            "",
            Paragraph(format_inr(sum_room_cgst), styles["td_right_bold"]),
            "",
            Paragraph(format_inr(sum_room_sgst), styles["td_right_bold"]),
            Paragraph(format_inr(sum_room_total), styles["td_right_bold"]),
        ]
    )

    room_table = Table(room_data, colWidths=col_widths, repeatRows=2)
    r_cmds = [
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_COLOR),
        ("BACKGROUND", (0, 0), (-1, 1), HEADER_BG),
        ("BACKGROUND", (0, -1), (-1, -1), HEADER_BG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, 1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, 1), 3),
        ("TOPPADDING", (0, 2), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 2), (-1, -1), 3),
        # Grouped header spans
        ("SPAN", (8, 0), (9, 0)),
        ("SPAN", (11, 0), (12, 0)),
        ("SPAN", (13, 0), (14, 0)),
        # Total row span
        ("SPAN", (0, -1), (6, -1)),
    ]
    for c_idx in (0, 1, 2, 3, 4, 5, 6, 7, 10, 15):
        r_cmds.append(("SPAN", (c_idx, 0), (c_idx, 1)))

    if not computed_lines:
        r_cmds.append(("SPAN", (0, 2), (-1, 2)))
    else:
        for row_idx in range(2, len(computed_lines) + 2):
            if row_idx % 2 == 1:
                r_cmds.append(("BACKGROUND", (0, row_idx), (-1, row_idx), ALT_ROW_BG))

    room_table.setStyle(TableStyle(r_cmds))
    story.append(room_table)
    story.append(Spacer(1, 6))

    svc_table = _build_services_table(computed_services, styles, usable_width, gst_enabled)
    if svc_table is not None:
        story.append(svc_table)
        story.append(Spacer(1, 6))

    # 4. Meal Plan & Notes (left) + Totals (right) + Amount in Words + E.&O.E.
    meal_plan = str(bill.get("meal_plan") or "-").strip()
    notes = str(bill.get("notes") or "-").strip()
    if is_cancelled and float(bill.get("cancellation_charge", 0.0)) > 0:
        c_note = str(bill.get("cancellation_note") or "").strip()
        notes = f"Cancellation Charge: ₹ {format_inr(float(bill['cancellation_charge']))}" + (f" ({c_note})" if c_note else "") + (f"\n{notes}" if notes != "-" else "")
    words = amount_in_words_indian(totals["grand_total"])

    left_sum_w = usable_width * 0.56
    right_sum_w = usable_width - left_sum_w

    left_inner = Table(
        [
            [Paragraph("Meal Plan", styles["label"]), _text_flowable(meal_plan, styles["value_bold"], left_sum_w - 78, bold=True)],
            [Paragraph("Notes", styles["label"]), _text_flowable(notes, styles["value"], left_sum_w - 78)],
        ],
        colWidths=[64, left_sum_w - 76],
    )
    left_inner.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )

    totals_rows = []
    if totals["discount_amount"] > 0:
        totals_rows.append(
            [Paragraph("Sub-Total", styles["value"]), Paragraph(f"₹ {format_inr(totals['subtotal_before_discount'])}", styles["td_right"])]
        )
        totals_rows.append(
            [Paragraph("Discount", styles["value"]), Paragraph(f"- ₹ {format_inr(totals['discount_amount'])}", styles["td_right"])]
        )
    totals_rows.extend(
        [
            [Paragraph("Total Amount Before Tax", styles["value"]), Paragraph(f"₹ {format_inr(totals['total_before_tax'])}", styles["td_right"])],
            [Paragraph("Tax Amount: GST", styles["value"]), Paragraph(f"₹ {format_inr(totals['gst_amount'])}", styles["td_right"])],
        ]
    )
    if abs(totals["round_off"]) > 0.0001:
        sign = "+" if totals["round_off"] >= 0 else "-"
        totals_rows.append(
            [Paragraph("Round Off", styles["value"]), Paragraph(f"{sign} ₹ {format_inr(abs(totals['round_off']))}", styles["td_right"])]
        )
    totals_rows.append(
        [Paragraph("<b>Grand Total</b>", styles["value_bold"]), Paragraph(f"<b>₹ {format_inr(totals['grand_total'])}</b>", styles["td_right_bold"])]
    )
    totals_inner = Table(
        totals_rows,
        colWidths=[right_sum_w * 0.56 - 4, right_sum_w * 0.44 - 4],
    )
    totals_inner.setStyle(
        TableStyle(
            [
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_COLOR),
                ("BACKGROUND", (0, -1), (-1, -1), HIGHLIGHT_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    summary_box = Table(
        [
            [left_inner, totals_inner],
            [
                Paragraph(f"<b>Amount in Words:</b> {_esc(words)}", styles["words"]),
                Paragraph(_esc(footer_text).replace("\n", "<br/>"), styles["eoe"]),
            ],
        ],
        colWidths=[left_sum_w, right_sum_w],
    )
    summary_box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("LINEAFTER", (0, 0), (0, 0), 0.6, BORDER_STRONG),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )

    sig_table = _build_signature_block(hotel_name, settings, styles, usable_width, classic_labels=True)
    pay_block = _build_payment_receipt_block(bill, settings, totals, styles, usable_width)

    story.append(KeepTogether([summary_box, Spacer(1, 6), sig_table, Spacer(1, 6), pay_block]))
    return story


def _build_modern_page1(
    bill: dict[str, Any],
    settings: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    usable_width: float,
) -> list[Any]:
    story: list[Any] = []
    hotel_name = str(settings.get("hotel_name", "")).strip() or "Hotel"
    address = str(settings.get("address", "")).strip()
    phones = str(settings.get("phones", "")).strip()
    email = str(settings.get("email", "")).strip()
    website = str(settings.get("website", "")).strip()
    hotel_gstin = str(settings.get("gstin", "")).strip()
    hsn_default = str(settings.get("hsn_code", "9963")).strip() or "9963"
    footer_text = str(settings.get("footer_text", "E. & O.E.")).strip() or "E. & O.E."

    logo_img = _image_from_bytes(settings.get("logo_data"), max_w=82.0, max_h=52.0)
    hotel_info_parts: list[str] = []
    if address:
        hotel_info_parts.append(_esc(address).replace("\n", "<br/>"))
    contact_line = []
    if phones:
        contact_line.append(f"Ph: {_esc(phones)}")
    if email:
        contact_line.append(f"Email: {_esc(email)}")
    if contact_line:
        hotel_info_parts.append(" | ".join(contact_line))
    web_gst_line = []
    if website:
        web_gst_line.append(f"Web: {_esc(website)}")
    if hotel_gstin:
        web_gst_line.append(f"<b>GSTIN: {_esc(hotel_gstin)}</b>")
    if web_gst_line:
        hotel_info_parts.append(" | ".join(web_gst_line))

    hotel_block: list[Any] = [
        _text_flowable(hotel_name, styles["hotel_name"], usable_width - 230, bold=True)
    ]
    if hotel_info_parts:
        hotel_block.append(Paragraph("<br/>".join(hotel_info_parts), styles["hotel_meta"]))

    inv_date_disp = format_display_date(str(bill.get("bill_date", "")))
    is_cancelled = str(bill.get("status", "")).strip() == "Cancelled"
    voucher_heading = "CANCELLATION VOUCHER" if is_cancelled else "BOOKING VOUCHER"
    title_badge = Table(
        [
            [Paragraph(voucher_heading, styles["voucher_title"])],
            [Paragraph(f"SAC / HSN: {_esc(hsn_default)} | {inv_date_disp}", styles["voucher_sub"])],
        ],
        colWidths=[136],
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
        header_table = Table([[logo_img, hotel_block, title_badge]], colWidths=[90, usable_width - 90 - 142, 142])
        h_cmds = [
            ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, 0), "CENTER"),
            ("ALIGN", (2, 0), (2, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]
    else:
        header_table = Table([[hotel_block, title_badge]], colWidths=[usable_width - 142, 142])
        h_cmds = [
            ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]
    header_table.setStyle(TableStyle(h_cmds))
    story.append(header_table)
    story.append(Spacer(1, 7))

    left_w = usable_width * 0.53
    right_w = usable_width - left_w
    company_txt = str(bill.get("guest_company") or "").strip() or "-"
    co_gstin = str(bill.get("guest_gstin") or "").strip()
    co_state = str(bill.get("guest_state") or "").strip()
    gstin_state_disp = f"{co_gstin or '-'} ({co_state})" if co_state else (co_gstin or "-")
    booker_parts = [p for p in [str(bill.get("booker_contact") or "").strip(), str(bill.get("booker_email") or "").strip()] if p]
    booker_disp = " | ".join(booker_parts) or "-"
    guest_parts = [p for p in [str(bill.get("guest_contact") or "").strip(), str(bill.get("guest_email") or "").strip()] if p]
    guest_contact_disp = " | ".join(guest_parts) or "-"

    guest_rows = [
        [Paragraph("<b>BILL TO (COMPANY / AGENT)</b>", styles["th_left"]), ""],
        [Paragraph("Company", styles["label"]), _text_flowable(company_txt, styles["value_bold"], left_w - 86, bold=True)],
        [Paragraph("GSTIN / State", styles["label"]), Paragraph(_esc(gstin_state_disp), styles["value"])],
        [Paragraph("Booker", styles["label"]), _text_flowable(booker_disp, styles["value"], left_w - 86)],
    ]
    if str(bill.get("guest_address") or "").strip():
        guest_rows.append(
            [Paragraph("Address", styles["label"]), _text_flowable(bill.get("guest_address"), styles["value"], left_w - 86)]
        )
    guest_rows.extend(
        [
            [Paragraph("<b>LEAD GUEST</b>", styles["th_left"]), ""],
            [Paragraph("Guest Name", styles["label"]), _text_flowable(bill.get("guest_name", "-"), styles["value_bold"], left_w - 86, bold=True)],
            [Paragraph("Guest Contact", styles["label"]), _text_flowable(guest_contact_disp, styles["value"], left_w - 86)],
        ]
    )
    lead_hdr_idx = 5 if str(bill.get("guest_address") or "").strip() else 4
    guest_inner = Table(guest_rows, colWidths=[68, left_w - 82])
    guest_inner.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("BACKGROUND", (0, 0), (1, 0), HEADER_BG),
                ("SPAN", (0, lead_hdr_idx), (1, lead_hdr_idx)),
                ("BACKGROUND", (0, lead_hdr_idx), (1, lead_hdr_idx), HEADER_BG),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.0),
            ]
        )
    )

    invoice_rows = [
        [Paragraph("Invoice No", styles["label"]), Paragraph(_esc(bill.get("invoice_no", "")), styles["value_bold"])],
        [Paragraph("Invoice Date", styles["label"]), Paragraph(_esc(inv_date_disp), styles["value"])],
        [Paragraph("Register No", styles["label"]), Paragraph(_esc(bill.get("register_no") or "-"), styles["value"])],
        [Paragraph("Arrival Date", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("arrival_date", "")))), styles["value"])],
        [Paragraph("Departure Date", styles["label"]), Paragraph(_esc(format_display_date(str(bill.get("departure_date", "")))), styles["value"])],
        [Paragraph("Total Persons", styles["label"]), Paragraph(str(bill.get("total_persons", 1)), styles["value"])],
    ]
    invoice_inner = Table(invoice_rows, colWidths=[76, right_w - 90])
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

    computed_lines, computed_services, totals, gst_enabled, cgst_rate_bill, sgst_rate_bill = _compute_lines_and_totals(bill, settings)
    base_widths = [78, 28, 49, 49, 23, 44, 48, 22, 36, 48, 37, 37, 56]
    scale = usable_width / sum(base_widths)
    col_widths = [round(w * scale, 2) for w in base_widths]
    col_widths[-1] += round(usable_width - sum(col_widths), 2)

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
                _text_flowable(line.get("room_type") or "-", styles["td_left"], col_widths[0] - 4),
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
        room_table_data.append([Paragraph("No room lines added", styles["muted_center"])] + [""] * 12)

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
            Paragraph(format_inr(sum(l["taxable_amount"] for l in computed_lines)), styles["td_right_bold"]),
            Paragraph(format_inr(sum(l["cgst_amount"] for l in computed_lines)), styles["td_right_bold"]),
            Paragraph(format_inr(sum(l["sgst_amount"] for l in computed_lines)), styles["td_right_bold"]),
            Paragraph(format_inr(sum(l["line_total"] for l in computed_lines)), styles["td_right_bold"]),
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

    svc_table = _build_services_table(computed_services, styles, usable_width, gst_enabled)
    if svc_table is not None:
        story.append(svc_table)
        story.append(Spacer(1, 7))

    meal_plan = str(bill.get("meal_plan") or "-").strip()
    notes = str(bill.get("notes") or "-").strip()
    if is_cancelled and float(bill.get("cancellation_charge", 0.0)) > 0:
        c_note = str(bill.get("cancellation_note") or "").strip()
        notes = f"Cancellation Charge: ₹ {format_inr(float(bill['cancellation_charge']))}" + (f" ({c_note})" if c_note else "") + (f"\n{notes}" if notes != "-" else "")
    amount_words = amount_in_words_indian(totals["grand_total"])

    left_summary_w = usable_width * 0.58
    right_summary_w = usable_width - left_summary_w

    left_inner = Table(
        [
            [Paragraph("Meal Plan", styles["label"]), _text_flowable(meal_plan, styles["value_bold"], left_summary_w - 88, bold=True)],
            [Paragraph("Notes", styles["label"]), _text_flowable(notes, styles["value"], left_summary_w - 88)],
            [Paragraph("Amount in Words", styles["label"]), Paragraph(_esc(amount_words), styles["words"])],
        ],
        colWidths=[76, left_summary_w - 88],
    )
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

    cgst_lbl = f"CGST ({cgst_rate_bill:g}%)" if gst_enabled else "CGST (Off)"
    sgst_lbl = f"SGST ({sgst_rate_bill:g}%)" if gst_enabled else "SGST (Off)"
    totals_rows: list[list[Any]] = []
    if totals["discount_amount"] > 0:
        totals_rows.append(
            [Paragraph("Sub-Total", styles["value"]), Paragraph(f"₹ {format_inr(totals['subtotal_before_discount'])}", styles["td_right"])]
        )
        totals_rows.append(
            [Paragraph("Discount", styles["value"]), Paragraph(f"- ₹ {format_inr(totals['discount_amount'])}", styles["td_right"])]
        )
    totals_rows.extend(
        [
            [Paragraph("Total Before Tax", styles["value"]), Paragraph(f"₹ {format_inr(totals['total_before_tax'])}", styles["td_right"])],
            [Paragraph(cgst_lbl, styles["value"]), Paragraph(f"₹ {format_inr(totals['total_cgst'])}", styles["td_right"])],
            [Paragraph(sgst_lbl, styles["value"]), Paragraph(f"₹ {format_inr(totals['total_sgst'])}", styles["td_right"])],
            [Paragraph("Total GST Amount", styles["value_bold"]), Paragraph(f"₹ {format_inr(totals['gst_amount'])}", styles["td_right_bold"])],
        ]
    )
    if abs(totals["round_off"]) > 0.0001:
        sign = "+" if totals["round_off"] >= 0 else "-"
        totals_rows.append(
            [Paragraph("Round Off", styles["value"]), Paragraph(f"{sign} ₹ {format_inr(abs(totals['round_off']))}", styles["td_right"])]
        )
    totals_rows.append(
        [Paragraph("<b>Grand Total</b>", styles["value_bold"]), Paragraph(f"<b>₹ {format_inr(totals['grand_total'])}</b>", styles["td_right_bold"])]
    )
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

    summary_split = Table([[left_inner, totals_inner]], colWidths=[left_summary_w, right_summary_w])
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

    eoe_para = Paragraph(_esc(footer_text).replace("\n", "<br/>"), styles["eoe"])
    sig_table = _build_signature_block(hotel_name, settings, styles, usable_width, classic_labels=False)
    pay_table = _build_payment_receipt_block(bill, settings, totals, styles, usable_width)

    story.append(KeepTogether([summary_split, Spacer(1, 3), eoe_para, Spacer(1, 5), sig_table, Spacer(1, 7), pay_table]))
    return story


def generate_booking_voucher_pdf(
    bill: dict[str, Any],
    settings: dict[str, Any],
    output_path: Path | str,
    layout: str | None = None,
) -> Path:
    """Generate a multi-page BOOKING VOUCHER PDF (Classic or Modern + flowing Terms & Policy)."""
    reg_font, bold_font = ensure_pdf_fonts()
    styles = _build_styles(reg_font, bold_font)

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    usable_width = A4[0] - 32.0  # 16pt left/right margins (~563.27 pt)

    doc = SimpleDocTemplate(
        str(dest),
        pagesize=A4,
        leftMargin=16,
        rightMargin=16,
        topMargin=16,
        bottomMargin=34,
        title=f"Booking Voucher - {bill.get('invoice_no', '')}",
        author=settings.get("hotel_name", "HotelBilling"),
    )

    mode = (layout or str(settings.get("pdf_layout", "classic"))).strip().lower()
    if mode == "modern":
        story = _build_modern_page1(bill, settings, styles, usable_width)
    else:
        story = _build_classic_page1(bill, settings, styles, usable_width)

    # ------------------------------------------------------------------
    # TERMS & POLICY ('auto' | 'separate' | 'none')
    # ------------------------------------------------------------------
    hotel_name = str(settings.get("hotel_name", "")).strip() or "Hotel"
    terms_mode = str(settings.get("terms_mode", "auto") or "auto").strip().lower()
    if terms_mode not in ("auto", "separate", "none"):
        terms_mode = "auto"
    raw_terms = format_terms_text(str(settings.get("terms_policy", "") or ""), settings)

    if terms_mode == "separate":
        story.append(PageBreak())
        terms_header = Table(
            [
                [
                    _text_flowable(hotel_name, styles["box_head"], usable_width * 0.38, bold=True),
                    Paragraph("<b>TERMS &amp; POLICY</b>", styles["box_head"]),
                    Paragraph(f"Invoice No: <b>{_esc(bill.get('invoice_no', ''))}</b>", styles["td_right"]),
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
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(terms_header)
        story.append(Spacer(1, 8))
        story.extend(build_terms_flowables(raw_terms, styles, usable_width, compact=False))
    elif terms_mode == "auto" and raw_terms.strip():
        compact_head = Table(
            [[Paragraph("<b>TERMS &amp; POLICY</b>", styles["terms_compact_head_bar"])]],
            colWidths=[usable_width],
        )
        compact_head.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER_COLOR),
                    ("BACKGROUND", (0, 0), (-1, -1), HEADER_BG),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        compact_items = build_terms_flowables(raw_terms, styles, usable_width, compact=True)
        story.append(Spacer(1, 5))
        story.append(KeepTogether([compact_head, Spacer(1, 2.5), *compact_items]))

    inv_no = str(bill.get("invoice_no", ""))
    footer_note = str(settings.get("footer_text", "E. & O.E.")).strip()
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, hotel_name, inv_no, footer_note),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, hotel_name, inv_no, footer_note),
    )
    return dest


def generate_booking_voucher_qt_pdf(
    bill: dict[str, Any],
    settings: dict[str, Any],
    output_path: Path | str,
) -> Path:
    """Qt-based QTextDocument + QPrinter fallback PDF renderer for full complex-script shaping."""
    from PySide6 import QtCore, QtGui, QtPrintSupport

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    computed_lines, _computed_services, totals, gst_enabled, _, _ = _compute_lines_and_totals(bill, settings)
    hotel_name = escape(str(settings.get("hotel_name", "Hotel")))
    inv_no = escape(str(bill.get("invoice_no", "")))
    guest_name = escape(str(bill.get("guest_name", "")))
    raw_terms = format_terms_text(str(settings.get("terms_policy", "") or ""), settings)
    terms_mode = str(settings.get("terms_mode", "auto") or "auto").strip().lower()
    if terms_mode not in ("auto", "separate", "none"):
        terms_mode = "auto"
    terms_html = "<br/>".join(escape(line) for line in raw_terms.splitlines())
    terms_section_html = ""
    if terms_mode == "separate":
        terms_section_html = f'<div style="page-break-before: always;"><h3>TERMS &amp; POLICY</h3><p>{terms_html or "No terms and policy configured."}</p></div>'
    elif terms_mode == "auto" and raw_terms.strip():
        terms_section_html = f'<div style="margin-top:8px; font-size:7pt; line-height:9.2pt;"><b>TERMS &amp; POLICY</b><br/>{terms_html}</div>'

    rows_html = ""
    for idx, line in enumerate(computed_lines, start=1):
        rows_html += (
            f"<tr><td>{idx}</td><td>{escape(str(line.get('room_type', '')))}</td>"
            f"<td>{escape(str(line.get('hsn_code', '')))}</td>"
            f"<td>{_fmt_days(float(line.get('days', 1)))}</td>"
            f"<td align='right'>₹ {format_inr(float(line.get('line_total', 0.0)))}</td></tr>"
        )

    html = f"""
    <html><body style="font-family: 'Noto Sans', sans-serif; font-size: 9pt;">
    <h2 style="margin:0; color:#1E3A5F;">{hotel_name} — BOOKING VOUCHER</h2>
    <p><b>Invoice No:</b> {inv_no} &nbsp; | &nbsp; <b>Date:</b> {escape(format_display_date(str(bill.get('bill_date', ''))))}</p>
    <p><b>Guest Name:</b> {guest_name} &nbsp; | &nbsp; <b>Contact:</b> {escape(str(bill.get('guest_contact', '')))}</p>
    <table border="1" cellspacing="0" cellpadding="4" width="100%">
      <tr bgcolor="#F1F5F9"><th>No</th><th>Room Type</th><th>HSN</th><th>Days</th><th>Line Total</th></tr>
      {rows_html}
    </table>
    <p><b>Grand Total:</b> ₹ {format_inr(totals['grand_total'])} ({escape(amount_in_words_indian(totals['grand_total']))})</p>
    <p><b>Balance Due:</b> ₹ {format_inr(totals['balance_due'])}</p>
    {terms_section_html}
    </body></html>
    """

    printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(dest))
    printer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A4))

    doc = QtGui.QTextDocument()
    doc.setHtml(html)
    doc.print_(printer)
    return dest


def generate_payment_receipt_pdf(
    bill: dict[str, Any],
    payment: dict[str, Any],
    payment_index: int,
    settings: dict[str, Any],
    output_path: Path | str,
) -> Path:
    """Generate a single-payment Payment Receipt PDF."""
    reg_font, bold_font = ensure_pdf_fonts()
    styles = _build_styles(reg_font, bold_font)
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    usable_width = A4[0] - 32.0

    doc = SimpleDocTemplate(
        str(dest),
        pagesize=A4,
        leftMargin=16,
        rightMargin=16,
        topMargin=24,
        bottomMargin=34,
        title=f"Payment Receipt - {bill.get('invoice_no', '')}",
        author=settings.get("hotel_name", "HotelBilling"),
    )

    hotel_name = str(settings.get("hotel_name", "")).strip() or "Hotel"
    address = str(settings.get("address", "")).strip()
    phones = str(settings.get("phones", "")).strip()
    logo_img = _image_from_bytes(settings.get("logo_data"), max_w=76.0, max_h=48.0)

    header_block: list[Any] = [
        _text_flowable(hotel_name, styles["hotel_name"], usable_width - 210, bold=True)
    ]
    if address or phones:
        meta = " | ".join(p for p in [address.replace("\n", ", "), phones] if p)
        header_block.append(Paragraph(_esc(meta), styles["hotel_meta"]))

    badge = Table([[Paragraph("PAYMENT RECEIPT", styles["voucher_title"])]], colWidths=[132])
    badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), NAVY),
                ("TOPPADDING", (0, 0), (0, 0), 7),
                ("BOTTOMPADDING", (0, 0), (0, 0), 7),
            ]
        )
    )
    hdr_cells = [logo_img if logo_img is not None else "", header_block, badge]
    hdr = Table([hdr_cells], colWidths=[84, usable_width - 84 - 136, 136])
    hdr.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, BORDER_STRONG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    amt = float(payment.get("amount", 0.0))
    receipt_no = f"{bill.get('invoice_no', '')}-R{payment_index}"
    ref_val = str(payment.get("reference") or "").strip()
    if payment.get("is_advance"):
        ref_disp = f"Advance ({ref_val})" if ref_val else "Advance"
    else:
        ref_disp = ref_val or "-"
    body_rows = [
        [Paragraph("Receipt No", styles["label"]), Paragraph(_esc(receipt_no), styles["value_bold"])],
        [Paragraph("Invoice No", styles["label"]), Paragraph(_esc(bill.get("invoice_no", "")), styles["value_bold"])],
        [Paragraph("Received From", styles["label"]), _text_flowable(bill.get("guest_company") or bill.get("guest_name", "-"), styles["value_bold"], usable_width - 140, bold=True)],
        [Paragraph("Lead Guest", styles["label"]), _text_flowable(bill.get("guest_name", "-"), styles["value"], usable_width - 140)],
        [Paragraph("Payment Date", styles["label"]), Paragraph(_esc(format_display_date(str(payment.get("payment_date", "")))), styles["value"])],
        [Paragraph("Payment Mode", styles["label"]), Paragraph(_esc(payment.get("payment_type", "Cash")), styles["value"])],
        [Paragraph("Reference", styles["label"]), Paragraph(_esc(ref_disp), styles["value"])],
        [Paragraph("Amount Received", styles["label"]), Paragraph(f"<b>₹ {format_inr(amt)}</b>", styles["value_bold"])],
        [Paragraph("Amount in Words", styles["label"]), Paragraph(_esc(amount_in_words_indian(amt)), styles["words"])],
        [Paragraph("Invoice Grand Total", styles["label"]), Paragraph(f"₹ {format_inr(float(bill.get('grand_total', 0.0)))}", styles["value"])],
        [Paragraph("Remaining Balance", styles["label"]), Paragraph(f"<b>₹ {format_inr(float(bill.get('balance_due', 0.0)))}</b>", styles["value_bold"])],
    ]
    body_tbl = Table(body_rows, colWidths=[125, usable_width - 125])
    body_tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_STRONG),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_COLOR),
                ("BACKGROUND", (0, 7), (-1, 7), HEADER_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    sig_tbl = _build_signature_block(hotel_name, settings, styles, usable_width, classic_labels=True)

    story = [hdr, Spacer(1, 10), body_tbl, Spacer(1, 14), sig_tbl]
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, hotel_name, str(bill.get("invoice_no", "")), str(settings.get("footer_text", "E. & O.E."))),
    )
    return dest
