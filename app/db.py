"""SQLite database management, schema migrations, backups, and CRUD operations."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from app.paths import get_backups_dir, get_db_path
from app.utils import (
    BILL_STATUSES,
    DEFAULT_CANCELLATION_TIERS,
    DEFAULT_GST_SLABS,
    calculate_bill_totals,
    calculate_room_line,
    calculate_service_line,
    format_invoice_number,
    round_money,
    validate_invoice_no,
)


DEFAULT_TERMS_POLICY = """1. Standard Check-In time is 12:00 PM and Check-Out time is 10:00 AM.
2. Early check-in and late check-out are subject to room availability and additional charges may apply.
3. All guests must present a valid Government-issued Photo ID (Aadhaar, Passport, Driving License, or Voter ID) at the time of check-in.
4. Tariff and applicable GST charges are billed as per prevailing government tax regulations.
5. Any damage to hotel property, linen, furniture, or fixtures will be charged directly to the guest's account.
6. Outside visitors are not permitted in guest rooms after 10:00 PM without prior management approval.
7. Management is not responsible for valuables or cash left unattended in the room.
8. Booking cancellation or modification is subject to hotel cancellation policy.
9. All disputes are subject to local jurisdiction only."""

DEFAULT_ROOM_TYPES = [
    ("Standard Room", 2500.0, "9963"),
    ("Deluxe Room", 3500.0, "9963"),
    ("Super Deluxe Room", 4500.0, "9963"),
    ("Executive Suite", 6500.0, "9963"),
]

DEFAULT_MEAL_PLANS = [
    "EP (Room Only)",
    "CP (Room + Breakfast)",
    "MAP (Room + Breakfast + Dinner)",
    "AP (All Meals)",
]


class DuplicateInvoiceError(ValueError):
    """Raised when attempting to save a bill with an invoice number that already exists."""


class InvalidBackupError(ValueError):
    """Raised when importing an invalid or incompatible SQLite backup file."""


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def find_latest_backup(backups_dir: Path | None = None) -> Path | None:
    """Return the newest .db backup file in backups_dir, or None if none exist."""
    bdir = Path(backups_dir) if backups_dir is not None else get_backups_dir()
    if not bdir.exists():
        return None
    candidates = [p for p in bdir.glob("*.db") if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: (p.stat().st_mtime, p.name))


class Database:
    """Thread-safe-per-call SQLite repository with schema migrations and backup support."""

    def __init__(self, db_path: Path | None = None, backups_dir: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_db_path()
        self.backups_dir = Path(backups_dir) if backups_dir is not None else get_backups_dir()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Context manager that commits on success, rolls back on error, and always closes."""
        conn = self._open_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create schema if needed and run pending migrations."""
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            current = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
            migrations = [
                (1, self._migrate_v1),
                (2, self._migrate_v2),
                (3, self._migrate_v3),
                (4, self._migrate_v4),
            ]
            for version, fn in migrations:
                if version > current:
                    fn(conn)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _now_iso()),
                    )

    def _migrate_v1(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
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

            CREATE TABLE IF NOT EXISTS room_types (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                default_rate REAL NOT NULL DEFAULT 0.0,
                hsn_code TEXT NOT NULL DEFAULT '9963',
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS meal_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                gstin TEXT NOT NULL DEFAULT '',
                company TEXT NOT NULL DEFAULT '',
                contact TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bills (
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

            CREATE TABLE IF NOT EXISTS bill_room_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
                line_order INTEGER NOT NULL DEFAULT 0,
                room_type TEXT NOT NULL DEFAULT '',
                hsn_code TEXT NOT NULL DEFAULT '9963',
                checkin_datetime TEXT NOT NULL,
                checkout_datetime TEXT NOT NULL,
                days REAL NOT NULL DEFAULT 1,
                rate REAL NOT NULL DEFAULT 0.0,
                amount REAL NOT NULL DEFAULT 0.0,
                extra_bed_qty INTEGER NOT NULL DEFAULT 0,
                extra_bed_amount REAL NOT NULL DEFAULT 0.0,
                taxable_amount REAL NOT NULL DEFAULT 0.0,
                cgst_amount REAL NOT NULL DEFAULT 0.0,
                sgst_amount REAL NOT NULL DEFAULT 0.0,
                line_total REAL NOT NULL DEFAULT 0.0
            );

            CREATE TABLE IF NOT EXISTS bill_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
                payment_order INTEGER NOT NULL DEFAULT 0,
                payment_date TEXT NOT NULL,
                payment_type TEXT NOT NULL DEFAULT 'Cash',
                amount REAL NOT NULL DEFAULT 0.0
            );

            CREATE INDEX IF NOT EXISTS idx_bills_arrival_date ON bills(arrival_date);
            CREATE INDEX IF NOT EXISTS idx_bills_bill_date ON bills(bill_date);
            CREATE INDEX IF NOT EXISTS idx_bills_guest_name ON bills(guest_name);
            CREATE INDEX IF NOT EXISTS idx_bills_balance_due ON bills(balance_due);
            CREATE INDEX IF NOT EXISTS idx_customers_name ON customers(name);
            CREATE INDEX IF NOT EXISTS idx_customers_contact ON customers(contact);
            """
        )

        now = _now_iso()
        conn.execute(
            """
            INSERT OR IGNORE INTO settings (
                id, hotel_name, address, phones, email, website, gstin,
                hsn_code, gst_enabled, cgst_rate, sgst_rate,
                invoice_prefix, next_invoice_number, invoice_padding,
                default_checkin_time, default_checkout_time, terms_policy, updated_at
            ) VALUES (
                1, '', '', '', '', '', '',
                '9963', 1, 2.5, 2.5,
                '037-', 1, 5,
                '12:00 PM', '10:00 AM', '', ?
            )
            """,
            (now,),
        )

    def _migrate_v2(self, conn: sqlite3.Connection) -> None:
        """Add bill status and soft-delete (Recycle Bin) support."""
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(bills)").fetchall()}
        if "status" not in cols:
            conn.execute("ALTER TABLE bills ADD COLUMN status TEXT NOT NULL DEFAULT 'Confirmed'")
        if "deleted_at" not in cols:
            conn.execute("ALTER TABLE bills ADD COLUMN deleted_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bills_deleted_at ON bills(deleted_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bills_status ON bills(status)")

    def _migrate_v3(self, conn: sqlite3.Connection) -> None:
        """Add PDF layout mode, footer text, manager signature/stamp, and UPI QR settings."""
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(settings)").fetchall()}
        additions = [
            ("pdf_layout", "TEXT NOT NULL DEFAULT 'classic'"),
            ("footer_text", "TEXT NOT NULL DEFAULT 'E. & O.E.'"),
            ("signature_data", "BLOB"),
            ("signature_filename", "TEXT NOT NULL DEFAULT ''"),
            ("upi_id", "TEXT NOT NULL DEFAULT ''"),
            ("upi_payee_name", "TEXT NOT NULL DEFAULT ''"),
        ]
        for col_name, col_def in additions:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE settings ADD COLUMN {col_name} {col_def}")

    def _migrate_v4(self, conn: sqlite3.Connection) -> None:
        """Add setup wizard flag, slabs, extra bed rate, discount, round-off, service lines, and extended guest fields."""
        s_cols = {row["name"] for row in conn.execute("PRAGMA table_info(settings)").fetchall()}
        s_adds = [
            ("setup_completed", "INTEGER NOT NULL DEFAULT 0"),
            ("extra_bed_rate", "REAL NOT NULL DEFAULT 0.0"),
            ("use_tariff_slabs", "INTEGER NOT NULL DEFAULT 0"),
            ("round_off_enabled", "INTEGER NOT NULL DEFAULT 0"),
            ("gst_slabs_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("cancellation_tiers_json", "TEXT NOT NULL DEFAULT '[]'"),
        ]
        for col_name, col_def in s_adds:
            if col_name not in s_cols:
                conn.execute(f"ALTER TABLE settings ADD COLUMN {col_name} {col_def}")

        # Seed default editable slabs/tiers if empty; mark setup_completed=1 for upgraded non-empty hotels
        row = conn.execute("SELECT hotel_name, gst_slabs_json, cancellation_tiers_json FROM settings WHERE id = 1").fetchone()
        if row:
            slabs_json = row["gst_slabs_json"] if row["gst_slabs_json"] and row["gst_slabs_json"] != "[]" else json.dumps(DEFAULT_GST_SLABS)
            tiers_json = row["cancellation_tiers_json"] if row["cancellation_tiers_json"] and row["cancellation_tiers_json"] != "[]" else json.dumps(DEFAULT_CANCELLATION_TIERS)
            setup_done = 1 if (row["hotel_name"] or "").strip() else 0
            conn.execute(
                """
                UPDATE settings SET
                    gst_slabs_json = ?,
                    cancellation_tiers_json = ?,
                    setup_completed = CASE WHEN setup_completed = 1 THEN 1 ELSE ? END
                WHERE id = 1
                """,
                (slabs_json, tiers_json, setup_done),
            )

        c_cols = {row["name"] for row in conn.execute("PRAGMA table_info(customers)").fetchall()}
        for col_name, col_def in [("address", "TEXT NOT NULL DEFAULT ''"), ("state", "TEXT NOT NULL DEFAULT ''")]:
            if col_name not in c_cols:
                conn.execute(f"ALTER TABLE customers ADD COLUMN {col_name} {col_def}")

        b_cols = {row["name"] for row in conn.execute("PRAGMA table_info(bills)").fetchall()}
        b_adds = [
            ("guest_address", "TEXT NOT NULL DEFAULT ''"),
            ("guest_state", "TEXT NOT NULL DEFAULT ''"),
            ("booking_source", "TEXT NOT NULL DEFAULT ''"),
            ("advance_note", "TEXT NOT NULL DEFAULT ''"),
            ("discount_type", "TEXT NOT NULL DEFAULT 'none'"),
            ("discount_value", "REAL NOT NULL DEFAULT 0.0"),
            ("discount_amount", "REAL NOT NULL DEFAULT 0.0"),
            ("round_off", "REAL NOT NULL DEFAULT 0.0"),
            ("cancellation_charge", "REAL NOT NULL DEFAULT 0.0"),
            ("cancellation_note", "TEXT NOT NULL DEFAULT ''"),
        ]
        for col_name, col_def in b_adds:
            if col_name not in b_cols:
                conn.execute(f"ALTER TABLE bills ADD COLUMN {col_name} {col_def}")

        rl_cols = {row["name"] for row in conn.execute("PRAGMA table_info(bill_room_lines)").fetchall()}
        rl_adds = [
            ("cgst_rate", "REAL NOT NULL DEFAULT 2.5"),
            ("sgst_rate", "REAL NOT NULL DEFAULT 2.5"),
            ("extra_bed_rate", "REAL NOT NULL DEFAULT 0.0"),
        ]
        for col_name, col_def in rl_adds:
            if col_name not in rl_cols:
                conn.execute(f"ALTER TABLE bill_room_lines ADD COLUMN {col_name} {col_def}")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bill_service_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
                line_order INTEGER NOT NULL DEFAULT 0,
                description TEXT NOT NULL DEFAULT '',
                hsn_code TEXT NOT NULL DEFAULT '9963',
                qty REAL NOT NULL DEFAULT 1.0,
                rate REAL NOT NULL DEFAULT 0.0,
                amount REAL NOT NULL DEFAULT 0.0,
                gst_rate REAL NOT NULL DEFAULT 5.0,
                cgst_amount REAL NOT NULL DEFAULT 0.0,
                sgst_amount REAL NOT NULL DEFAULT 0.0,
                line_total REAL NOT NULL DEFAULT 0.0
            )
            """
        )

    # ------------------------------------------------------------------
    # Backups (Daily Auto-backup + Export / Import)
    # ------------------------------------------------------------------
    def _backup_to_path(self, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        temp_dest = dest_path.with_suffix(dest_path.suffix + ".tmp")
        if temp_dest.exists():
            temp_dest.unlink()
        with self.connect() as src_conn:
            with contextlib.closing(sqlite3.connect(str(temp_dest))) as dst_conn:
                src_conn.backup(dst_conn)
        temp_dest.replace(dest_path)
        return dest_path

    def perform_daily_backup(self, today: date | None = None, keep_last: int = 10) -> Path | None:
        """Create today's backup if missing and retain only the newest `keep_last` daily backups."""
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        target_date = today or date.today()
        daily_name = f"backup_{target_date.strftime('%Y-%m-%d')}.db"
        daily_path = self.backups_dir / daily_name

        created: Path | None = None
        if not daily_path.exists():
            created = self._backup_to_path(daily_path)

        backups = sorted(
            [p for p in self.backups_dir.glob("backup_*.db") if p.is_file()],
            key=lambda p: p.name,
        )
        while len(backups) > keep_last:
            oldest = backups.pop(0)
            try:
                oldest.unlink()
            except OSError:
                pass
        return created

    def list_backups(self) -> list[Path]:
        """Return backup files sorted newest first."""
        if not self.backups_dir.exists():
            return []
        return sorted(
            [p for p in self.backups_dir.glob("*.db") if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )

    def export_backup(self, dest_path: Path) -> Path:
        """Write a clean atomic SQLite snapshot to the user-specified path."""
        return self._backup_to_path(Path(dest_path))

    def import_backup(self, source_path: Path, save_safety_backup: bool = True) -> None:
        """Validate a backup SQLite DB, save a safety backup, replace active DB, and migrate."""
        src = Path(source_path)
        if not src.exists() or not src.is_file():
            raise InvalidBackupError("Selected backup file does not exist.")

        required_tables = {"settings", "bills", "bill_room_lines", "bill_payments", "customers"}
        try:
            with contextlib.closing(sqlite3.connect(f"file:{src}?mode=ro", uri=True)) as check_conn:
                integrity = check_conn.execute("PRAGMA quick_check;").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise InvalidBackupError("Selected file failed SQLite integrity check.")
                rows = check_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                tables = {r[0] for r in rows}
                if not required_tables.issubset(tables):
                    missing = sorted(required_tables - tables)
                    raise InvalidBackupError(
                        f"Selected database is missing required tables: {', '.join(missing)}"
                    )
        except sqlite3.DatabaseError as exc:
            raise InvalidBackupError(f"Invalid SQLite database file: {exc}") from exc

        if save_safety_backup and self.db_path.exists():
            safety_name = f"pre_import_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            self._backup_to_path(self.backups_dir / safety_name)

        temp_db = self.db_path.with_suffix(".import_tmp")
        if temp_db.exists():
            temp_db.unlink()
        with contextlib.closing(sqlite3.connect(str(src))) as src_conn:
            with contextlib.closing(sqlite3.connect(str(temp_db))) as dst_conn:
                src_conn.backup(dst_conn)

        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(self.db_path) + suffix)
            if sidecar.exists():
                try:
                    sidecar.unlink()
                except OSError:
                    pass

        temp_db.replace(self.db_path)
        self.initialize()

    # ------------------------------------------------------------------
    # Settings, Room Types, Meal Plans, Sample Data
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
            if not row:
                return {}
            data = dict(row)
            try:
                data["gst_slabs"] = json.loads(data.get("gst_slabs_json") or "[]") or list(DEFAULT_GST_SLABS)
            except Exception:
                data["gst_slabs"] = list(DEFAULT_GST_SLABS)
            try:
                data["cancellation_tiers"] = json.loads(data.get("cancellation_tiers_json") or "[]") or list(DEFAULT_CANCELLATION_TIERS)
            except Exception:
                data["cancellation_tiers"] = list(DEFAULT_CANCELLATION_TIERS)
            return data

    def save_settings(self, data: dict[str, Any]) -> None:
        now = _now_iso()
        pdf_layout = str(data.get("pdf_layout", "classic")).strip().lower()
        if pdf_layout not in ("classic", "modern"):
            pdf_layout = "classic"
        gst_slabs_val = data.get("gst_slabs")
        if isinstance(gst_slabs_val, list):
            gst_slabs_json = json.dumps(gst_slabs_val)
        else:
            gst_slabs_json = str(data.get("gst_slabs_json") or json.dumps(DEFAULT_GST_SLABS))

        tiers_val = data.get("cancellation_tiers")
        if isinstance(tiers_val, list):
            tiers_json = json.dumps(tiers_val)
        else:
            tiers_json = str(data.get("cancellation_tiers_json") or json.dumps(DEFAULT_CANCELLATION_TIERS))

        with self.connect() as conn:
            conn.execute(
                """
                UPDATE settings SET
                    hotel_name = ?,
                    logo_data = ?,
                    logo_filename = ?,
                    address = ?,
                    phones = ?,
                    email = ?,
                    website = ?,
                    gstin = ?,
                    hsn_code = ?,
                    gst_enabled = ?,
                    cgst_rate = ?,
                    sgst_rate = ?,
                    invoice_prefix = ?,
                    next_invoice_number = ?,
                    invoice_padding = ?,
                    default_checkin_time = ?,
                    default_checkout_time = ?,
                    terms_policy = ?,
                    pdf_layout = ?,
                    footer_text = ?,
                    signature_data = ?,
                    signature_filename = ?,
                    upi_id = ?,
                    upi_payee_name = ?,
                    setup_completed = ?,
                    extra_bed_rate = ?,
                    use_tariff_slabs = ?,
                    round_off_enabled = ?,
                    gst_slabs_json = ?,
                    cancellation_tiers_json = ?,
                    updated_at = ?
                WHERE id = 1
                """,
                (
                    str(data.get("hotel_name", "")).strip(),
                    data.get("logo_data"),
                    str(data.get("logo_filename", "")).strip(),
                    str(data.get("address", "")).strip(),
                    str(data.get("phones", "")).strip(),
                    str(data.get("email", "")).strip(),
                    str(data.get("website", "")).strip(),
                    str(data.get("gstin", "")).strip().upper(),
                    str(data.get("hsn_code", "9963")).strip() or "9963",
                    1 if data.get("gst_enabled", True) else 0,
                    float(data.get("cgst_rate", 2.5)),
                    float(data.get("sgst_rate", 2.5)),
                    str(data.get("invoice_prefix", "")),
                    max(1, int(data.get("next_invoice_number", 1))),
                    max(1, int(data.get("invoice_padding", 5))),
                    str(data.get("default_checkin_time", "12:00 PM")).strip() or "12:00 PM",
                    str(data.get("default_checkout_time", "10:00 AM")).strip() or "10:00 AM",
                    str(data.get("terms_policy", "")),
                    pdf_layout,
                    str(data.get("footer_text", "E. & O.E.")).strip(),
                    data.get("signature_data"),
                    str(data.get("signature_filename", "")).strip(),
                    str(data.get("upi_id", "")).strip(),
                    str(data.get("upi_payee_name", "")).strip(),
                    1 if data.get("setup_completed", 1) else 0,
                    max(0.0, float(data.get("extra_bed_rate", 0.0))),
                    1 if data.get("use_tariff_slabs", 0) else 0,
                    1 if data.get("round_off_enabled", 0) else 0,
                    gst_slabs_json,
                    tiers_json,
                    now,
                ),
            )

    def load_sample_data(self, include_sample_bills: bool = True) -> None:
        """Populate optional sample hotel profile, room types, meal plans, terms, and sample bill."""
        s = self.get_settings()
        if not (s.get("hotel_name") or "").strip():
            s["hotel_name"] = "Grand Heritage Hotel"
            s["address"] = "Station Road, City Center"
            s["phones"] = "+91 98765 43210"
            s["email"] = "reservations@grandheritage.example"
        if not (s.get("terms_policy") or "").strip():
            s["terms_policy"] = DEFAULT_TERMS_POLICY
        s["extra_bed_rate"] = float(s.get("extra_bed_rate") or 500.0)
        s["setup_completed"] = 1
        self.save_settings(s)

        if not self.list_room_types():
            self.replace_room_types(
                [
                    {"name": name, "default_rate": rate, "hsn_code": hsn}
                    for name, rate, hsn in DEFAULT_ROOM_TYPES
                ]
            )
        if not self.list_meal_plans():
            self.replace_meal_plans(list(DEFAULT_MEAL_PLANS))

        if include_sample_bills and not self.list_bills():
            today = date.today().strftime("%Y-%m-%d")
            tomorrow = date.fromordinal(date.today().toordinal() + 1).strftime("%Y-%m-%d")
            self.save_bill(
                {
                    "invoice_no": self.get_next_invoice_no(),
                    "register_no": "REG-001",
                    "bill_date": today,
                    "guest_name": "Sample Guest",
                    "guest_contact": "9876543210",
                    "guest_company": "Sample Travels",
                    "arrival_date": today,
                    "departure_date": tomorrow,
                    "total_persons": 2,
                    "meal_plan": DEFAULT_MEAL_PLANS[1],
                    "notes": "Sample booking voucher",
                    "room_lines": [
                        {
                            "room_type": "Deluxe Room",
                            "hsn_code": "9963",
                            "checkin_datetime": f"{today} 12:00",
                            "checkout_datetime": f"{tomorrow} 10:00",
                            "days": 1,
                            "rate": 3500.0,
                            "extra_bed_qty": 0,
                            "extra_bed_rate": 500.0,
                            "extra_bed_amount": 0.0,
                            "cgst_rate": 2.5,
                            "sgst_rate": 2.5,
                        }
                    ],
                    "payments": [],
                }
            )

    def get_next_invoice_no(self) -> str:
        with self.connect() as conn:
            s = dict(conn.execute("SELECT * FROM settings WHERE id = 1").fetchone() or {})
            prefix = str(s.get("invoice_prefix", "037-"))
            num = max(1, int(s.get("next_invoice_number", 1)))
            padding = max(1, int(s.get("invoice_padding", 5)))
            existing = {
                row["invoice_no"] for row in conn.execute("SELECT invoice_no FROM bills").fetchall()
            }
            for _ in range(100_000):
                candidate = format_invoice_number(prefix, num, padding)
                if candidate not in existing:
                    return candidate
                num += 1
            return format_invoice_number(prefix, num, padding)

    def list_room_types(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM room_types ORDER BY sort_order ASC, name ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def replace_room_types(self, items: list[dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM room_types")
            for idx, item in enumerate(items):
                name = str(item.get("name", "")).strip()
                if not name:
                    continue
                rate = max(0.0, float(item.get("default_rate", 0.0)))
                hsn = str(item.get("hsn_code", "9963")).strip() or "9963"
                conn.execute(
                    """
                    INSERT INTO room_types (name, default_rate, hsn_code, sort_order)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        default_rate = excluded.default_rate,
                        hsn_code = excluded.hsn_code,
                        sort_order = excluded.sort_order
                    """,
                    (name, rate, hsn, idx),
                )
            conn.commit()

    def list_meal_plans(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM meal_plans ORDER BY sort_order ASC, name ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def replace_meal_plans(self, names: list[str]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM meal_plans")
            for idx, raw in enumerate(names):
                name = str(raw).strip()
                if not name:
                    continue
                conn.execute(
                    """
                    INSERT INTO meal_plans (name, sort_order)
                    VALUES (?, ?)
                    ON CONFLICT(name) DO UPDATE SET sort_order = excluded.sort_order
                    """,
                    (name, idx),
                )
            conn.commit()

    # ------------------------------------------------------------------
    # Customers
    # ------------------------------------------------------------------
    def list_customers(self, search: str = "") -> list[dict[str, Any]]:
        q = f"%{search.strip().lower()}%"
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.*,
                    COUNT(b.id) AS bill_count,
                    COALESCE(SUM(b.grand_total), 0.0) AS total_billed
                FROM customers c
                LEFT JOIN bills b ON b.customer_id = c.id AND b.deleted_at IS NULL
                WHERE (
                    ? = '%%'
                    OR LOWER(c.name) LIKE ?
                    OR LOWER(c.contact) LIKE ?
                    OR LOWER(c.company) LIKE ?
                    OR LOWER(c.gstin) LIKE ?
                    OR LOWER(c.email) LIKE ?
                )
                GROUP BY c.id
                ORDER BY LOWER(c.name) ASC, c.id DESC
                """,
                (q, q, q, q, q, q),
            ).fetchall()
            return [dict(r) for r in rows]

    def search_customers(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = f"%{query.strip().lower()}%"
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM customers
                WHERE LOWER(name) LIKE ?
                   OR LOWER(contact) LIKE ?
                   OR LOWER(company) LIKE ?
                   OR LOWER(gstin) LIKE ?
                ORDER BY updated_at DESC, LOWER(name) ASC
                LIMIT ?
                """,
                (q, q, q, q, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_customer(self, customer_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            return dict(row) if row else None

    def save_customer(self, data: dict[str, Any], customer_id: int | None = None) -> int:
        now = _now_iso()
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("Customer name is required.")
        gstin = str(data.get("gstin", "")).strip().upper()
        company = str(data.get("company", "")).strip()
        contact = str(data.get("contact", "")).strip()
        email = str(data.get("email", "")).strip()
        address = str(data.get("address", "")).strip()
        state = str(data.get("state", "")).strip()

        with self.connect() as conn:
            if customer_id is not None:
                conn.execute(
                    """
                    UPDATE customers SET
                        name = ?, gstin = ?, company = ?, contact = ?, email = ?,
                        address = ?, state = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (name, gstin, company, contact, email, address, state, now, customer_id),
                )
                return customer_id

            cur = conn.execute(
                """
                INSERT INTO customers (name, gstin, company, contact, email, address, state, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, gstin, company, contact, email, address, state, now, now),
            )
            return int(cur.lastrowid)

    def delete_customer(self, customer_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))

    def find_duplicate_customers(self) -> list[list[dict[str, Any]]]:
        """Group potential duplicate customers by normalized contact or normalized name."""
        customers = self.list_customers()
        groups: dict[str, list[dict[str, Any]]] = {}
        for c in customers:
            contact_digits = "".join(ch for ch in (c.get("contact") or "") if ch.isdigit())
            if len(contact_digits) >= 7:
                key = f"phone:{contact_digits[-10:]}"
            else:
                name_key = " ".join((c.get("name") or "").lower().split())
                if not name_key:
                    continue
                key = f"name:{name_key}"
            groups.setdefault(key, []).append(c)
        return [grp for grp in groups.values() if len(grp) > 1]

    def merge_customers(self, keep_id: int, merge_ids: list[int]) -> None:
        """Merge duplicate customers into keep_id, repointing all bills cleanly."""
        others = [int(mid) for mid in merge_ids if int(mid) != int(keep_id)]
        if not others:
            return
        now = _now_iso()
        with self.connect() as conn:
            master = conn.execute("SELECT * FROM customers WHERE id = ?", (keep_id,)).fetchone()
            if not master:
                raise ValueError("Target master customer does not exist.")
            merged = dict(master)
            for mid in others:
                row = conn.execute("SELECT * FROM customers WHERE id = ?", (mid,)).fetchone()
                if not row:
                    continue
                for field in ("gstin", "company", "contact", "email", "address", "state"):
                    if not (merged.get(field) or "").strip() and (row[field] or "").strip():
                        merged[field] = row[field]
                conn.execute("UPDATE bills SET customer_id = ? WHERE customer_id = ?", (keep_id, mid))
                conn.execute("DELETE FROM customers WHERE id = ?", (mid,))

            conn.execute(
                """
                UPDATE customers SET
                    gstin = ?, company = ?, contact = ?, email = ?, address = ?, state = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged.get("gstin", ""),
                    merged.get("company", ""),
                    merged.get("contact", ""),
                    merged.get("email", ""),
                    merged.get("address", ""),
                    merged.get("state", ""),
                    now,
                    keep_id,
                ),
            )

    def _upsert_customer_for_bill(
        self,
        conn: sqlite3.Connection,
        customer_id: int | None,
        guest_name: str,
        guest_gstin: str,
        guest_company: str,
        guest_contact: str,
        guest_email: str,
        guest_address: str,
        guest_state: str,
        now: str,
    ) -> int | None:
        name = guest_name.strip()
        if not name:
            return None

        contact = guest_contact.strip()
        company = guest_company.strip()
        gstin = guest_gstin.strip().upper()
        email = guest_email.strip()
        address = guest_address.strip()
        state = guest_state.strip()

        if customer_id is not None:
            existing = conn.execute(
                "SELECT * FROM customers WHERE id = ?", (customer_id,)
            ).fetchone()
            if existing and existing["name"].strip().lower() == name.lower():
                conn.execute(
                    """
                    UPDATE customers SET
                        gstin = COALESCE(NULLIF(?, ''), gstin),
                        company = COALESCE(NULLIF(?, ''), company),
                        contact = COALESCE(NULLIF(?, ''), contact),
                        email = COALESCE(NULLIF(?, ''), email),
                        address = COALESCE(NULLIF(?, ''), address),
                        state = COALESCE(NULLIF(?, ''), state),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (gstin, company, contact, email, address, state, now, customer_id),
                )
                return customer_id

        if contact:
            match = conn.execute(
                "SELECT * FROM customers WHERE LOWER(name) = LOWER(?) AND contact = ? LIMIT 1",
                (name, contact),
            ).fetchone()
        else:
            match = conn.execute(
                "SELECT * FROM customers WHERE LOWER(name) = LOWER(?) AND contact = '' LIMIT 1",
                (name,),
            ).fetchone()

        if match:
            cid = int(match["id"])
            conn.execute(
                """
                UPDATE customers SET
                    gstin = COALESCE(NULLIF(?, ''), gstin),
                    company = COALESCE(NULLIF(?, ''), company),
                    contact = COALESCE(NULLIF(?, ''), contact),
                    email = COALESCE(NULLIF(?, ''), email),
                    address = COALESCE(NULLIF(?, ''), address),
                    state = COALESCE(NULLIF(?, ''), state),
                    updated_at = ?
                WHERE id = ?
                """,
                (gstin, company, contact, email, address, state, now, cid),
            )
            return cid

        cur = conn.execute(
            """
            INSERT INTO customers (name, gstin, company, contact, email, address, state, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (name, gstin, company, contact, email, address, state, now, now),
        )
        return int(cur.lastrowid)

    # ------------------------------------------------------------------
    # Bills
    # ------------------------------------------------------------------
    def save_bill(self, bill_data: dict[str, Any], bill_id: int | None = None) -> int:
        """Create or update a bill with its room lines, payments, and auto-saved customer."""
        now = _now_iso()
        invoice_no = validate_invoice_no(str(bill_data.get("invoice_no", "")))

        guest_name = str(bill_data.get("guest_name", "")).strip()
        if not guest_name:
            raise ValueError("Guest name is required.")

        status = str(bill_data.get("status", "Confirmed")).strip() or "Confirmed"
        if status not in BILL_STATUSES:
            status = "Confirmed"

        gst_enabled = bool(bill_data.get("gst_enabled", True))
        cgst_rate = float(bill_data.get("cgst_rate", 2.5))
        sgst_rate = float(bill_data.get("sgst_rate", 2.5))

        raw_lines = bill_data.get("room_lines", []) or []
        computed_lines: list[dict[str, Any]] = []
        for idx, line in enumerate(raw_lines):
            l_cgst_rate = float(line.get("cgst_rate", cgst_rate))
            l_sgst_rate = float(line.get("sgst_rate", sgst_rate))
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
                    "line_order": idx,
                    "room_type": str(line.get("room_type", "")).strip(),
                    "hsn_code": str(line.get("hsn_code", "9963")).strip() or "9963",
                    "checkin_datetime": str(line.get("checkin_datetime", "")).strip(),
                    "checkout_datetime": str(line.get("checkout_datetime", "")).strip(),
                    "days": max(0.0, float(line.get("days", 1))),
                    "rate": max(0.0, float(line.get("rate", 0.0))),
                    "amount": calc["amount"],
                    "extra_bed_qty": max(0, int(line.get("extra_bed_qty", 0))),
                    "extra_bed_rate": max(0.0, float(line.get("extra_bed_rate", 0.0))),
                    "extra_bed_amount": max(0.0, float(line.get("extra_bed_amount", 0.0))),
                    "taxable_amount": calc["taxable_amount"],
                    "cgst_rate": l_cgst_rate,
                    "sgst_rate": l_sgst_rate,
                    "cgst_amount": calc["cgst_amount"],
                    "sgst_amount": calc["sgst_amount"],
                    "line_total": calc["line_total"],
                }
            )

        raw_services = bill_data.get("service_lines", []) or []
        computed_services: list[dict[str, Any]] = []
        for idx, svc in enumerate(raw_services):
            s_gst_rate = float(svc.get("gst_rate", cgst_rate + sgst_rate))
            sc = calculate_service_line(
                qty=float(svc.get("qty", 1)),
                rate=float(svc.get("rate", 0.0)),
                gst_enabled=gst_enabled,
                gst_rate=s_gst_rate,
            )
            computed_services.append(
                {
                    "line_order": idx,
                    "description": str(svc.get("description", "")).strip(),
                    "hsn_code": str(svc.get("hsn_code", "9963")).strip() or "9963",
                    "qty": max(0.0, float(svc.get("qty", 1))),
                    "rate": max(0.0, float(svc.get("rate", 0.0))),
                    "amount": sc["amount"],
                    "gst_rate": s_gst_rate,
                    "cgst_amount": sc["cgst_amount"],
                    "sgst_amount": sc["sgst_amount"],
                    "line_total": sc["line_total"],
                }
            )

        raw_payments = bill_data.get("payments", []) or []
        clean_payments: list[dict[str, Any]] = []
        for idx, pay in enumerate(raw_payments):
            amt = max(0.0, round_money(float(pay.get("amount", 0.0))))
            clean_payments.append(
                {
                    "payment_order": idx,
                    "payment_date": str(pay.get("payment_date", date.today().strftime("%Y-%m-%d"))).strip(),
                    "payment_type": str(pay.get("payment_type", "Cash")).strip() or "Cash",
                    "amount": amt,
                }
            )

        discount_type = str(bill_data.get("discount_type", "none")).strip().lower()
        if discount_type not in ("none", "percent", "fixed"):
            discount_type = "none"
        discount_value = max(0.0, float(bill_data.get("discount_value", 0.0)))
        round_off_enabled = bool(bill_data.get("round_off_enabled", False))

        totals = calculate_bill_totals(
            computed_lines,
            clean_payments,
            service_lines=computed_services,
            discount_type=discount_type,
            discount_value=discount_value,
            round_off_enabled=round_off_enabled,
        )
        raw_bill_date = str(bill_data.get("bill_date", "")).strip()

        with self.connect() as conn:
            dup = conn.execute(
                "SELECT id FROM bills WHERE invoice_no = ? AND (? IS NULL OR id != ?)",
                (invoice_no, bill_id, bill_id),
            ).fetchone()
            if dup:
                raise DuplicateInvoiceError(f"Invoice number '{invoice_no}' already exists.")

            customer_id = self._upsert_customer_for_bill(
                conn=conn,
                customer_id=bill_data.get("customer_id"),
                guest_name=guest_name,
                guest_gstin=str(bill_data.get("guest_gstin", "")),
                guest_company=str(bill_data.get("guest_company", "")),
                guest_contact=str(bill_data.get("guest_contact", "")),
                guest_email=str(bill_data.get("guest_email", "")),
                guest_address=str(bill_data.get("guest_address", "")),
                guest_state=str(bill_data.get("guest_state", "")),
                now=now,
            )

            bill_date = raw_bill_date
            if bill_id is not None and not bill_date:
                existing_row = conn.execute(
                    "SELECT bill_date FROM bills WHERE id = ?", (bill_id,)
                ).fetchone()
                if existing_row:
                    bill_date = existing_row["bill_date"]
            if not bill_date:
                bill_date = date.today().strftime("%Y-%m-%d")

            params = (
                invoice_no,
                str(bill_data.get("register_no", "")).strip(),
                bill_date,
                customer_id,
                guest_name,
                str(bill_data.get("guest_gstin", "")).strip().upper(),
                str(bill_data.get("guest_company", "")).strip(),
                str(bill_data.get("guest_contact", "")).strip(),
                str(bill_data.get("guest_email", "")).strip(),
                str(bill_data.get("guest_address", "")).strip(),
                str(bill_data.get("guest_state", "")).strip(),
                str(bill_data.get("booking_source", "")).strip(),
                str(bill_data.get("advance_note", "")).strip(),
                str(bill_data.get("arrival_date", bill_date)).strip(),
                str(bill_data.get("departure_date", bill_date)).strip(),
                max(1, int(bill_data.get("total_persons", 1))),
                str(bill_data.get("meal_plan", "")).strip(),
                str(bill_data.get("notes", "")).strip(),
                1 if gst_enabled else 0,
                cgst_rate,
                sgst_rate,
                discount_type,
                discount_value,
                totals["discount_amount"],
                totals["round_off"],
                max(0.0, float(bill_data.get("cancellation_charge", 0.0))),
                str(bill_data.get("cancellation_note", "")).strip(),
                totals["total_before_tax"],
                totals["total_cgst"],
                totals["total_sgst"],
                totals["gst_amount"],
                totals["grand_total"],
                totals["total_paid"],
                totals["balance_due"],
                status,
            )

            if bill_id is None:
                cur = conn.execute(
                    """
                    INSERT INTO bills (
                        invoice_no, register_no, bill_date, customer_id,
                        guest_name, guest_gstin, guest_company, guest_contact, guest_email,
                        guest_address, guest_state, booking_source, advance_note,
                        arrival_date, departure_date, total_persons, meal_plan, notes,
                        gst_enabled, cgst_rate, sgst_rate,
                        discount_type, discount_value, discount_amount, round_off,
                        cancellation_charge, cancellation_note,
                        total_before_tax, total_cgst, total_sgst, gst_amount, grand_total,
                        total_paid, balance_due, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*params, now, now),
                )
                saved_id = int(cur.lastrowid)

                s_row = conn.execute(
                    "SELECT invoice_prefix, next_invoice_number, invoice_padding FROM settings WHERE id = 1"
                ).fetchone()
                if s_row:
                    prefix = str(s_row["invoice_prefix"])
                    num = int(s_row["next_invoice_number"])
                    padding = int(s_row["invoice_padding"])
                    used_set = {
                        r["invoice_no"] for r in conn.execute("SELECT invoice_no FROM bills").fetchall()
                    }
                    while format_invoice_number(prefix, num, padding) in used_set:
                        num += 1
                    if num != int(s_row["next_invoice_number"]):
                        conn.execute(
                            "UPDATE settings SET next_invoice_number = ?, updated_at = ? WHERE id = 1",
                            (num, now),
                        )
            else:
                conn.execute(
                    """
                    UPDATE bills SET
                        invoice_no = ?, register_no = ?, bill_date = ?, customer_id = ?,
                        guest_name = ?, guest_gstin = ?, guest_company = ?, guest_contact = ?, guest_email = ?,
                        guest_address = ?, guest_state = ?, booking_source = ?, advance_note = ?,
                        arrival_date = ?, departure_date = ?, total_persons = ?, meal_plan = ?, notes = ?,
                        gst_enabled = ?, cgst_rate = ?, sgst_rate = ?,
                        discount_type = ?, discount_value = ?, discount_amount = ?, round_off = ?,
                        cancellation_charge = ?, cancellation_note = ?,
                        total_before_tax = ?, total_cgst = ?, total_sgst = ?, gst_amount = ?, grand_total = ?,
                        total_paid = ?, balance_due = ?, status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (*params, now, bill_id),
                )
                saved_id = bill_id
                conn.execute("DELETE FROM bill_room_lines WHERE bill_id = ?", (saved_id,))
                conn.execute("DELETE FROM bill_service_lines WHERE bill_id = ?", (saved_id,))
                conn.execute("DELETE FROM bill_payments WHERE bill_id = ?", (saved_id,))

            for line in computed_lines:
                conn.execute(
                    """
                    INSERT INTO bill_room_lines (
                        bill_id, line_order, room_type, hsn_code,
                        checkin_datetime, checkout_datetime, days, rate, amount,
                        extra_bed_qty, extra_bed_rate, extra_bed_amount, taxable_amount,
                        cgst_rate, sgst_rate, cgst_amount, sgst_amount, line_total
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        saved_id,
                        line["line_order"],
                        line["room_type"],
                        line["hsn_code"],
                        line["checkin_datetime"],
                        line["checkout_datetime"],
                        line["days"],
                        line["rate"],
                        line["amount"],
                        line["extra_bed_qty"],
                        line["extra_bed_rate"],
                        line["extra_bed_amount"],
                        line["taxable_amount"],
                        line["cgst_rate"],
                        line["sgst_rate"],
                        line["cgst_amount"],
                        line["sgst_amount"],
                        line["line_total"],
                    ),
                )

            for svc in computed_services:
                conn.execute(
                    """
                    INSERT INTO bill_service_lines (
                        bill_id, line_order, description, hsn_code, qty, rate, amount,
                        gst_rate, cgst_amount, sgst_amount, line_total
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        saved_id,
                        svc["line_order"],
                        svc["description"],
                        svc["hsn_code"],
                        svc["qty"],
                        svc["rate"],
                        svc["amount"],
                        svc["gst_rate"],
                        svc["cgst_amount"],
                        svc["sgst_amount"],
                        svc["line_total"],
                    ),
                )

            for pay in clean_payments:
                conn.execute(
                    """
                    INSERT INTO bill_payments (
                        bill_id, payment_order, payment_date, payment_type, amount
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        saved_id,
                        pay["payment_order"],
                        pay["payment_date"],
                        pay["payment_type"],
                        pay["amount"],
                    ),
                )

            return saved_id

    def get_bill(self, bill_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()
            if not row:
                return None
            bill = dict(row)
            lines = conn.execute(
                "SELECT * FROM bill_room_lines WHERE bill_id = ? ORDER BY line_order ASC, id ASC",
                (bill_id,),
            ).fetchall()
            services = conn.execute(
                "SELECT * FROM bill_service_lines WHERE bill_id = ? ORDER BY line_order ASC, id ASC",
                (bill_id,),
            ).fetchall()
            payments = conn.execute(
                "SELECT * FROM bill_payments WHERE bill_id = ? ORDER BY payment_order ASC, id ASC",
                (bill_id,),
            ).fetchall()
            bill["room_lines"] = [dict(r) for r in lines]
            bill["service_lines"] = [dict(r) for r in services]
            bill["payments"] = [dict(r) for r in payments]
            return bill

    def list_bills(
        self,
        *,
        search: str = "",
        date_from: str = "",
        date_to: str = "",
        balance_filter: str = "all",
        status_filter: str = "all",
        deleted_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Filter bills by search query, arrival date range, balance status, bill status, or trash state."""
        clauses: list[str] = [
            "b.deleted_at IS NOT NULL" if deleted_only else "b.deleted_at IS NULL"
        ]
        params: list[Any] = []

        q = search.strip().lower()
        if q:
            like = f"%{q}%"
            clauses.append(
                "("
                "LOWER(b.invoice_no) LIKE ? "
                "OR LOWER(b.guest_name) LIKE ? "
                "OR LOWER(b.guest_contact) LIKE ? "
                "OR LOWER(b.guest_company) LIKE ? "
                "OR LOWER(b.register_no) LIKE ?"
                ")"
            )
            params.extend([like, like, like, like, like])

        if date_from:
            clauses.append("b.arrival_date >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("b.arrival_date <= ?")
            params.append(date_to)

        if balance_filter == "due":
            clauses.append("b.balance_due > 0.009")
        elif balance_filter == "paid":
            clauses.append("b.balance_due <= 0.009")

        if status_filter and status_filter != "all":
            clauses.append("b.status = ?")
            params.append(status_filter)

        where_sql = " AND ".join(clauses)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    b.*,
                    COALESCE(GROUP_CONCAT(DISTINCT l.room_type), '') AS room_summary
                FROM bills b
                LEFT JOIN bill_room_lines l ON l.bill_id = b.id
                WHERE {where_sql}
                GROUP BY b.id
                ORDER BY b.arrival_date DESC, b.id DESC
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def soft_delete_bill(self, bill_id: int) -> None:
        now = _now_iso()
        with self.connect() as conn:
            conn.execute(
                "UPDATE bills SET deleted_at = ?, updated_at = ? WHERE id = ?",
                (now, now, bill_id),
            )

    def restore_bill(self, bill_id: int) -> None:
        now = _now_iso()
        with self.connect() as conn:
            conn.execute(
                "UPDATE bills SET deleted_at = NULL, updated_at = ? WHERE id = ?",
                (now, bill_id),
            )

    def permanently_delete_bill(self, bill_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM bills WHERE id = ?", (bill_id,))

    def delete_bill(self, bill_id: int) -> None:
        """Soft-delete a bill into the Recycle Bin."""
        self.soft_delete_bill(bill_id)

    def get_dashboard_summary(self, today_iso: str | None = None) -> dict[str, Any]:
        today_str = today_iso or date.today().strftime("%Y-%m-%d")
        with self.connect() as conn:
            totals = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_bills,
                    COALESCE(SUM(grand_total), 0.0) AS total_billed,
                    COALESCE(SUM(total_paid), 0.0) AS total_collected,
                    COALESCE(SUM(CASE WHEN balance_due > 0.009 THEN balance_due ELSE 0.0 END), 0.0) AS pending_balance,
                    COALESCE(SUM(CASE WHEN balance_due > 0.009 THEN 1 ELSE 0 END), 0) AS pending_count
                FROM bills
                WHERE deleted_at IS NULL AND status != 'Cancelled'
                """
            ).fetchone()

            arrivals = conn.execute(
                """
                SELECT
                    b.*,
                    COALESCE(GROUP_CONCAT(DISTINCT l.room_type), '') AS room_summary
                FROM bills b
                LEFT JOIN bill_room_lines l ON l.bill_id = b.id
                WHERE b.deleted_at IS NULL AND b.status != 'Cancelled' AND b.arrival_date = ?
                GROUP BY b.id
                ORDER BY b.id DESC
                """,
                (today_str,),
            ).fetchall()

            pending_bills = conn.execute(
                """
                SELECT
                    b.*,
                    COALESCE(GROUP_CONCAT(DISTINCT l.room_type), '') AS room_summary
                FROM bills b
                LEFT JOIN bill_room_lines l ON l.bill_id = b.id
                WHERE b.deleted_at IS NULL AND b.status != 'Cancelled' AND b.balance_due > 0.009
                GROUP BY b.id
                ORDER BY b.arrival_date DESC, b.id DESC
                LIMIT 25
                """
            ).fetchall()

            recent_bills = conn.execute(
                """
                SELECT
                    b.*,
                    COALESCE(GROUP_CONCAT(DISTINCT l.room_type), '') AS room_summary
                FROM bills b
                LEFT JOIN bill_room_lines l ON l.bill_id = b.id
                WHERE b.deleted_at IS NULL
                GROUP BY b.id
                ORDER BY b.updated_at DESC, b.id DESC
                LIMIT 15
                """
            ).fetchall()

            return {
                "today_date": today_str,
                "todays_arrivals_count": len(arrivals),
                "todays_arrivals": [dict(r) for r in arrivals],
                "total_bills": int(totals["total_bills"]),
                "total_billed": float(totals["total_billed"]),
                "total_collected": float(totals["total_collected"]),
                "pending_balance": float(totals["pending_balance"]),
                "pending_count": int(totals["pending_count"]),
                "pending_bills": [dict(r) for r in pending_bills],
                "recent_bills": [dict(r) for r in recent_bills],
            }
