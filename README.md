# Hotel Billing Software

Cross-platform desktop Hotel GST Billing & Booking Voucher application built with Python 3.11+, PySide6 (Qt 6), SQLite, and ReportLab — developed and tested on macOS and packaged as an Inno Setup Windows installer + portable build via GitHub Actions.

## Features

- **First-Run Setup Wizard**: Clean initial setup without pre-seeded fake hotel data (optional **Load Sample Data** available in Settings).
- **Dashboard**:
  - Today's Arrivals, Today's Check-outs, In-House Guests, This Month Billed / Collected, Pending Balance, and Backup & Integrity Status cards.
  - 7-Day Revenue bar chart plus clickable Today's Arrivals, Today's Check-outs, and Pending Balances tables.
- **Bill Creation & Editing (`Ctrl+N` / `Ctrl+S` / `Ctrl+P`)**:
  - Live **Customer Autofill** by Name, Phone, Company, or GSTIN (with state auto-fill from valid GSTIN + non-blocking phone/email validation warnings).
  - Status workflow (`Draft`, `Confirmed`, `Checked-in`, `Checked-out`, `Cancelled`) with configurable cancellation-charge tiers and **Cancellation Voucher** PDF.
  - Auto-incrementing or **Financial-Year (`YYYY-YY/` with 1 April reset)** Invoice Numbers, validated up to 16 chars (`A-Z`, `0-9`, `-`, `/`), skipping numbers already in use.
  - Room lines with per-line editable CGST/SGST %, optional tariff-slab GST lookup, Extra Bed qty x days x nightly rate (manually overridable), **Add N Rooms**, **Duplicate Row**, **Apply Bill Dates to All Rows**, and `Enter` on the last cell to add a row.
  - **Additional Services** table (meals, transport, sightseeing, etc.) included in totals and PDF.
  - Per-bill Discount (% or fixed) and automatic Rupee Round-Off toggle, calculated with `Decimal` (`ROUND_HALF_UP`) + **Indian-format Amount in Words**.
  - Multi-mode Payments (`Cash`, `UPI`, `Card`, `Bank`), single-payment **Receipt PDF**, and **WhatsApp Share / Payment Reminder** (opens `https://wa.me/...` and reveals the generated PDF in Finder/Explorer).
- **Unicode & Dual-Layout PDF Output**:
  - **Classic Layout (default)** matching the traditional Booking Voucher box structure, plus **Modern Layout** option.
  - Bundled `Noto Sans` (Latin, Devanagari, Gujarati) fonts with OFL license and `₹` currency symbol across UI and PDFs.
  - **Complex-Script Shaping Note**: ReportLab's core Type 1/TTF layout engine does not natively run full OpenType GSUB/GPOS conjunct shaping for Indic scripts (Devanagari/Gujarati vowel signs and half-forms). When Devanagari or Gujarati characters are detected in text, HotelBilling automatically shapes those runs via Qt HarfBuzz glyph rendering (or offers a Qt `QTextDocument`/`QPdfWriter` PDF fallback in `generate_booking_voucher_qt_pdf`) so names and addresses remain legible without missing glyph boxes.
  - Repeating table headers across pages, single-page compact fit by default (`terms_mode`: `auto` | `separate` | `none`) with `KeepTogether` totals/signatures/payment and terms blocks, optional **Manager Signature/Stamp** image, optional **UPI QR code**, custom footer text, and **Terms & Policy** with headings/bullets/`**bold**` markup.
- **Bills History & Recycle Bin**:
  - Sortable columns, debounced search, quick period presets (`Today`, `This Week`, `This Month`, `This Financial Year`, `Custom`), Arrival/Check-out date toggle, Status & Balance filters, Quick **Add Payment** dialog, soft delete -> **Recycle Bin** (Restore / Delete Permanently), and multi-sheet **Excel (`.xlsx`)** export (`Hotel Bills`, `Line Items`, `GST Summary`) & CSV export.
- **Reports & Audit Log**:
  - Financial/date-range reports covering Revenue Summary, B2B vs B2C GST, GST by Rate Slab, Collections by Mode, Outstanding by Customer, and Daily/Monthly charts + Excel/CSV exports.
  - Chronological **Audit Log** recording creations, edits, payments, cancellations, deletions, restores, settings changes, and backup imports.
- **Role-Based PIN Security & Safe Storage**:
  - Optional PBKDF2-hashed App PIN with **Owner** (full access) and **Staff** roles (Staff cannot delete bills/customers, cancel bills, change settings, or import backups).
  - Hidden app-data SQLite storage with numbered schema migrations (`v1` -> `v5`), pre-migration backup, daily auto-backup + close-time backup (last 10 retained), optional secondary mirror backup folder, daily `PRAGMA quick_check` integrity verification, missing-DB backup restore prompt, rotating file logs, and single-instance lock.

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

## Building Windows Installer & Portable Package

1. **Automated via GitHub Actions**:
   - Pushing or running `workflow_dispatch` runs `pytest` on both `windows-latest` and `macos-latest`.
   - On Windows, PyInstaller builds a `--onedir --windowed` bundle with `assets/icon.ico`, `assets/fonts/`, and `installer/version_info.txt`.
   - Inno Setup (`installer/HotelBilling.iss`) compiles `HotelBilling-Setup.exe`, alongside `HotelBilling-Portable.zip`.
   - Pushing a version tag (e.g. `git tag v1.1.0 && git push origin v1.1.0`) automatically publishes a GitHub Release containing both the installer EXE and portable zip.
2. **Local Windows Build**:
   ```bat
   pip install -r requirements-dev.txt
   pyinstaller --noconfirm --clean --onedir --windowed --name HotelBilling ^
     --icon assets\icon.ico --version-file installer\version_info.txt ^
     --add-data "assets;assets" --hidden-import qrcode --hidden-import PIL.Image main.py
   iscc installer\HotelBilling.iss
   ```
