"""Consistent light-mode Fusion theme, palette, and QSS design system."""

from __future__ import annotations

import sys
from PySide6 import QtGui, QtWidgets


def get_ui_font_family() -> str:
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "Helvetica Neue"
    return "Sans Serif"


APP_QSS = """
QMainWindow, QWidget#MainContent {
    background-color: #F4F6F9;
    color: #0F172A;
}

/* Sidebar */
QWidget#Sidebar {
    background-color: #0F172A;
    border-right: 1px solid #1E293B;
}
QLabel#BrandTitle {
    color: #FFFFFF;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.2px;
}
QLabel#BrandSubtitle {
    color: #94A3B8;
    font-size: 11px;
}
QPushButton[navButton="true"] {
    background-color: transparent;
    color: #CBD5E1;
    border: none;
    border-radius: 8px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}
QPushButton[navButton="true"]:hover {
    background-color: #1E293B;
    color: #FFFFFF;
}
QPushButton[navButton="true"][active="true"] {
    background-color: #1D4ED8;
    color: #FFFFFF;
    font-weight: 600;
}

/* Page headers */
QLabel[pageTitle="true"] {
    color: #0F172A;
    font-size: 20px;
    font-weight: 700;
}
QLabel[pageSubtitle="true"] {
    color: #475569;
    font-size: 12px;
}

QFrame#TopBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #E2E8F0;
}

/* Cards */
QFrame[card="true"] {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
}
QLabel[sectionTitle="true"] {
    color: #1E3A5F;
    font-size: 13px;
    font-weight: 700;
    padding-bottom: 2px;
}
QLabel[fieldLabel="true"] {
    color: #334155;
    font-size: 12px;
    font-weight: 600;
}
QLabel[mutedLabel="true"] {
    color: #64748B;
    font-size: 11px;
}

/* Badges */
QLabel[badge="info"] {
    background-color: #DBEAFE;
    color: #1E40AF;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[badge="warning"] {
    background-color: #FEF3C7;
    color: #92400E;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[badge="success"] {
    background-color: #D1FAE5;
    color: #065F46;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[badge="danger"] {
    background-color: #FEE2E2;
    color: #991B1B;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit, QPlainTextEdit, QTextEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 12px;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QDateEdit:focus, QTimeEdit:focus, QDateTimeEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1.5px solid #2563EB;
}
QLineEdit:read-only, QPlainTextEdit:read-only {
    background-color: #F8FAFC;
    color: #475569;
}
QComboBox::drop-down, QDateEdit::drop-down, QDateTimeEdit::drop-down, QTimeEdit::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
    border: 1px solid #CBD5E1;
}

/* Buttons */
QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
    min-height: 18px;
}
QPushButton:hover {
    background-color: #F8FAFC;
    border-color: #94A3B8;
}
QPushButton:pressed {
    background-color: #E2E8F0;
}
QPushButton:disabled {
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}

QPushButton[variant="primary"] {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border: 1px solid #1E40AF;
}
QPushButton[variant="primary"]:hover {
    background-color: #1E40AF;
}
QPushButton[variant="primary"]:pressed {
    background-color: #1E3A8A;
}
QPushButton[variant="primary"]:disabled {
    background-color: #93C5FD;
    color: #EFF6FF;
    border: 1px solid #93C5FD;
}

QPushButton[variant="success"] {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #047857;
}
QPushButton[variant="success"]:hover {
    background-color: #047857;
}
QPushButton[variant="success"]:disabled {
    background-color: #6EE7B7;
    color: #ECFDF5;
    border: 1px solid #6EE7B7;
}

QPushButton[variant="danger"] {
    background-color: #FFFFFF;
    color: #DC2626;
    border: 1px solid #FCA5A5;
}
QPushButton[variant="danger"]:hover {
    background-color: #FEF2F2;
    border-color: #EF4444;
}
QPushButton[variant="danger"]:disabled {
    background-color: #F8FAFC;
    color: #CBD5E1;
    border-color: #E2E8F0;
}

/* Tables */
QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    color: #0F172A;
    gridline-color: #E2E8F0;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
    font-size: 12px;
}
QHeaderView::section {
    background-color: #F1F5F9;
    color: #334155;
    font-weight: 700;
    font-size: 11px;
    padding: 6px 6px;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
}
QTableWidget::item {
    padding: 4px 6px;
}

/* ScrollArea */
QScrollArea {
    border: none;
    background-color: transparent;
}
QStatusBar {
    background-color: #FFFFFF;
    color: #475569;
    border-top: 1px solid #E2E8F0;
    font-size: 12px;
}
"""


def apply_app_theme(app: QtWidgets.QApplication) -> None:
    """Apply consistent Fusion light palette and custom QSS across macOS and Windows."""
    app.setStyle("Fusion")

    palette = QtGui.QPalette()
    palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#F4F6F9"))
    palette.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#0F172A"))
    palette.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#FFFFFF"))
    palette.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor("#F8FAFC"))
    palette.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor("#1E293B"))
    palette.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor("#FFFFFF"))
    palette.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#0F172A"))
    palette.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor("#FFFFFF"))
    palette.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor("#0F172A"))
    palette.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor("#DBEAFE"))
    palette.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor("#0F172A"))
    app.setPalette(palette)

    font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.GeneralFont)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(APP_QSS)
