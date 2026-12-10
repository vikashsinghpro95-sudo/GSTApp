"""Formatting, Indian currency/words, GSTIN/contact validation, slabs, and billing math."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

BILL_STATUSES = ("Draft", "Confirmed", "Checked-in", "Checked-out", "Cancelled")
_INVOICE_NO_RE = re.compile(r"^[A-Za-z0-9/-]{1,16}$")
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+\-\s()]{7,18}$")

INDIAN_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman & Diu",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

DEFAULT_GST_SLABS: list[dict[str, float]] = [
    {"min_rate": 0.0, "max_rate": 1000.0, "gst_rate": 0.0},
    {"min_rate": 1000.01, "max_rate": 7500.0, "gst_rate": 12.0},
    {"min_rate": 7500.01, "max_rate": 9999999.0, "gst_rate": 18.0},
]

DEFAULT_CANCELLATION_TIERS: list[dict[str, Any]] = [
    {"min_days": 31, "max_days": 9999, "charge_percent": 0.0, "label": "More than 30 days prior (Free)"},
    {"min_days": 15, "max_days": 30, "charge_percent": 50.0, "label": "15 to 30 days prior (50%)"},
    {"min_days": 0, "max_days": 14, "charge_percent": 100.0, "label": "Less than 15 days prior (100%)"},
]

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


def _dec(val: Any) -> Decimal:
    return Decimal(str(val if val not in (None, "") else 0))


def round_money(val: Any) -> float:
    """Round monetary amount cleanly to 2 decimal places using ROUND_HALF_UP."""
    return float(_dec(val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round_dec(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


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
    is_negative = _dec(amount) < 0
    total_paise = int((abs(_dec(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    rupees, paise = divmod(total_paise, 100)

    prefix = "Minus " if is_negative and total_paise > 0 else ""
    rupee_words = integer_to_indian_words(rupees)

    if paise > 0:
        paise_words = _two_digits_words(paise)
        return f"{prefix}Rupees {rupee_words} and {paise_words} Paise Only"
    return f"{prefix}Rupees {rupee_words} Only"


def format_inr(amount: float, decimals: int = 2) -> str:
    """Format a number using Indian digit grouping (1,28,350.00)."""
    quant = Decimal("1") if decimals == 0 else Decimal(f"0.{'0' * decimals}")
    dec_val = _dec(amount).quantize(quant, rounding=ROUND_HALF_UP)
    if dec_val == 0:
        dec_val = Decimal("0").quantize(quant)
    sign = "-" if dec_val < 0 else ""
    abs_val = abs(dec_val)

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


def validate_gstin(gstin: str) -> tuple[bool, str, str]:
    """Validate 15-char Indian GSTIN + checksum. Returns (is_valid, state_name, message)."""
    code = (gstin or "").strip().upper()
    if not code:
        return (True, "", "")
    state_name = INDIAN_STATE_CODES.get(code[:2], "")
    if not _GSTIN_RE.match(code):
        return (False, state_name, "GSTIN must be 15 alphanumeric characters (e.g. 27ABCDE1234F1Z5).")

    # Official GSTIN weighted Mod-36 checksum on first 14 chars
    total = 0
    for idx, ch in enumerate(code[:14]):
        val = _GSTIN_CHARS.index(ch)
        factor = 2 if (idx % 2) else 1
        prod = val * factor
        q, r = divmod(prod, 36)
        total += q + r
    check_val = (36 - (total % 36)) % 36
    expected_char = _GSTIN_CHARS[check_val]
    if code[14] != expected_char:
        return (False, state_name, f"GSTIN checksum digit mismatch (expected '{expected_char}').")
    if not state_name:
        return (False, "", f"Unknown GST state code '{code[:2]}'.")
    return (True, state_name, "")


def validate_contact_and_email(contact: str, email: str) -> list[str]:
    """Return non-blocking validation warnings for phone/email format."""
    warnings: list[str] = []
    c = (contact or "").strip()
    if c:
        digits = re.sub(r"\D", "", c)
        if not _PHONE_RE.match(c) or len(digits) < 7 or len(digits) > 15:
            warnings.append("Contact number looks unusual (expected 7-15 digits).")
    em = (email or "").strip()
    if em and not _EMAIL_RE.match(em):
        warnings.append("Email address format looks invalid.")
    return warnings


def lookup_gst_slab_rate(nightly_rate: float, slabs: Iterable[Mapping[str, Any]]) -> tuple[float, float] | None:
    """Return (cgst_rate, sgst_rate) for a nightly tariff from configured slabs, or None."""
    r = float(nightly_rate)
    for slab in slabs:
        lo = float(slab.get("min_rate", 0.0))
        hi = float(slab.get("max_rate", 0.0))
        if lo <= r <= hi:
            total_gst = max(0.0, float(slab.get("gst_rate", 0.0)))
            half = round_money(total_gst / 2.0)
            return (half, half)
    return None


def calculate_cancellation_charge(
    base_amount: float,
    arrival_date_iso: str,
    cancel_date_iso: str,
    tiers: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute cancellation fee from days prior to arrival and configurable tiers."""
    try:
        arr = parse_iso_date(arrival_date_iso)
        can = parse_iso_date(cancel_date_iso)
        days_before = max(0, (arr - can).days)
    except ValueError:
        days_before = 0

    matched_pct = 0.0
    matched_label = "Default (0%)"
    for tier in tiers:
        lo = int(tier.get("min_days", 0))
        hi = int(tier.get("max_days", 9999))
        if lo <= days_before <= hi:
            matched_pct = max(0.0, float(tier.get("charge_percent", 0.0)))
            matched_label = str(tier.get("label", f"{matched_pct:g}%"))
            break

    charge = round_money(_dec(base_amount) * _dec(matched_pct) / Decimal("100"))
    return {
        "days_before": days_before,
        "charge_percent": matched_pct,
        "tier_label": matched_label,
        "charge_amount": charge,
    }


