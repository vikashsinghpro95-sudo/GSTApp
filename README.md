# Hotel Billing Software

Cross-platform desktop Hotel Billing & Booking Voucher application built with Python, PySide6 (Qt 6), SQLite, and ReportLab — developed and tested on macOS and packaged as a standalone `HotelBilling.exe` for Windows via GitHub Actions.

## Features

- **Dashboard**: Today's arrivals, total billed amount, pending balance summary, and quick click-to-open tables.
- **Bill Creation & Editing (`Ctrl+N` / `Ctrl+S`)**:
  - Guest details with live **Customer Autofill** as you type a Name, Phone/Contact, or Company (new guests save automatically).
  - Auto-incrementing Invoice Numbers (e.g. `037-00813`), Register No, Arrival/Departure dates, Total Persons.
  - Multi-row Room Charges with Room Type dropdown, HSN/SAC, Check-In/Check-Out Date & Time, automatic Stay Days, Rate, Amount, Extra Bed Qty & Amount, Taxable Amount, CGST, SGST, and Line Total.
  - Meal Plan dropdown, Notes, auto-calculated totals, and **Indian-format Amount in Words** (e.g. `Rupees Twenty Eight Thousand Three Hundred Fifty Only`).
  - Multi-mode Payments (`Cash`, `UPI`, `Card`, `Bank`) with automatic Balance Due calculation and `"No Payment Received..."` empty state.
- **2-Page Booking Voucher PDF (`ReportLab`)**:
  - **Page 1**: Hotel logo & header, `BOOKING VOUCHER` title, Guest & Invoice details boxes, Room Charges table, Meal Plan & Notes, Totals box, Amount in Words, Guest & Manager signature boxes, and `PAYMENT RECEIPT` table with Balance Due.
  - **Page 2**: Editable `Terms & Policy` from Settings.
  - Built-in **PDF Preview**, **Save as PDF**, and native OS **Print**.
- **Bills History**: Search and filter by guest/invoice/register/date/balance due, **Edit**, **Duplicate**, **Delete** (with confirmation), and export to **Excel (`.xlsx`)** or **CSV**.
- **Customers Directory**: Search, add, edit, and delete saved customers.
- **Settings & Safe Storage**:
  - Hotel profile, logo upload, GSTIN, HSN/SAC (default `9963`), CGST/SGST rates (default `2.5%` each) with GST on/off toggle, Invoice prefix/number, Room Types master, Meal Plans master, editable Terms & Policy, and default check-in/check-out times (`12:00 PM` / `10:00 AM`).
  - Automatic hidden app-data storage with schema migrations, daily auto-backup (retaining last 10), and manual **Export/Import Backup**.

## Database Locations

- **Windows**: `%APPDATA%\HotelBilling\data.db`
- **macOS (dev)**: `~/Library/Application Support/HotelBilling/data.db`
- **Daily Backups**: `<app_data_dir>/backups/backup_YYYY-MM-DD.db` (last 10 retained automatically)

## Running on macOS

Using a virtual environment (Python 3.11+):

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Or if your `python3` environment already has the dependencies installed:

```bash
python3 main.py
```

## Running Tests

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```

## Building Windows `HotelBilling.exe`

Push to `main` / `master` (or trigger **Build Windows EXE** manually via GitHub Actions `workflow_dispatch`). The workflow runs `pytest`, builds a standalone `--onefile --windowed` `HotelBilling.exe` on `windows-latest` with PyInstaller, and uploads it as the `HotelBilling-Windows-EXE` workflow artifact.
