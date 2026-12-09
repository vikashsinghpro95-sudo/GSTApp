"""Unit tests for SQLite persistence, migrations, backups, paths, and CRUD."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.db import Database, DuplicateInvoiceError, InvalidBackupError
from app.paths import get_db_path


def test_platform_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("HOTEL_BILLING_DATA_DIR", raising=False)
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppDataRoaming"))
    assert get_db_path() == tmp_path / "AppDataRoaming" / "HotelBilling" / "data.db"

    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "MacHome")
    assert get_db_path() == tmp_path / "MacHome" / "Library" / "Application Support" / "HotelBilling" / "data.db"


def test_db_initialization_and_defaults(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    settings = db.get_settings()
    assert settings["hsn_code"] == "9963"
    assert settings["cgst_rate"] == 2.5
    assert settings["sgst_rate"] == 2.5
    assert settings["gst_enabled"] == 1
    assert settings["default_checkin_time"] == "12:00 PM"
    assert settings["default_checkout_time"] == "10:00 AM"
    assert db.get_next_invoice_no() == "037-00001"
    assert len(db.list_room_types()) >= 4
    assert len(db.list_meal_plans()) >= 4


def test_daily_auto_backup_retains_last_10(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    start = date(2026, 12, 1)
    for offset in range(15):
        day = start + timedelta(days=offset)
        created = db.perform_daily_backup(today=day, keep_last=10)
        assert created is not None
        # Calling again same day should be a no-op
        assert db.perform_daily_backup(today=day, keep_last=10) is None

    daily_files = sorted((tmp_path / "backups").glob("backup_*.db"))
    assert len(daily_files) == 10
    assert daily_files[0].name == "backup_2026-12-06.db"
    assert daily_files[-1].name == "backup_2026-12-15.db"


def test_export_and_import_backup(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    s = db.get_settings()
    s["hotel_name"] = "Royal Heritage"
    s["logo_data"] = b"PNGDATA123"
    s["logo_filename"] = "logo.png"
    db.save_settings(s)

    backup_file = tmp_path / "exported.db"
    db.export_backup(backup_file)
    assert backup_file.exists()

    # Modify live DB
    s2 = db.get_settings()
    s2["hotel_name"] = "Changed Name"
    db.save_settings(s2)
    assert db.get_settings()["hotel_name"] == "Changed Name"

    # Reject invalid backup
    bad_file = tmp_path / "not_sqlite.db"
    bad_file.write_text("not a database", encoding="utf-8")
    with pytest.raises(InvalidBackupError):
        db.import_backup(bad_file)

    # Restore valid backup
    db.import_backup(backup_file)
    restored = db.get_settings()
    assert restored["hotel_name"] == "Royal Heritage"
    assert restored["logo_data"] == b"PNGDATA123"


def test_bill_lifecycle_autofill_customer_and_filters(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    s = db.get_settings()
    s["invoice_prefix"] = "037-"
    s["next_invoice_number"] = 813
    db.save_settings(s)
    assert db.get_next_invoice_no() == "037-00813"

    bill_id = db.save_bill(
        {
            "invoice_no": "037-00813",
            "register_no": "REG-101",
            "bill_date": "2026-12-09",
            "guest_name": "Rahul Sharma",
            "guest_gstin": "27ABCDE1234F1Z5",
            "guest_company": "Acme Corp",
            "guest_contact": "9876543210",
            "guest_email": "rahul@acme.in",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-11",
            "total_persons": 2,
            "meal_plan": "CP (Room + Breakfast)",
            "notes": "Late checkout requested",
            "gst_enabled": True,
            "cgst_rate": 2.5,
            "sgst_rate": 2.5,
            "room_lines": [
                {
                    "room_type": "Deluxe Room",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-11 10:00",
                    "days": 2,
                    "rate": 3500.0,
                    "extra_bed_qty": 1,
                    "extra_bed_amount": 500.0,
                }
            ],
            "payments": [
                {"payment_date": "2026-12-09", "payment_type": "UPI", "amount": 3000.0}
            ],
        }
    )

    assert db.get_next_invoice_no() == "037-00814"
    saved = db.get_bill(bill_id)
    assert saved is not None
    assert saved["grand_total"] == 7875.0
    assert saved["total_paid"] == 3000.0
    assert saved["balance_due"] == 4875.0
    assert saved["customer_id"] is not None

    # Customer auto-saved and searchable across name/contact/company
    assert len(db.search_customers("98765")) == 1
    assert len(db.search_customers("Acme")) == 1
    assert len(db.search_customers("Rahul")) == 1

    # Duplicate invoice rejected
    with pytest.raises(DuplicateInvoiceError):
        db.save_bill(
            {
                "invoice_no": "037-00813",
                "guest_name": "Someone Else",
                "arrival_date": "2026-12-09",
                "departure_date": "2026-12-10",
                "room_lines": [],
                "payments": [],
            }
        )

    # Filters & dashboard
    assert len(db.list_bills(search="037-00813")) == 1
    assert len(db.list_bills(balance_filter="due")) == 1
    assert len(db.list_bills(balance_filter="paid")) == 0
    assert len(db.list_bills(date_from="2026-12-01", date_to="2026-12-31")) == 1

    dash = db.get_dashboard_summary(today_iso="2026-12-09")
    assert dash["todays_arrivals_count"] == 1
    assert dash["total_billed"] == 7875.0
    assert dash["pending_balance"] == 4875.0

    # Delete customer keeps bill intact
    db.delete_customer(saved["customer_id"])
    after_cust_del = db.get_bill(bill_id)
    assert after_cust_del is not None
    assert after_cust_del["customer_id"] is None

    # Delete bill
    db.delete_bill(bill_id)
    assert db.get_bill(bill_id) is None