def build_whatsapp_url(phone: str, message: str) -> str:
    """Build a https://wa.me/<digits>?text=... deep link."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits  # Default Indian country code for 10-digit mobile numbers
    query = urlencode({"text": message})
    if digits:
        return f"https://wa.me/{digits}?{query}"
    return f"https://wa.me/?{query}"


def get_financial_year_label(target_date: date | None = None) -> str:
    """Return Indian Financial Year prefix label like '2026-27/' (resets 1 April)."""
    d = target_date or date.today()
    start_year = d.year if d.month >= 4 else d.year - 1
    end_short = str((start_year + 1) % 100).zfill(2)
    return f"{start_year}-{end_short}/"


def get_financial_year_range(ref: date | int | None = None) -> tuple[str, str]:
    """Return (YYYY-04-01, YYYY+1-03-31) ISO bounds for an Indian Financial Year."""
    if isinstance(ref, int) and not isinstance(ref, bool):
        start_year = ref
    else:
        d = ref if isinstance(ref, date) else date.today()
        start_year = d.year if d.month >= 4 else d.year - 1
    return (f"{start_year}-04-01", f"{start_year + 1}-03-31")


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
    """Compute all derived financial fields for a single room line using Decimal ROUND_HALF_UP."""
    clean_days = max(Decimal("0"), _dec(days))
    clean_rate = max(Decimal("0"), _dec(rate))
    clean_bed_amt = max(Decimal("0"), _dec(extra_bed_amount))

    amount = _round_dec(clean_days * clean_rate)
    taxable_amount = _round_dec(amount + clean_bed_amt)

    if gst_enabled:
        cgst_r = max(Decimal("0"), _dec(cgst_rate)) / Decimal("100")
        sgst_r = max(Decimal("0"), _dec(sgst_rate)) / Decimal("100")
        cgst_amount = _round_dec(taxable_amount * cgst_r)
        sgst_amount = _round_dec(taxable_amount * sgst_r)
    else:
        cgst_amount = Decimal("0.00")
        sgst_amount = Decimal("0.00")

    line_total = _round_dec(taxable_amount + cgst_amount + sgst_amount)
    return {
        "amount": float(amount),
        "taxable_amount": float(taxable_amount),
        "cgst_amount": float(cgst_amount),
        "sgst_amount": float(sgst_amount),
        "line_total": float(line_total),
    }


def calculate_service_line(
    *,
    qty: float,
    rate: float,
    gst_enabled: bool,
    gst_rate: float,
) -> dict[str, float]:
    """Compute derived financial fields for an additional service line."""
    clean_qty = max(Decimal("0"), _dec(qty))
    clean_rate = max(Decimal("0"), _dec(rate))
    amount = _round_dec(clean_qty * clean_rate)
    if gst_enabled:
        half_pct = max(Decimal("0"), _dec(gst_rate)) / Decimal("200")
        cgst_amount = _round_dec(amount * half_pct)
        sgst_amount = _round_dec(amount * half_pct)
    else:
        cgst_amount = Decimal("0.00")
        sgst_amount = Decimal("0.00")
    line_total = _round_dec(amount + cgst_amount + sgst_amount)
    return {
        "amount": float(amount),
        "cgst_amount": float(cgst_amount),
        "sgst_amount": float(sgst_amount),
        "line_total": float(line_total),
    }


def calculate_bill_totals(
    lines: Iterable[Mapping[str, Any]],
    payments: Iterable[Mapping[str, Any]],
    *,
    service_lines: Iterable[Mapping[str, Any]] = (),
    discount_type: str = "none",
    discount_value: float = 0.0,
    round_off_enabled: bool = False,
) -> dict[str, float]:
    """Compute bill-level totals, discount, round-off, and balance due with Decimal precision."""
    room_list = list(lines)
    svc_list = list(service_lines)

    sub_taxable = sum((_dec(l.get("taxable_amount", 0.0)) for l in room_list), Decimal("0.00"))
    sub_taxable += sum((_dec(s.get("amount", 0.0)) for s in svc_list), Decimal("0.00"))
    sub_taxable = _round_dec(sub_taxable)

    raw_cgst = sum((_dec(l.get("cgst_amount", 0.0)) for l in room_list), Decimal("0.00"))
    raw_cgst += sum((_dec(s.get("cgst_amount", 0.0)) for s in svc_list), Decimal("0.00"))
    raw_sgst = sum((_dec(l.get("sgst_amount", 0.0)) for l in room_list), Decimal("0.00"))
    raw_sgst += sum((_dec(s.get("sgst_amount", 0.0)) for s in svc_list), Decimal("0.00"))

    d_type = (discount_type or "none").strip().lower()
    d_val = max(Decimal("0"), _dec(discount_value))
    if d_type == "percent" and sub_taxable > 0:
        d_pct = min(Decimal("100"), d_val)
        discount_amount = _round_dec(sub_taxable * d_pct / Decimal("100"))
    elif d_type == "fixed" and sub_taxable > 0:
        discount_amount = min(sub_taxable, _round_dec(d_val))
    else:
        discount_amount = Decimal("0.00")

    total_before_tax = _round_dec(sub_taxable - discount_amount)

    if sub_taxable > 0 and discount_amount > 0:
        ratio = total_before_tax / sub_taxable
        total_cgst = _round_dec(raw_cgst * ratio)
        total_sgst = _round_dec(raw_sgst * ratio)
    else:
        total_cgst = _round_dec(raw_cgst)
        total_sgst = _round_dec(raw_sgst)

    gst_amount = _round_dec(total_cgst + total_sgst)
    unrounded_grand = _round_dec(total_before_tax + gst_amount)

    if round_off_enabled:
        rounded_grand = unrounded_grand.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        round_off = _round_dec(rounded_grand - unrounded_grand)
        grand_total = _round_dec(rounded_grand)
    else:
        round_off = Decimal("0.00")
        grand_total = unrounded_grand

    total_paid = _round_dec(sum((_dec(p.get("amount", 0.0)) for p in payments), Decimal("0.00")))
    balance_due = _round_dec(grand_total - total_paid)

    return {
        "subtotal_before_discount": float(sub_taxable),
        "discount_amount": float(discount_amount),
        "total_before_tax": float(total_before_tax),
        "total_cgst": float(total_cgst),
        "total_sgst": float(total_sgst),
        "gst_amount": float(gst_amount),
        "round_off": float(round_off),
        "grand_total": float(grand_total),
        "total_paid": float(total_paid),
        "balance_due": float(balance_due),
    }


def calculate_extra_bed_amount(
    qty: int,
    days: float,
    rate: float,
    per_night: bool = True,
) -> float:
    """Calculate extra bed charge cleanly with Decimal ROUND_HALF_UP."""
    q = max(0, int(qty))
    r = max(Decimal("0"), _dec(rate))
    if q == 0 or r == 0:
        return 0.0
    if per_night:
        d = max(Decimal("0"), _dec(days))
        return float(_round_dec(Decimal(q) * d * r))
    return float(_round_dec(Decimal(q) * r))


def format_terms_text(raw_terms: str, settings: Mapping[str, Any]) -> str:
    """Resolve dynamic placeholders such as {gst_note} in Terms & Policy text."""
    text = raw_terms or ""
    if "{" not in text:
        return text

    gst_on = bool(settings.get("gst_enabled", 1))
    use_slabs = bool(settings.get("use_tariff_slabs", 0))
    cgst = float(settings.get("cgst_rate", 2.5))
    sgst = float(settings.get("sgst_rate", 2.5))
    total_gst = cgst + sgst

    if not gst_on:
        gst_note = "Taxes: No GST charged (exempted / non-GST billing)."
    elif use_slabs:
        gst_note = "Taxes: GST is applied as per room tariff slabs under prevailing government tax regulations."
    else:
        gst_note = (
            f"Taxes: GST @ {total_gst:g}% (CGST {cgst:g}% + SGST {sgst:g}%) "
            "applies as per prevailing government tax regulations."
        )

    replacements = {
        "gst_note": gst_note,
        "hotel_name": str(settings.get("hotel_name", "")).strip() or "Hotel",
        "checkin_time": str(settings.get("default_checkin_time", "12:00 PM")).strip() or "12:00 PM",
        "checkout_time": str(settings.get("default_checkout_time", "10:00 AM")).strip() or "10:00 AM",
        "cgst_rate": f"{cgst:g}%",
        "sgst_rate": f"{sgst:g}%",
        "gst_rate": f"{total_gst:g}%",
        "extra_bed_rate": format_inr(float(settings.get("extra_bed_rate", 0.0))),
    }

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1)
        return replacements.get(key, match.group(0))

    return re.sub(r"\{([a-zA-Z0-9_]+)\}", _sub, text)


def lookup_seasonal_rate(
    room_type: str,
    target_date_iso: str,
    seasonal_tariffs: Iterable[Mapping[str, Any]],
    default_rate: float,
) -> float:
    """Return nightly rate from seasonal_tariffs for target_date_iso, else default_rate."""
    rt_norm = (room_type or "").strip().lower()
    d_str = (target_date_iso or "")[:10]
    if not d_str:
        return float(default_rate)

    wildcard_rate: float | None = None
    for row in seasonal_tariffs:
        start_d = str(row.get("start_date", ""))[:10]
        end_d = str(row.get("end_date", ""))[:10]
        if not start_d or not end_d or not (start_d <= d_str <= end_d):
            continue
        row_rt = str(row.get("room_type", "")).strip().lower()
        rate = max(0.0, float(row.get("nightly_rate", default_rate)))
        if row_rt == rt_norm and rt_norm:
            return rate
        if row_rt in ("", "*") and wildcard_rate is None:
            wildcard_rate = rate

    return wildcard_rate if wildcard_rate is not None else float(default_rate)


def split_stay_by_seasons(
    room_type: str,
    hsn_code: str,
    checkin_datetime: str,
    checkout_datetime: str,
    seasonal_tariffs: Iterable[Mapping[str, Any]],
    default_rate: float,
    default_checkin_time: str = "12:00 PM",
) -> list[dict[str, Any]]:
    """Split a stay into contiguous room lines if nightly seasonal rates differ across dates."""
    tariffs = list(seasonal_tariffs)
    ci_dt = parse_iso_datetime(checkin_datetime)
    co_dt = parse_iso_datetime(checkout_datetime)
    ci_date = ci_dt.date()
    co_date = co_dt.date()
    nights = (co_date - ci_date).days

    if nights <= 1 or not tariffs:
        rate = lookup_seasonal_rate(room_type, ci_date.isoformat(), tariffs, default_rate)
        return [
            {
                "room_type": room_type,
                "hsn_code": hsn_code,
                "checkin_datetime": checkin_datetime,
                "checkout_datetime": checkout_datetime,
                "days": float(calculate_stay_days(checkin_datetime, checkout_datetime)),
                "rate": rate,
            }
        ]

    from datetime import timedelta

    ci_h, ci_m = parse_time_12h(default_checkin_time)
    co_time_str = co_dt.strftime("%H:%M")

    # Determine rate per night
    night_rates: list[tuple[date, float]] = []
    for offset in range(nights):
        d = ci_date + timedelta(days=offset)
        r = lookup_seasonal_rate(room_type, d.isoformat(), tariffs, default_rate)
        night_rates.append((d, r))

    segments: list[dict[str, Any]] = []
    seg_start_d, seg_rate = night_rates[0]
    seg_count = 1

    def _flush(start_d: date, count: int, rate: float, is_first: bool, is_last: bool) -> dict[str, Any]:
        end_d = start_d + timedelta(days=count)
        start_str = checkin_datetime if is_first else f"{start_d.isoformat()} {ci_h:02d}:{ci_m:02d}"
        end_str = checkout_datetime if is_last else f"{end_d.isoformat()} {co_time_str}"
        return {
            "room_type": room_type,
            "hsn_code": hsn_code,
            "checkin_datetime": start_str,
            "checkout_datetime": end_str,
            "days": float(count),
            "rate": rate,
        }

    for idx in range(1, len(night_rates)):
        d, r = night_rates[idx]
        if abs(r - seg_rate) < 0.0001:
            seg_count += 1
        else:
            segments.append(_flush(seg_start_d, seg_count, seg_rate, len(segments) == 0, False))
            seg_start_d = d
            seg_rate = r
            seg_count = 1

    segments.append(_flush(seg_start_d, seg_count, seg_rate, len(segments) == 0, True))
    return segments
