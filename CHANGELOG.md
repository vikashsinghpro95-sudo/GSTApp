# Changelog

## [1.1.0] - 2026-12-10

### Phase 0 - Terms Placement & Single-Page Fit (Schema v6)
- Added `settings.terms_mode` (`'auto' | 'separate' | 'none'`, default `'auto'`) with Settings UI dropdown (`Terms Placement on Voucher PDF`).
- In `'auto'` mode, Terms & Policy render compact (`7pt`, `9.2` leading) inside `KeepTogether` directly after the bill with no forced `PageBreak()`, keeping typical 1-room vouchers on 1 page while moving longer terms or 45-room invoices cleanly to subsequent pages.
- Combined summary/totals, `E. & O.E.`, signature boxes, and Payment Receipt into one `KeepTogether` block.

### Phase 1 - Blockers, Startup Safety & Logging
- Replaced raw SQLite context usage with a `@contextmanager` (`Database.connect()`) that commits/rolls back and always closes connections (`busy_timeout=10000`, `synchronous=NORMAL`).
- Preserved original `bill_date` when editing existing bills.
- Used unique temporary PDF files in preview/print and explicitly closed `QPdfDocument` before unlinking temp files.
- Removed pre-seeded fake hotel data; added guided first-run `SetupWizard` and optional **Load Sample Data** in Settings.
- Bundled static `Noto Sans` (Latin, Devanagari, Gujarati) fonts with SIL `OFL.txt`, switched currency symbol to `₹`, and added Qt HarfBuzz Indic shaping + `generate_booking_voucher_qt_pdf` fallback.
- Replaced hard delete with booking `status` (`Draft`, `Confirmed`, `Checked-in`, `Checked-out`, `Cancelled`) + soft-delete Recycle Bin (`Restore` / `Delete Permanently`); `get_next_invoice_no` skips existing numbers and validates max 16 chars (`A-Z`, `0-9`, `-`, `/`).
- Added `--smoke-test` headless startup/PDF CLI check alongside rotating file logs (`logs/app.log`), global `sys.excepthook`, and `QLockFile` single-instance lock.

### Phase 2 - Real Hotel / Camp Voucher Fit (Schema v7)
- Separated **Bill To (Company / Agent)** (`company`, `company GSTIN`, `state`, `address`, `booker_contact`, `booker_email`) from **Lead Guest** (`guest_name`, `guest_contact`, `guest_email`) in Editor, Customers, DB, Autofill, and both Classic/Modern PDFs.
- Added prominent **Advance / Booking Amount** card synced to a dated `bill_payments` row with `reference` and `is_advance`, printed in Payment Receipt and single-payment Receipt PDF.
- Added Extra Bed **Per Night / Per Stay** setting (`extra_bed_per_night`) supporting `qty x nights x rate` or `qty x rate`, still manually overridable.
- Added **Seasonal Tariffs** (`seasonal_tariffs` table + Settings editor): date-range room rates looked up from arrival date, with automatic multi-line splitting (`split_stay_by_seasons`) when stays span season boundaries.
- Added Terms placeholder expansion (`format_terms_text`: `{gst_note}`, `{hotel_name}`, `{checkin_time}`, `{checkout_time}`, `{cgst_rate}`, `{sgst_rate}`, `{gst_rate}`, `{extra_bed_rate}`).
- Included per-bill Discount, Rupee Round-Off, per-line CGST/SGST %, Additional Services table, Add N Rooms / Duplicate Row / Apply Bill Dates, `Ctrl+P`, GSTIN Mod-36 checksum + state auto-fill, phone/email warnings, and configurable Cancellation Calculator + Cancellation Voucher PDF.

### Phase 3 - Sharing, Reports, Reseller Tools & Safety
- Added WhatsApp voucher share / payment-reminder (`wa.me` + Explorer/Finder reveal) and optional `qrcode` UPI QR code.
- Added Reports & Analytics page (Revenue Summary, B2B/B2C GST by rate, Payment Modes, Outstanding Customers, Financial-Year & date presets, bar charts) and multi-sheet Excel (`Hotel Bills`, `Line Items`, `GST Summary`) & CSV exports.
- Added backup on close, pre-migration backup, optional secondary mirror backup folder, missing-DB restore prompt, daily `PRAGMA quick_check` warning, Dashboard backup/integrity status card, 7-day revenue chart, Today's Check-outs, In-House Guests, and Financial-Year 1 April numbering reset.
- Added Audit Log viewer and PBKDF2-HMAC-SHA256 Owner/Staff PIN roles.
- Added Reseller Tools: **Export/Import Setup Profile (.json)**, **AboutDialog** with app/dependency versions, and **Export Diagnostics (.zip)** (logs + sanitized settings without guest bills).
- Switched billing arithmetic to `Decimal` (`ROUND_HALF_UP`).

### Phase 4 - Packaging & CI
- Pinned tested runtime dependencies in `requirements.txt` and separated `requirements-dev.txt`.
- Updated `.github/workflows/build-windows.yml` for `windows-latest` + `macos-latest` tests & lint, `--onefile --windowed` PyInstaller build, `HotelBilling.exe --smoke-test`, SHA256 checksums, optional Inno Setup (`installer/HotelBilling.iss`) build, and GitHub Releases on `v*` tags.
