"""Formatting, Indian currency/words, date math, and billing calculation utilities."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Iterable, Mapping, Any

BILL_STATUSES = ("Draft", "Confirmed", "Checked-in", "Checked-out", "Cancelled")
_INVOICE_NO_RE = re.compile(r"^[A-Za-z0-9/-]{1,16}$")


_ONES = [
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]

_TENS = [
    "",
    "",
    "Twenty",
    "Thirty",
    "Forty",
    "Fifty",
    "Sixty",
    "Seventy",
    "Eighty",
    "Ninety",
]


def _two_digits_words(n: int) -> str:
    if n <= 0:
        return ""
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return f"{_TENS[tens]} {_ONES[ones]}".strip()


def _three_digits_words(n: int) -> str:
    hundreds, rem = divmod(n, 100)
    parts: list[str] = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rem:
        parts.append(_two_digits_words(rem))
    return " ".join(parts)


def integer_to_indian_words(n: int) -> str:
    """Convert a non-negative integer into Indian numbering words."""
    if n == 0:
        return "Zero"

    parts: list[str] = []

    # Handle numbers >= 100 Crore cleanly if ever encountered
    crore, rem = divmod(n, 10_000_000)
    if crore:
        if crore >= 100:
            parts.append(f"{integer_to_indian_words(crore)} Crore")
        else:
            parts.append(f"{_two_digits_words(crore)} Crore")

    lakh, rem = divmod(rem, 100_000)
    if lakh:
        parts.append(f"{_two_digits_words(lakh)} Lakh")

    thousand, rem = divmod(rem, 1_000)
    if thousand:
        parts.append(f"{_two_digits_words(thousand)} Thousand")

    if rem:
        parts.append(_three_digits_words(rem))

    return " ".join(p for p in parts if p).strip()


def amount_in_words_indian(amount: float) -> str:
    """Format an INR amount in words, e.g. 'Rupees Twenty Eight Thousand Three Hundred Fifty Only'."""
    is_negative = amount < 0
    total_paise = int(round(abs(float(amount)) * 100))
    rupees, paise = divmod(total_paise, 100)

    prefix = "Minus " if is_negative and total_paise > 0 else ""
    rupee_words = integer_to_indian_words(rupees)

    if paise > 0:
        paise_words = _two_digits_words(paise)
        return f"{prefix}Rupees {rupee_words} and {paise_words} Paise Only"
    return f"{prefix}Rupees {rupee_words} Only"


def format_inr(amount: float, decimals: int = 2) -> str:
    """Format a number using Indian digit grouping (1,28,350.00)."""
    val = round(float(amount), decimals)
    if abs(val) < (0.5 * (10 ** -decimals)):
        val = 0.0
    sign = "-" if val < 0 else ""
    abs_val = abs(val)

    formatted = f"{abs_val:.{decimals}f}"
    if "." in formatted:
        int_part, dec_part = formatted.split(".")
    else:
        int_part, dec_part = formatted, ""

    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped_int = ",".join(reversed(groups)) + "," + last3
    else:
        grouped_int = int_part

    if decimals > 0:
        return f"{sign}{grouped_int}.{dec_part}"
    return f"{sign}{grouped_int}"


def format_invoice_number(prefix: str, number: int, padding: int = 5) -> str:
    """Format an invoice number like '037-00813'."""
    num_str = str(max(0, int(number))).zfill(max(1, int(padding)))
    return f"{prefix}{num_str}"


def validate_invoice_no(invoice_no: str) -> str:
    """Validate invoice number: non-empty, max 16 chars, letters/digits/'-'/'/' only."""
    cleaned = (invoice_no or "").strip()
    if not cleaned:
        raise ValueError("Invoice number is required.")
    if len(cleaned) > 16:
        raise ValueError("Invoice number must be at most 16 characters.")
    if not _INVOICE_NO_RE.match(cleaned):
        raise ValueError(
            "Invoice number may only contain letters, digits, '-' and '/' (max 16 characters)."
        )
    return cleaned


def parse_iso_date(value: str) -> date:
    """Parse YYYY-MM-DD date string safely."""
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def parse_iso_datetime(value: str) -> datetime:
    """Parse YYYY-MM-DD HH:MM datetime string safely."""
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"Invalid datetime string: {value!r}")


def format_display_date(value: str) -> str:
    """Convert YYYY-MM-DD to DD-MM-YYYY for UI and PDF display."""
    if not value:
        return ""
    try:
        return parse_iso_date(value).strftime("%d-%m-%Y")
    except ValueError:
        return value


def format_display_datetime(value: str) -> tuple[str, str]:
    """Convert YYYY-MM-DD HH:MM to ('DD-MM-YYYY', '12:00 PM')."""
    if not value:
        return ("", "")
    try:
        dt = parse_iso_datetime(value)
        return (dt.strftime("%d-%m-%Y"), dt.strftime("%I:%M %p"))
    except ValueError:
        return (value, "")


def parse_time_12h(time_str: str) -> tuple[int, int]:
    """Parse '12:00 PM' or '14:30' into (hour_24, minute)."""
    text = (time_str or "").strip()
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
        try:
            t = datetime.strptime(text.upper(), fmt)
            return (t.hour, t.minute)
        except ValueError:
            continue
    return (12, 0)


def calculate_stay_days(checkin_iso: str, checkout_iso: str) -> int:
    """Compute stay days from check-in and check-out dates (minimum 1 day)."""
    try:
        ci = parse_iso_datetime(checkin_iso).date()
        co = parse_iso_datetime(checkout_iso).date()
        return max(1, (co - ci).days)
    except ValueError:
        return 1


def calculate_room_line(
    *,
    days: float,
    rate: float,
    extra_bed_amount: float,
    gst_enabled: bool,
    cgst_rate: float,
    sgst_rate: float,
) -> dict[str, float]:
    """Compute all derived financial fields for a single room line."""
    clean_days = max(0.0, float(days))
    clean_rate = max(0.0, float(rate))
    clean_bed_amt = max(0.0, float(extra_bed_amount))

    amount = round(clean_days * clean_rate, 2)
    taxable_amount = round(amount + clean_bed_amt, 2)

    if gst_enabled:
        cgst_amount = round(taxable_amount * (max(0.0, float(cgst_rate)) / 100.0), 2)
        sgst_amount = round(taxable_amount * (max(0.0, float(sgst_rate)) / 100.0), 2)
    else:
        cgst_amount = 0.0
        sgst_amount = 0.0

    line_total = round(taxable_amount + cgst_amount + sgst_amount, 2)
    return {
        "amount": amount,
        "taxable_amount": taxable_amount,
        "cgst_amount": cgst_amount,
        "sgst_amount": sgst_amount,
        "line_total": line_total,
    }


def calculate_bill_totals(
    lines: Iterable[Mapping[str, Any]],
    payments: Iterable[Mapping[str, Any]],
) -> dict[str, float]:
    """Compute bill-level totals and balance due from room lines and payments."""
    total_before_tax = round(sum(float(line.get("taxable_amount", 0.0)) for line in lines), 2)
    total_cgst = round(sum(float(line.get("cgst_amount", 0.0)) for line in lines), 2)
    total_sgst = round(sum(float(line.get("sgst_amount", 0.0)) for line in lines), 2)
    gst_amount = round(total_cgst + total_sgst, 2)
    grand_total = round(total_before_tax + gst_amount, 2)
    total_paid = round(sum(float(p.get("amount", 0.0)) for p in payments), 2)
    balance_due = round(grand_total - total_paid, 2)

    return {
        "total_before_tax": total_before_tax,
        "total_cgst": total_cgst,
        "total_sgst": total_sgst,
        "gst_amount": gst_amount,
        "grand_total": grand_total,
        "total_paid": total_paid,
        "balance_due": balance_due,
    }
