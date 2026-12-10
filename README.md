# Hotel Billing Software

Cross-platform desktop Hotel GST Billing & Booking Voucher application built with Python 3.11+, PySide6 (Qt 6), SQLite, and ReportLab — developed and tested on macOS and packaged as an Inno Setup Windows installer + portable build via GitHub Actions.

## Features

- **First-Run Setup Wizard**: Clean initial setup without pre-seeded fake hotel data (optional **Load Sample Data** available in Settings).
- **Dashboard**:
  - Today's Arrivals, Today's Check-outs, In-House Guests, This Month Billed / Collected, Pending Balance, and Backup & Integrity Status cards.
  - 7-Day Revenue bar chart plus clickable Today's Arrivals, Today's Check-outs, and Pending Balances tables.
- **Bill Creation & Editing (`Ctrl+N` / `Ctrl+S` / `Ctrl+P`)**:
  - Separate **Bill To (Company / Agent)** (`Company`, `Company GSTIN`, `State`, `Address`, `Booker Contact`, `Booker Email`) and **Lead Guest Details** (`Lead Guest`, `Guest Contact`, `Guest Email`), with live **Customer Autofill** across Name, Phone, Booker Phone, Company, and GSTIN plus non-blocking validation warnings.
  - Status workflow (`Draft`, `Confirmed`, `Checked-in`, `Checked-out`, `Cancelled`) with configurable cancellation-charge tiers and **Cancellation Voucher** PDF.
  - Auto-incrementing or **Financial-Year (`YYYY-YY/` with 1 April reset)** Invoice Numbers, validated up to 16 chars (`A-Z`, `0-9`, `-`, `/`), skipping numbers already in use.
  - **Seasonal Tariffs** (date-range rate overrides per room type with automatic multi-line splitting when stays cross seasons), per-line editable CGST/SGST %, optional tariff-slab GST lookup, Extra Bed with **Per Night / Per Stay** toggle (`qty x rate` or `qty x nights x rate`, manually overridable), **Add N Rooms**, **Duplicate Row**, **Apply Bill Dates to All Rows**, and `Enter` on the last cell to add a row.
  - **Additional Services** table (meals, transport, sightseeing, etc.) included in totals and PDF.
  - Per-bill Discount (% or fixed) and automatic Rupee Round-Off toggle, calculated with `Decimal` (`ROUND_HALF_UP`) + **Indian-format Amount in Words**.
  - Prominent **Advance / Booking Amount** card (date, mode, reference) plus multi-mode Payments (`Cash`, `UPI`, `Card`, `Bank`) with Reference tracking, single-payment **Receipt PDF**, and **WhatsApp Share / Payment Reminder** (opens `https://wa.me/...` and reveals the generated PDF in Finder/Explorer).
- **Unicode & Flexible Layout PDF Output**:
  - **Classic Layout (default)** matching the traditional Booking Voucher box structure, plus **Modern Layout** option.
  - Bundled `Noto Sans` (Latin, Devanagari, Gujarati) fonts with OFL license and `₹` currency symbol across UI and PDFs.
  - **Complex-Script Shaping Note**: ReportLab's core Type 1/TTF layout engine does not natively run full OpenType GSUB/GPOS conjunct shaping for Indic scripts (Devanagari/Gujarati vowel signs and half-forms). When Devanagari or Gujarati characters are detected in text, HotelBilling automatically shapes those runs via Qt HarfBuzz glyph rendering (or offers a Qt `QTextDocument`/`QPdfWriter` PDF fallback in `generate_booking_voucher_qt_pdf`) so names and addresses remain legible without missing glyph boxes.
  - Repeating table headers across pages, single-page compact fit by default (`terms_mode`: `auto` | `separate` | `none`) with `KeepTogether` totals/signatures/payment and terms blocks, optional **Manager Signature/Stamp** image, optional **UPI QR code**, custom footer text, and **Terms & Policy** supporting `{gst_note}`, `{hotel_name}`, `{checkin_time}`, `{checkout_time}` placeholders plus headings/bullets/`**bold**` markup.
