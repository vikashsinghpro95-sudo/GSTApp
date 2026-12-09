"""Application entry point for Hotel Billing Software."""

from __future__ import annotations

import sys

from PySide6 import QtWidgets

from app.db import Database
from app.ui.main_window import MainWindow
from app.ui.theme import apply_app_theme


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("HotelBilling")
    app.setOrganizationName("HotelBilling")
    apply_app_theme(app)

    try:
        db = Database()
        db.perform_daily_backup(keep_last=10)
    except Exception as exc:
        QtWidgets.QMessageBox.critical(
            None,
            "Database Initialization Error",
            f"Could not initialize the hotel billing database:\n{exc}",
        )
        return 1

    window = MainWindow(db)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
