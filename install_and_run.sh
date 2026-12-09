#!/usr/bin/env bash
set -euo pipefail

# Setup & launch script for HotelBilling on macOS / Linux.
# Usage:
#   ./install_and_run.sh                # Create .venv, install runtime deps if needed, verify, and launch app
#   ./install_and_run.sh --install-only # Install & verify libraries without launching GUI
#   ./install_and_run.sh --dev          # Also install dev tools (pytest, pyinstaller, ruff) and launch
#   ./install_and_run.sh --test         # Install dev tools and run the automated test suite
#   ./install_and_run.sh --update       # Force re-checking/upgrading packages from PyPI
#   ./install_and_run.sh --recreate     # Recreate .venv cleanly before installing

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="$SCRIPT_DIR/.venv"
RUNTIME_MARKER="$VENV_DIR/.installed_runtime"
DEV_MARKER="$VENV_DIR/.installed_dev"
INSTALL_ONLY=0
INSTALL_DEV=0
RUN_TESTS=0
FORCE_INSTALL=0
RECREATE_VENV=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --install-only)
            INSTALL_ONLY=1
            shift
            ;;
        --dev)
            INSTALL_DEV=1
            shift
            ;;
        --test)
            INSTALL_DEV=1
            RUN_TESTS=1
            INSTALL_ONLY=1
            shift
            ;;
        --update)
            FORCE_INSTALL=1
            shift
            ;;
        --recreate)
            RECREATE_VENV=1
            FORCE_INSTALL=1
            shift
            ;;
        -h|--help)
            sed -n '3,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            echo "Run ./install_and_run.sh --help for usage." >&2
            exit 2
            ;;
    esac
done

find_python() {
    local candidates=("python3.11" "python3.12" "python3.13" "python3" "python")
    for cmd in "${candidates[@]}"; do
        if command -v "$cmd" >/dev/null 2>&1; then
            if "$cmd" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >/dev/null 2>&1; then
                command -v "$cmd"
                return 0
            fi
        fi
    done
    return 1
}

file_sha256() {
    "$PYTHON_BIN" -c '
import hashlib, pathlib, sys
h = hashlib.sha256()
for p in sys.argv[1:]:
    h.update(pathlib.Path(p).read_bytes())
print(h.hexdigest())
' "$@"
}

if ! PYTHON_BIN="$(find_python)"; then
    echo "ERROR: Python 3.11 or newer was not found in PATH." >&2
    echo "Install Python 3.11+ (e.g. 'brew install python@3.11' or from https://www.python.org/downloads/) and re-run." >&2
    exit 1
fi

echo "==> Using Python interpreter: $PYTHON_BIN ($("$PYTHON_BIN" --version))"

if [[ "$RECREATE_VENV" -eq 1 && -d "$VENV_DIR" ]]; then
    echo "==> Removing existing virtual environment at $VENV_DIR"
    rm -rf "$VENV_DIR"
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "==> Creating virtual environment at $VENV_DIR"
    "$PYTHON_BIN" -m venv "$VENV_DIR"
    FORCE_INSTALL=1
fi

VENV_PY="$VENV_DIR/bin/python"
RUNTIME_STAMP="$(file_sha256 "$SCRIPT_DIR/requirements.txt")"
DEV_STAMP="$(file_sha256 "$SCRIPT_DIR/requirements.txt" "$SCRIPT_DIR/requirements-dev.txt")"

NEED_RUNTIME=0
if [[ "$FORCE_INSTALL" -eq 1 || ! -f "$RUNTIME_MARKER" || "$(cat "$RUNTIME_MARKER" || true)" != "$RUNTIME_STAMP" ]]; then
    NEED_RUNTIME=1
fi

NEED_DEV=0
if [[ "$INSTALL_DEV" -eq 1 ]]; then
    if [[ "$FORCE_INSTALL" -eq 1 || ! -f "$DEV_MARKER" || "$(cat "$DEV_MARKER" || true)" != "$DEV_STAMP" ]]; then
        NEED_DEV=1
    fi
fi

if [[ "$NEED_RUNTIME" -eq 1 || "$NEED_DEV" -eq 1 ]]; then
    echo "==> Upgrading pip / wheel / setuptools"
    "$VENV_PY" -m pip install --upgrade pip setuptools wheel

    if [[ "$NEED_DEV" -eq 1 ]]; then
        echo "==> Installing runtime + development dependencies from requirements-dev.txt"
        "$VENV_PY" -m pip install -r "$SCRIPT_DIR/requirements-dev.txt"
        printf '%s\n' "$RUNTIME_STAMP" > "$RUNTIME_MARKER"
        printf '%s\n' "$DEV_STAMP" > "$DEV_MARKER"
    else
        echo "==> Installing runtime dependencies from requirements.txt"
        "$VENV_PY" -m pip install -r "$SCRIPT_DIR/requirements.txt"
        printf '%s\n' "$RUNTIME_STAMP" > "$RUNTIME_MARKER"
    fi
else
    echo "==> Libraries already installed and up to date (pass --update to force refresh)"
fi

echo "==> Verifying installed libraries and HotelBilling modules"
"$VENV_PY" - <<'PY'
import sys
import PIL
import openpyxl
import qrcode
import reportlab
from PySide6 import QtCore, QtGui, QtPdf, QtPrintSupport, QtWidgets
import app.db
import app.pdf_generator
import app.ui.main_window

print(
    f"Verified Python {sys.version.split()[0]} | "
    f"PySide6 {QtCore.__version__} | "
    f"ReportLab {reportlab.__version__} | "
    f"openpyxl {openpyxl.__version__} | "
    f"Pillow {PIL.__version__}"
)
PY

if [[ "$RUN_TESTS" -eq 1 ]]; then
    echo "==> Running full test suite (QT_QPA_PLATFORM=offscreen)"
    QT_QPA_PLATFORM=offscreen "$VENV_PY" -m pytest -v
    exit 0
fi

if [[ "$INSTALL_ONLY" -eq 1 ]]; then
    echo "==> Setup complete. Launch the app anytime with:"
    echo "    \"$VENV_PY\" \"$SCRIPT_DIR/main.py\""
    exit 0
fi

echo "==> Launching HotelBilling..."
exec "$VENV_PY" "$SCRIPT_DIR/main.py"