- **Bills History & Recycle Bin**:
  - Sortable columns, debounced search, quick period presets (`Today`, `This Week`, `This Month`, `This Financial Year`, `Custom`), Arrival/Check-out date toggle, Status & Balance filters, Quick **Add Payment** dialog, soft delete -> **Recycle Bin** (Restore / Delete Permanently), and multi-sheet **Excel (`.xlsx`)** export (`Hotel Bills`, `Line Items`, `GST Summary`) & CSV export.
- **Reports & Audit Log**:
  - Financial/date-range reports covering Revenue Summary, B2B vs B2C GST, GST by Rate Slab, Collections by Mode, Outstanding by Customer, and Daily/Monthly charts + Excel/CSV exports.
  - Chronological **Audit Log** recording creations, edits, payments, cancellations, deletions, restores, settings changes, and backup imports.
- **Role-Based PIN Security, Reseller Tools & Safe Storage**:
  - Optional PBKDF2-hashed App PIN with **Owner** (full access) and **Staff** roles (Staff cannot delete bills/customers, cancel bills, change settings, import profiles, or import backups).
  - Reseller **Setup Profile JSON** export/import to clone hotel settings, room types, meal plans, and seasonal tariffs across properties; **About & Diagnostics** dialog with **Export Diagnostics (.zip)** (logs + sanitized settings without guest bills).
  - Hidden app-data SQLite storage with numbered schema migrations (`v1` -> `v7`), pre-migration backup, daily auto-backup + close-time backup (last 10 retained), optional secondary mirror backup folder, daily `PRAGMA quick_check` integrity verification, missing-DB backup restore prompt, rotating file logs, `--smoke-test` CI check, and single-instance lock (`QLockFile`).

## Database & Log Locations

- **Windows Database**: `%APPDATA%\HotelBilling\data.db`
- **macOS (dev) Database**: `~/Library/Application Support/HotelBilling/data.db`
- **Auto-Backups**: `<app_data_dir>/backups/` (`backup_YYYY-MM-DD.db`, `close_backup_YYYY-MM-DD.db`, `pre_migration_*.db`, retaining last 10 automatic daily/close backups)
- **Logs**: `<app_data_dir>/logs/app.log` (rotating up to 5 files x 1 MB)

## Running on macOS / Linux / Windows (from source)

Quick setup & launch on macOS / Linux (creates `.venv`, installs libraries, verifies imports, and launches the app):

```bash
./install_and_run.sh                # Setup & launch GUI
./install_and_run.sh --install-only # Install & verify libraries without launching GUI
./install_and_run.sh --test         # Install dev tools and run pytest
```

Or manually:

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Keyboard Shortcuts

| Action | Windows / Linux | macOS |
|---|---|---|
| New Bill | `Ctrl+N` | `Cmd+N` or `Ctrl+N` |
| Save Bill / Settings | `Ctrl+S` | `Cmd+S` or `Ctrl+S` |
| Print Active Bill | `Ctrl+P` | `Cmd+P` or `Ctrl+P` |
| Add New Room / Service Row | `Enter` on last cell of last row | `Return` on last cell of last row |

## Running Tests & Linting

```bash
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen pytest -v
```

## Building Windows EXE & Optional Installer

1. **Automated via GitHub Actions**:
   - Pushing or running `workflow_dispatch` runs `pytest -v`, `python main.py --smoke-test`, and `ruff check` on both `windows-latest` and `macos-latest`.
   - On Windows, PyInstaller builds a single-file `--onefile --windowed` `dist\HotelBilling.exe` (with `assets/icon.ico`, `assets/fonts/`, and `installer/version_info.txt`), executes `HotelBilling.exe --smoke-test`, and writes `HotelBilling.exe.sha256`.
   - Inno Setup (`installer/HotelBilling.iss`) also compiles `HotelBilling-Setup-1.1.0.exe` + `.sha256`.
   - Pushing a version tag (e.g. `git tag v1.1.0 && git push origin v1.1.0`) automatically publishes a GitHub Release with all EXEs and SHA256 checksums.
2. **Local Windows Build & Smoke Test**:
   ```bat
   pip install -r requirements-dev.txt
   pyinstaller --noconfirm --clean --onefile --windowed --name HotelBilling ^
     --icon assets\icon.ico --version-file installer\version_info.txt ^
     --add-data "assets;assets" --hidden-import qrcode --collect-all reportlab main.py
   set QT_QPA_PLATFORM=offscreen
   dist\HotelBilling.exe --smoke-test
   ```
