# Changelog

## [1.1.0] - 2026-12-09

### Phase 1 - Bug Fixes, Reliability & Packaging
- **Database safety (`app/db.py`)**: Replaced `with self.connect()` with a dedicated context manager that commits/rolls back AND always closes SQLite connections cleanly (fixing Windows handle locks during `import_backup`), and enabled `PRAGMA busy_timeout = 10000` and `PRAGMA synchronous = NORMAL`.
- **Bill date preservation**: Editing an existing bill now preserves its original `bill_date`.
- **Temp PDF handling (`app/ui/pdf_preview.py`)**: PDF preview/print uses unique `tempfile.NamedTemporaryFile` outputs, explicitly calls `QPdfDocument.close()`, and deletes temp files on close/completion so Windows file locks do not occur.
- **Invoice numbering & validation**: `get_next_invoice_no` skips already existing invoice numbers in `bills`; enforced invoice length <= 16 chars (`A-Z`, `0-9`, `-`, `/`).
- **Startup safety & logging (`main.py`, `app/paths.py`)**: Separated DB init from daily backup, added rotating file logs (`logs/app.log`), global `sys.excepthook` crash dialog, `QLockFile` single-instance lock, and missing-DB backup restore prompt.
- **Soft Delete & Recycle Bin (Schema v2)**: Added `status` (`Draft`, `Confirmed`, `Checked-in`, `Checked-out`, `Cancelled`) and `deleted_at`; moving bills to Recycle Bin supports Restore and Permanent Delete.
- **Packaging**: Split `requirements.txt` and `requirements-dev.txt`, removed `PIL._tkinter_finder`, added `assets/icon.ico` + `installer/version_info.txt`, switched to `--onedir` + Inno Setup (`installer/HotelBilling.iss`) + portable zip, added CI matrix tests on Windows & macOS, and automated GitHub Releases on `v*` tags.

### Phase 2 - PDF Fidelity & Unicode
- **Unicode & Indic support (`assets/fonts/`, `app/pdf_generator.py`)**: Bundled `Noto Sans` (Regular/Bold for Latin, Devanagari, Gujarati) with `OFL.txt`, switched currency symbol from `Rs.` to `₹`, added Qt HarfBuzz shaped image flowables for Devanagari/Gujarati text inside ReportLab PDFs, and provided `generate_booking_voucher_qt_pdf` Qt fallback.
- **Classic & Modern Voucher Layouts (Schema v3)**: Implemented Classic Booking Voucher layout as default alongside Modern layout, added Invoice Date, `KeepTogether` blocks, repeating headers across pages, Terms & Policy simple markup (`**heading**`, `Heading:`, `-`/`•` bullets, inline `**bold**`), footer text, manager signature/stamp upload, and optional `qrcode` UPI QR code.

### Phase 3 - Billing Features
- **First-Run Setup Wizard (`app/ui/setup_wizard.py`, Schema v4)**: Guided initial configuration, removed hard-coded fake hotel seed data, added optional **Load Sample Data**.
- **Flexible Rates & Taxes**: Added per-line editable CGST/SGST rates, optional user-configurable tariff GST slabs, per-night extra bed rate (`qty x days x nightly rate`, overridable), per-bill discount (% or fixed), auto rupee round-off toggle, and **Additional Services** line items.
- **Speed & UX**: Added quick-add N rooms, Duplicate Row, Apply Bill Dates to All Rows, Save & New, `Ctrl+P` print shortcut, and `Enter` on last table cell to add a row.
- **Guest & Customer Management**: Added optional guest address, state, booking source/agent, advance note; GSTIN Mod-36 checksum validation with state auto-fill; non-blocking phone/email validation warnings; GSTIN autofill; Duplicate Customer Merge dialog; CSV/Excel Customer import & export.
- **Cancellations, Receipts & WhatsApp**: Added configurable cancellation-charge calculator and `CANCELLATION VOUCHER` PDF, single-payment `Payment Receipt` PDF, and WhatsApp voucher/balance-reminder share with file reveal.

### Phase 4 - Reports, Safety & UX
- **Reports & Analytics (`app/ui/reports_page.py`, `app/exporter.py`)**: Added financial year & date-range filters, Revenue Summary, B2B vs B2C GST Summary, GST by Rate Slab, Collections by Payment Mode, Outstanding by Customer, daily/monthly bar charts, multi-sheet Bills Excel export (`Hotel Bills`, `Line Items`, `GST Summary`), and Reports Excel/CSV export.
- **Dashboard Enhancements (`app/ui/dashboard_page.py`)**: Added Today's Check-outs, In-House Guests, This Month Billed/Collected, 7-day revenue bar chart, and Backup & Integrity Status card.
- **Audit Log & Role PIN Protection (`app/ui/audit_page.py`, Schema v5)**: Added audit trail viewer and optional PBKDF2-hashed Owner/Staff PIN authentication restricting delete, cancel, settings, and backup import actions.
- **Safety & Financial Year Numbering**: Added backup on close, pre-migration backup, optional secondary mirror backup folder, daily `PRAGMA quick_check`, Financial-Year invoice prefixing (`YYYY-YY/` with 1 April rollover), sortable/debounced Bills History with Quick Payment dialog, and `Decimal` (`ROUND_HALF_UP`) money calculations.
