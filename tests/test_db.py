"""Unit tests for SQLite persistence, migrations, backups, paths, and CRUD."""

from __future__ import annotations

import contextlib
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.db import Database, DuplicateInvoiceError, InvalidBackupError
from app.paths import get_db_path
import main as app_main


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
    assert settings["hotel_name"] == ""
    assert settings["setup_completed"] == 0
    assert settings["hsn_code"] == "9963"
    assert settings["cgst_rate"] == 2.5
    assert settings["sgst_rate"] == 2.5
    assert settings["gst_enabled"] == 1
    assert settings["default_checkin_time"] == "12:00 PM"
    assert settings["default_checkout_time"] == "10:00 AM"
    assert db.get_next_invoice_no() == "037-00001"
    assert db.list_room_types() == []
    assert db.list_meal_plans() == []

    # Empty-but-valid state allows saving bills directly
    empty_bill_id = db.save_bill(
        {
            "invoice_no": db.get_next_invoice_no(),
            "guest_name": "Walk-in Guest",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [],
            "payments": [],
        }
    )
    assert db.get_bill(empty_bill_id) is not None

    # Optional Load Sample Data populates hotel profile & masters
    db.load_sample_data(include_sample_bills=False)
    assert db.get_settings()["hotel_name"] == "Grand Heritage Hotel"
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

    # Soft delete moves to Recycle Bin; restore brings back; permanent delete removes
    db.soft_delete_bill(bill_id)
    assert len(db.list_bills()) == 0
    assert len(db.list_bills(deleted_only=True)) == 1
    db.restore_bill(bill_id)
    assert len(db.list_bills()) == 1
    db.permanently_delete_bill(bill_id)
    assert db.get_bill(bill_id) is None


def test_connection_closes_and_rolls_back_on_error(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    with db.connect() as conn:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL = 1

    with pytest.raises(RuntimeError):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO meal_plans (name, sort_order) VALUES ('TEMP_ROLLBACK', 99)"
            )
            raise RuntimeError("Force rollback")

    # Connection closed cleanly and insert was rolled back
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    assert all(m["name"] != "TEMP_ROLLBACK" for m in db.list_meal_plans())


