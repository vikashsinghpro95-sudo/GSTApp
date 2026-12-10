"""Application entry point for Hotel Billing Software."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import tempfile
import traceback
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database, find_latest_backup
from app.paths import get_app_data_dir, get_backups_dir, get_db_path, get_logs_dir, get_resource_path
from app.pdf_generator import generate_booking_voucher_pdf
from app.ui.main_window import MainWindow
from app.ui.theme import apply_app_theme


def run_smoke_test() -> int:
    """Offline headless startup check used by CI on built executables."""
    if not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    apply_app_theme(app)
    with tempfile.TemporaryDirectory(prefix="hb_smoke_") as tmp_dir:
        tmp = Path(tmp_dir)
        db = Database(db_path=tmp / "smoke.db", backups_dir=tmp / "backups")
        db.load_sample_data(include_sample_bills=True)
        win = MainWindow(db, actor_role="Owner")
        bills = db.list_bills()
        if bills:
            bill = db.get_bill(int(bills[0]["id"]))
            if bill:
                generate_booking_voucher_pdf(bill, db.get_settings(), tmp / "smoke.pdf")
        app.processEvents()
        win.close()
    print("HotelBilling smoke test passed.")
    return 0


def setup_logging() -> Path:
    """Configure rotating file logging inside <app_data_dir>/logs/app.log."""
    log_path = get_logs_dir() / "app.log"
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    # Avoid duplicating handlers if main() is invoked more than once in tests
    if not any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers):
        handler = RotatingFileHandler(
            str(log_path),
            maxBytes=1_000_000,
            backupCount=5,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)
    return log_path


def install_exception_hook(log_path: Path) -> None:
    """Install a global sys.excepthook that logs tracebacks and shows a friendly dialog."""
    logger = logging.getLogger("HotelBilling")

    def _hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logger.error("Unhandled exception:\n%s", tb_text)
        if QtWidgets.QApplication.instance() is not None:
            QtWidgets.QMessageBox.critical(
                None,
                "Unexpected Error",
                "An unexpected error occurred in HotelBilling.\n\n"
                f"Error: {exc_value}\n\n"
                f"Details have been saved to:\n{log_path}",
            )

    sys.excepthook = _hook


def check_restore_missing_database(
    db_path: Path,
    backups_dir: Path,
    prompt_fn=None,
) -> bool:
    """If data.db is missing but backups exist, offer to restore the latest backup."""
    if db_path.exists():
        return False
    latest = find_latest_backup(backups_dir)
    if latest is None:
        return False

    if prompt_fn is None:
        reply = QtWidgets.QMessageBox.question(
            None,
            "Restore Backup Found",
            f"No active database was found at:\n{db_path}\n\n"
            f"A backup was found:\n{latest.name}\n\n"
            "Would you like to restore the latest backup?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.Yes,
        )
        should_restore = reply == QtWidgets.QMessageBox.StandardButton.Yes
    else:
        should_restore = bool(prompt_fn(latest))

    if not should_restore:
        return False

    db = Database(db_path=db_path, backups_dir=backups_dir)
    db.import_backup(latest, save_safety_backup=False)
    return True


def main() -> int:
    if "--smoke-test" in sys.argv:
        return run_smoke_test()

    log_path = setup_logging()
    logger = logging.getLogger("HotelBilling")

    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("HotelBilling")
    app.setOrganizationName("HotelBilling")
    apply_app_theme(app)

    icon_path = get_resource_path("assets/icon.png")
    if icon_path.exists():
        app.setWindowIcon(QtGui.QIcon(str(icon_path)))

    install_exception_hook(log_path)

    # Single-instance lock
    lock_path = get_app_data_dir() / "HotelBilling.lock"
    lock_file = QtCore.QLockFile(str(lock_path))
    lock_file.setStaleLockTime(0)
    if not lock_file.tryLock(100):
        QtWidgets.QMessageBox.warning(
            None,
            "Already Running",
            "HotelBilling is already running in another window.",
        )
        return 0

    try:
        db_path = get_db_path()
        backups_dir = get_backups_dir()
        try:
            check_restore_missing_database(db_path, backups_dir)
        except Exception as exc:
            logger.warning("Startup backup restore check failed: %s", exc)

        try:
            db = Database(db_path=db_path, backups_dir=backups_dir)
        except Exception as exc:
            logger.exception("Database initialization failed")
            QtWidgets.QMessageBox.critical(
                None,
                "Database Initialization Error",
                f"Could not initialize the hotel billing database:\n{exc}\n\nLog: {log_path}",
            )
            return 1

        try:
            ok, check_msg = db.run_daily_integrity_check()
            if not ok:
                logger.error("Database integrity check failed: %s", check_msg)
                QtWidgets.QMessageBox.warning(
                    None,
                    "Database Integrity Warning",
                    "The daily database integrity check reported a potential issue:\n\n"
                    f"{check_msg}\n\n"
                    "Please check Settings -> Import Backup if you see unexpected errors.",
                )
        except Exception as exc:
            logger.warning("Daily integrity check could not complete: %s", exc)

        try:
            db.perform_daily_backup(keep_last=10)
        except Exception as exc:
            logger.warning("Daily auto-backup failed (continuing startup): %s", exc)

        s = db.get_settings()
        if not s.get("setup_completed") and not (s.get("hotel_name") or "").strip():
            from app.ui.setup_wizard import SetupWizard

            wiz = SetupWizard(db)
            wiz.exec()
            s = db.get_settings()

        actor_role = "Owner"
        if s.get("pin_enabled") and (s.get("owner_pin_hash") or "").strip():
            from app.ui.widgets import PinLoginDialog

            pin_dlg = PinLoginDialog(db, title="Unlock HotelBilling")
            if pin_dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted or not pin_dlg.authenticated_role:
                return 0
            actor_role = pin_dlg.authenticated_role

        window = MainWindow(db, actor_role=actor_role)
        window.show()
        return app.exec()
    finally:
        lock_file.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
