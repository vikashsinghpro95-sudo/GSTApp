"""Cross-platform path utilities for HotelBilling."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "HotelBilling"


def get_app_data_dir() -> Path:
    """Return the hidden OS-specific app data directory and ensure it exists."""
    override = os.environ.get("HOTEL_BILLING_DATA_DIR", "").strip()
    if override:
        data_dir = Path(override).expanduser()
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        data_dir = base / APP_DIR_NAME
    elif sys.platform == "darwin":
        data_dir = Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
        data_dir = base / APP_DIR_NAME

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_db_path() -> Path:
    """Return the SQLite database file path."""
    return get_app_data_dir() / "data.db"


def get_backups_dir() -> Path:
    """Return the backups subfolder and ensure it exists."""
    backups_dir = get_app_data_dir() / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    return backups_dir


def get_logs_dir() -> Path:
    """Return the logs subfolder and ensure it exists."""
    logs_dir = get_app_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def get_resource_path(relative_path: str) -> Path:
    """Resolve resource paths in both dev mode and PyInstaller frozen bundles."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(getattr(sys, "_MEIPASS"))
    else:
        base = Path(__file__).resolve().parent.parent
    return base / relative_path