def test_invoice_no_skips_existing_including_cancelled_and_deleted(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    # Manually insert bills 037-00001 (Cancelled) and 037-00002 (Soft-deleted)
    b1 = db.save_bill(
        {
            "invoice_no": "037-00001",
            "guest_name": "Guest One",
            "status": "Cancelled",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [],
            "payments": [],
        }
    )
    b2 = db.save_bill(
        {
            "invoice_no": "037-00002",
            "guest_name": "Guest Two",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "room_lines": [],
            "payments": [],
        }
    )
    db.soft_delete_bill(b2)

    # Reset next_invoice_number back to 1 manually to test skip behavior
    s = db.get_settings()
    s["next_invoice_number"] = 1
    db.save_settings(s)

    assert db.get_next_invoice_no() == "037-00003"
    assert db.get_bill(b1)["status"] == "Cancelled"
    assert len(db.list_bills(status_filter="Cancelled")) == 1


def test_v1_to_v2_migration_preserves_existing_data(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v1.db"
    # Build a raw v1 schema database without status/deleted_at on bills
    with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
        conn.executescript(
            """
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            INSERT INTO schema_migrations VALUES (1, '2026-01-01 00:00:00');
            CREATE TABLE settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                hotel_name TEXT NOT NULL DEFAULT '',
                logo_data BLOB,
                logo_filename TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                phones TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                website TEXT NOT NULL DEFAULT '',
                gstin TEXT NOT NULL DEFAULT '',
                hsn_code TEXT NOT NULL DEFAULT '9963',
                gst_enabled INTEGER NOT NULL DEFAULT 1,
                cgst_rate REAL NOT NULL DEFAULT 2.5,
                sgst_rate REAL NOT NULL DEFAULT 2.5,
                invoice_prefix TEXT NOT NULL DEFAULT '037-',
                next_invoice_number INTEGER NOT NULL DEFAULT 1,
                invoice_padding INTEGER NOT NULL DEFAULT 5,
                default_checkin_time TEXT NOT NULL DEFAULT '12:00 PM',
                default_checkout_time TEXT NOT NULL DEFAULT '10:00 AM',
                terms_policy TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            );
            INSERT INTO settings (id, hotel_name) VALUES (1, 'Legacy Palace');
            CREATE TABLE room_types (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, default_rate REAL NOT NULL DEFAULT 0.0, hsn_code TEXT NOT NULL DEFAULT '9963', sort_order INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE meal_plans (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, sort_order INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE customers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, gstin TEXT NOT NULL DEFAULT '', company TEXT NOT NULL DEFAULT '', contact TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_no TEXT NOT NULL UNIQUE,
                register_no TEXT NOT NULL DEFAULT '',
                bill_date TEXT NOT NULL,
                customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
                guest_name TEXT NOT NULL,
                guest_gstin TEXT NOT NULL DEFAULT '',
                guest_company TEXT NOT NULL DEFAULT '',
                guest_contact TEXT NOT NULL DEFAULT '',
                guest_email TEXT NOT NULL DEFAULT '',
                arrival_date TEXT NOT NULL,
                departure_date TEXT NOT NULL,
                total_persons INTEGER NOT NULL DEFAULT 1,
                meal_plan TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                gst_enabled INTEGER NOT NULL DEFAULT 1,
                cgst_rate REAL NOT NULL DEFAULT 2.5,
                sgst_rate REAL NOT NULL DEFAULT 2.5,
                total_before_tax REAL NOT NULL DEFAULT 0.0,
                total_cgst REAL NOT NULL DEFAULT 0.0,
                total_sgst REAL NOT NULL DEFAULT 0.0,
                gst_amount REAL NOT NULL DEFAULT 0.0,
                grand_total REAL NOT NULL DEFAULT 0.0,
                total_paid REAL NOT NULL DEFAULT 0.0,
                balance_due REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO bills (invoice_no, bill_date, guest_name, arrival_date, departure_date, grand_total, created_at, updated_at)
            VALUES ('037-00100', '2026-05-10', 'Legacy Guest', '2026-05-10', '2026-05-11', 2500.0, '2026-05-10', '2026-05-10');
            CREATE TABLE bill_room_lines (id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE, line_order INTEGER NOT NULL DEFAULT 0, room_type TEXT NOT NULL DEFAULT '', hsn_code TEXT NOT NULL DEFAULT '9963', checkin_datetime TEXT NOT NULL, checkout_datetime TEXT NOT NULL, days REAL NOT NULL DEFAULT 1, rate REAL NOT NULL DEFAULT 0.0, amount REAL NOT NULL DEFAULT 0.0, extra_bed_qty INTEGER NOT NULL DEFAULT 0, extra_bed_amount REAL NOT NULL DEFAULT 0.0, taxable_amount REAL NOT NULL DEFAULT 0.0, cgst_amount REAL NOT NULL DEFAULT 0.0, sgst_amount REAL NOT NULL DEFAULT 0.0, line_total REAL NOT NULL DEFAULT 0.0);
            CREATE TABLE bill_payments (id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE, payment_order INTEGER NOT NULL DEFAULT 0, payment_date TEXT NOT NULL, payment_type TEXT NOT NULL DEFAULT 'Cash', amount REAL NOT NULL DEFAULT 0.0);
            """
        )
        conn.commit()

    upgraded = Database(db_path=db_path, backups_dir=tmp_path / "backups")
    assert upgraded.get_settings()["hotel_name"] == "Legacy Palace"
    bills = upgraded.list_bills()
    assert len(bills) == 1
    assert bills[0]["invoice_no"] == "037-00100"
    assert bills[0]["status"] == "Confirmed"
    assert bills[0]["deleted_at"] is None
    assert upgraded.get_settings()["terms_mode"] == "auto"
    assert any(p.name.startswith("pre_migrate_") for p in (tmp_path / "backups").glob("pre_migrate_*.db"))
    assert upgraded.list_audit_logs() == []


def test_startup_missing_db_restore_and_logging(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOTEL_BILLING_DATA_DIR", str(tmp_path / "appdata"))
    log_path = app_main.setup_logging()
    assert log_path.parent.name == "logs"

    db_path = tmp_path / "appdata" / "data.db"
    backups_dir = tmp_path / "appdata" / "backups"
    db = Database(db_path=db_path, backups_dir=backups_dir)
    s = db.get_settings()
    s["hotel_name"] = "Backup Restored Hotel"
    db.save_settings(s)
    db.perform_daily_backup(keep_last=10)

    # Simulate missing data.db while backup exists
    db_path.unlink()
    for suffix in ("-wal", "-shm"):
        side = Path(str(db_path) + suffix)
        if side.exists():
            side.unlink()

    restored = app_main.check_restore_missing_database(
        db_path, backups_dir, prompt_fn=lambda _p: True
    )
    assert restored is True
    db2 = Database(db_path=db_path, backups_dir=backups_dir)
    assert db2.get_settings()["hotel_name"] == "Backup Restored Hotel"


def test_customer_gstin_search_merge_duplicates_and_services_discount(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    c1 = db.save_customer({"name": "Ramesh Shah", "contact": "9825011111", "gstin": "24AAPFU0939F1Z8"})
    c2 = db.save_customer({"name": "Ramesh B Shah", "contact": "9825011111", "company": "Shah Co", "email": "r@shah.in"})

    assert len(db.search_customers("24AAPFU0939F1Z8")) == 1

    bid = db.save_bill(
        {
            "invoice_no": "037-00010",
            "customer_id": c2,
            "guest_name": "Ramesh B Shah",
            "guest_contact": "9825011111",
            "guest_address": "MG Road",
            "guest_state": "Gujarat",
            "booking_source": "Direct",
            "advance_note": "Confirmed on call",
            "arrival_date": "2026-12-09",
            "departure_date": "2026-12-10",
            "discount_type": "fixed",
            "discount_value": 100.0,
            "round_off_enabled": True,
            "room_lines": [
                {
                    "room_type": "Deluxe",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-10 10:00",
                    "days": 1,
                    "rate": 2000.0,
                    "extra_bed_qty": 1,
                    "extra_bed_rate": 500.0,
                    "extra_bed_amount": 500.0,
                    "cgst_rate": 6.0,
                    "sgst_rate": 6.0,
                }
            ],
            "service_lines": [
                {"description": "Airport Pickup", "hsn_code": "9964", "qty": 1, "rate": 600.0, "gst_rate": 5.0}
            ],
            "payments": [],
        }
    )

    loaded = db.get_bill(bid)
    assert loaded is not None
    assert len(loaded["service_lines"]) == 1
    assert loaded["discount_amount"] == 100.0
    assert loaded["room_lines"][0]["cgst_rate"] == 6.0

    dups = db.find_duplicate_customers()
    assert len(dups) == 1
    db.merge_customers(c1, [c2])
    assert db.get_customer(c2) is None
    kept = db.get_customer(c1)
    assert kept is not None and kept["company"] == "Shah Co"
    assert db.get_bill(bid)["customer_id"] == c1


def test_phase4_reports_audit_pin_fy_numbering_and_safety_backups(tmp_path: Path) -> None:
    from app.db import SCHEMA_VERSION, hash_pin, verify_pin

    assert SCHEMA_VERSION == 7
    sec_dir = tmp_path / "cloud_mirror"
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")

    s0 = db.get_settings()
    assert s0["terms_mode"] == "auto"
    s0["terms_mode"] = "invalid_value"
    db.save_settings(s0)
    assert db.get_settings()["terms_mode"] == "auto"
    s0["terms_mode"] = "separate"
    db.save_settings(s0)
    assert db.get_settings()["terms_mode"] == "separate"
    s0["terms_mode"] = "auto"
    db.save_settings(s0)

    # PIN hashing & role authentication
    owner_hash = hash_pin("9999")
    staff_hash = hash_pin("1111")
    assert verify_pin("9999", owner_hash) is True
    assert verify_pin("0000", owner_hash) is False

    s = db.get_settings()
    s["pin_enabled"] = 1
    s["owner_pin_hash"] = owner_hash
    s["staff_pin_hash"] = staff_hash
    s["secondary_backup_dir"] = str(sec_dir)
    s["fy_numbering_enabled"] = 1
    s["fy_current_label"] = "2025-26"
    s["next_invoice_number"] = 42
    db.save_settings(s, actor_role="Owner")

    assert db.authenticate_pin("9999") == "Owner"
    assert db.authenticate_pin("1111") == "Staff"
    assert db.authenticate_pin("1234") is None

    # FY rollover on 1 April 2026 resets numbering to 1 with new prefix 2026-27/
    inv_april = db.get_next_invoice_no(today=date(2026, 4, 1))
    assert inv_april == "2026-27/00001"

    # B2B and B2C bills + Quick Payment + Dashboard & Reports queries
    b_b2b = db.save_bill(
        {
            "invoice_no": inv_april,
            "bill_date": "2026-04-05",
            "status": "Checked-in",
            "guest_name": "B2B Corp Guest",
            "guest_gstin": "27AAPFU0939F1ZV",
            "arrival_date": "2026-04-05",
            "departure_date": "2026-04-07",
            "room_lines": [
                {
                    "room_type": "Deluxe",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-04-05 12:00",
                    "checkout_datetime": "2026-04-07 10:00",
                    "days": 2,
                    "rate": 3000.0,
                    "cgst_rate": 6.0,
                    "sgst_rate": 6.0,
                }
            ],
            "payments": [{"payment_date": "2026-04-05", "payment_type": "Bank", "amount": 2000.0}],
        },
        actor_role="Staff",
    )
    db.save_bill(
        {
            "invoice_no": "2026-27/00002",
            "bill_date": "2026-04-06",
            "status": "Checked-out",
            "guest_name": "Walkin Guest",
            "arrival_date": "2026-04-05",
            "departure_date": "2026-04-06",
            "room_lines": [
                {
                    "room_type": "Standard",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-04-05 12:00",
                    "checkout_datetime": "2026-04-06 10:00",
                    "days": 1,
                    "rate": 1000.0,
                    "cgst_rate": 2.5,
                    "sgst_rate": 2.5,
                }
            ],
            "payments": [{"payment_date": "2026-04-06", "payment_type": "UPI", "amount": 1050.0}],
        },
        actor_role="Owner",
    )

    db.add_payment_to_bill(b_b2b, "2026-04-06", "UPI", 1000.0, actor_role="Staff")
    updated_b2b = db.get_bill(b_b2b)
    assert updated_b2b is not None
    assert updated_b2b["total_paid"] == 3000.0

    # Dashboard on 2026-04-06: 1 check-out (Walkin), 1 in-house (B2B Corp)
    dash = db.get_dashboard_summary(today_iso="2026-04-06")
    assert dash["todays_checkouts_count"] == 1
    assert dash["in_house_count"] == 1
    assert dash["this_month_billed"] == 6720.0 + 1050.0
    assert dash["this_month_collected"] == 4050.0
    assert len(dash["seven_day_revenue"]) == 7

    # Reports
    rep = db.get_reports_data(date_from="2026-04-01", date_to="2026-04-30")
    assert rep["revenue_summary"]["bill_count"] == 2
    assert len(rep["gst_by_rate"]) == 2
    b2b_rows = [r for r in rep["b2b_b2c"] if r["segment"].startswith("B2B")]
    b2c_rows = [r for r in rep["b2b_b2c"] if r["segment"].startswith("B2C")]
    assert b2b_rows[0]["bills_count"] == 1
    assert b2c_rows[0]["bills_count"] == 1
    assert len(rep["outstanding_by_customer"]) == 1

    # Audit log recorded actions with actor roles
    logs = db.list_audit_logs()
    assert any(l["action"] == "create_bill" and l["actor_role"] == "Staff" for l in logs)
    assert any(l["action"] == "add_payment" and l["actor_role"] == "Staff" for l in logs)
    assert any(l["action"] == "settings_change" and l["actor_role"] == "Owner" for l in logs)

    # Integrity check + Close backup + Secondary mirror
    ok, msg = db.run_daily_integrity_check(today=date(2026, 4, 6))
    assert ok is True and msg == "ok"
    close_bk = db.perform_close_backup(keep_last=10)
    assert close_bk is not None and close_bk.exists()
    assert (sec_dir / close_bk.name).exists()


def test_v7_booker_advance_ref_seasonal_profile_and_diagnostics(tmp_path: Path) -> None:
    import json
    import zipfile

    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    s = db.get_settings()
    s["hotel_name"] = "Desert Inn Camp"
    s["extra_bed_rate"] = 800.0
    s["extra_bed_per_night"] = 0
    s["pin_enabled"] = 1
    s["owner_pin_hash"] = "pbkdf2_secret_should_not_leak"
    db.save_settings(s, actor_role="Owner")
    db.replace_room_types([{"name": "Luxury Tent", "default_rate": 5500.0, "hsn_code": "9963"}])
    db.replace_meal_plans(["MAP (Breakfast + Dinner)"])
    db.replace_seasonal_tariffs(
        [
            {
                "season_name": "New Year Peak",
                "room_type": "Luxury Tent",
                "start_date": "2026-12-25",
                "end_date": "2027-01-05",
                "nightly_rate": 9500.0,
            }
        ]
    )
    assert db.get_settings()["extra_bed_per_night"] == 0
    assert len(db.list_seasonal_tariffs()) == 1

    # Save bill with Bill To booker contact/email + Advance payment reference
    bid = db.save_bill(
        {
            "invoice_no": "037-00088",
            "guest_name": "Arjun Rathore",
            "guest_company": "Oasis Holidays",
            "guest_gstin": "08AAPFU0939F1ZV",
            "guest_state": "Rajasthan",
            "guest_contact": "9811100001",
            "booker_contact": "9822200002",
            "booker_email": "ops@oasisholidays.in",
            "arrival_date": "2026-12-25",
            "departure_date": "2026-12-26",
            "room_lines": [
                {
                    "room_type": "Luxury Tent",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-25 12:00",
                    "checkout_datetime": "2026-12-26 10:00",
                    "days": 1,
                    "rate": 9500.0,
                }
            ],
            "payments": [
                {
                    "payment_date": "2026-12-10",
                    "payment_type": "UPI",
                    "reference": "UTR998877",
                    "is_advance": 1,
                    "amount": 4000.0,
                }
            ],
        }
    )
    loaded = db.get_bill(bid)
    assert loaded is not None
    assert loaded["booker_contact"] == "9822200002"
    assert loaded["booker_email"] == "ops@oasisholidays.in"
    assert loaded["payments"][0]["reference"] == "UTR998877"
    assert loaded["payments"][0]["is_advance"] == 1
    assert len(db.search_customers("9822200002")) == 1
    assert len(db.list_bills(search="9822200002")) == 1

    # Reseller Setup Profile Export & Import into a clean DB (preserves target DB PINs & has no bills)
    prof_path = tmp_path / "desert_profile.json"
    db.export_settings_profile(prof_path)
    raw_prof = json.loads(prof_path.read_text(encoding="utf-8"))
    assert "bills" not in raw_prof
    assert "owner_pin_hash" not in raw_prof["settings"]

    db_clone = Database(db_path=tmp_path / "clone.db", backups_dir=tmp_path / "clone_bk")
    db_clone.import_settings_profile(prof_path)
    assert db_clone.get_settings()["hotel_name"] == "Desert Inn Camp"
    assert db_clone.get_settings()["extra_bed_per_night"] == 0
    assert db_clone.list_room_types()[0]["name"] == "Luxury Tent"
    assert len(db_clone.list_seasonal_tariffs()) == 1

    # Diagnostics ZIP includes logs + sanitized settings without bills/customer names/PIN hashes
    fake_logs = tmp_path / "logs"
    fake_logs.mkdir()
    (fake_logs / "app.log").write_text("2026-12-10 INFO Startup ok\n", encoding="utf-8")
    diag_zip = tmp_path / "diag.zip"
    db.export_diagnostics_zip(diag_zip, logs_dir=fake_logs)
    with zipfile.ZipFile(str(diag_zip), "r") as zf:
        names = set(zf.namelist())
        assert "diagnostics_summary.txt" in names
        assert "settings_sanitized.json" in names
        assert "logs/app.log" in names
        settings_json = zf.read("settings_sanitized.json").decode("utf-8")
        assert "pbkdf2_secret_should_not_leak" not in settings_json
        assert "Arjun Rathore" not in zf.read("diagnostics_summary.txt").decode("utf-8")
