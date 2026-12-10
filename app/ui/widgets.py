"""Reusable PySide6 UI widgets and customer autocomplete helpers."""

from __future__ import annotations

from typing import Any, Callable

from PySide6 import QtCore, QtGui, QtWidgets


class StatCard(QtWidgets.QFrame):
    """KPI card used on the Dashboard."""

    def __init__(self, title: str, accent_color: str = "#1D4ED8", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.setMinimumHeight(104)

        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(0, 0, 14, 0)
        root.setSpacing(12)

        strip = QtWidgets.QFrame(self)
        strip.setFixedWidth(5)
        strip.setStyleSheet(
            f"background-color: {accent_color}; border-top-left-radius: 10px; border-bottom-left-radius: 10px;"
        )
        root.addWidget(strip)

        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(2, 12, 0, 12)
        body.setSpacing(4)

        self.title_label = QtWidgets.QLabel(title, self)
        self.title_label.setStyleSheet("color: #64748B; font-size: 12px; font-weight: 600;")

        self.value_label = QtWidgets.QLabel("0", self)
        self.value_label.setStyleSheet("color: #0F172A; font-size: 22px; font-weight: 700;")

        self.subtitle_label = QtWidgets.QLabel("", self)
        self.subtitle_label.setStyleSheet("color: #64748B; font-size: 11px;")

        body.addWidget(self.title_label)
        body.addWidget(self.value_label)
        body.addWidget(self.subtitle_label)
        root.addLayout(body, 1)

    def set_data(self, value: str, subtitle: str = "") -> None:
        self.value_label.setText(value)
        self.subtitle_label.setText(subtitle)


class SectionCard(QtWidgets.QFrame):
    """Clean white card with a bold section title and inner layout."""

    def __init__(self, title: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.main_layout = QtWidgets.QVBoxLayout(self)
        self.main_layout.setContentsMargins(16, 14, 16, 14)
        self.main_layout.setSpacing(10)

        if title:
            self.header_layout = QtWidgets.QHBoxLayout()
            self.title_label = QtWidgets.QLabel(title, self)
            self.title_label.setProperty("sectionTitle", True)
            self.header_layout.addWidget(self.title_label)
            self.header_layout.addStretch(1)
            self.main_layout.addLayout(self.header_layout)
        else:
            self.header_layout = None
            self.title_label = None


class NoWheelComboBox(QtWidgets.QComboBox):
    """QComboBox that ignores accidental mouse-wheel scrolling inside forms/tables."""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class NoWheelSpinBox(QtWidgets.QSpinBox):
    """QSpinBox that ignores accidental mouse-wheel scrolling inside tables."""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class NoWheelDoubleSpinBox(QtWidgets.QDoubleSpinBox):
    """QDoubleSpinBox that ignores accidental mouse-wheel scrolling inside tables."""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class NoWheelDateTimeEdit(QtWidgets.QDateTimeEdit):
    """QDateTimeEdit that ignores accidental mouse-wheel scrolling inside tables."""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class NoWheelDateEdit(QtWidgets.QDateEdit):
    """QDateEdit that ignores accidental mouse-wheel scrolling inside tables."""

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        event.ignore()


class CustomerAutofillController(QtCore.QObject):
    """Live customer suggestion completers attached to Name, Contact, and Company fields."""

    customer_selected = QtCore.Signal(dict)

    def __init__(
        self,
        search_fn: Callable[[str], list[dict[str, Any]]],
        fields: list[tuple[QtWidgets.QLineEdit, str]],
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._search_fn = search_fn
        self._fields = fields
        self._completers: list[tuple[QtWidgets.QLineEdit, str, QtWidgets.QCompleter, QtGui.QStandardItemModel]] = []

        for line_edit, field_key in fields:
            model = QtGui.QStandardItemModel(self)
            completer = QtWidgets.QCompleter(model, line_edit)
            completer.setCompletionMode(QtWidgets.QCompleter.CompletionMode.UnfilteredPopupCompletion)
            completer.setCaseSensitivity(QtCore.Qt.CaseSensitivity.CaseInsensitive)
            completer.setCompletionRole(QtCore.Qt.ItemDataRole.EditRole)

            popup = completer.popup()
            popup.setStyleSheet(
                "QListView { background: #FFFFFF; color: #0F172A; border: 1px solid #94A3B8; "
                "padding: 2px; font-size: 12px; } "
                "QListView::item { padding: 5px 8px; } "
                "QListView::item:selected { background: #DBEAFE; color: #0F172A; }"
            )

            line_edit.setCompleter(completer)
            line_edit.textEdited.connect(
                lambda text, le=line_edit, fk=field_key, comp=completer, mdl=model: self._on_text_edited(
                    text, le, fk, comp, mdl
                )
            )
            completer.activated[QtCore.QModelIndex].connect(self._on_activated)
            self._completers.append((line_edit, field_key, completer, model))

    def _on_text_edited(
        self,
        text: str,
        line_edit: QtWidgets.QLineEdit,
        field_key: str,
        completer: QtWidgets.QCompleter,
        model: QtGui.QStandardItemModel,
    ) -> None:
        query = text.strip()
        model.clear()
        if not query:
            completer.popup().hide()
            return

        matches = self._search_fn(query)
        if not matches:
            completer.popup().hide()
            return

        for cust in matches:
            parts = [cust.get("name", "")]
            if cust.get("contact"):
                parts.append(cust["contact"])
            if cust.get("company"):
                parts.append(cust["company"])
            display_label = "  |  ".join(p for p in parts if p)

            item = QtGui.QStandardItem()
            item.setData(display_label, QtCore.Qt.ItemDataRole.DisplayRole)
            item.setData(cust.get(field_key, "") or cust.get("name", ""), QtCore.Qt.ItemDataRole.EditRole)
            item.setData(cust, QtCore.Qt.ItemDataRole.UserRole)
            model.appendRow(item)

        if line_edit.hasFocus():
            completer.complete()

    def _on_activated(self, index: QtCore.QModelIndex) -> None:
        cust = index.data(QtCore.Qt.ItemDataRole.UserRole)
        if isinstance(cust, dict):
            QtCore.QTimer.singleShot(0, lambda c=dict(cust): self.customer_selected.emit(c))


def confirm_action(parent: QtWidgets.QWidget, title: str, message: str) -> bool:
    reply = QtWidgets.QMessageBox.question(
        parent,
        title,
        message,
        QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
        QtWidgets.QMessageBox.StandardButton.No,
    )
    return reply == QtWidgets.QMessageBox.StandardButton.Yes


def show_error(parent: QtWidgets.QWidget, title: str, message: str) -> None:
    QtWidgets.QMessageBox.critical(parent, title, message)


def show_info(parent: QtWidgets.QWidget, title: str, message: str) -> None:
    QtWidgets.QMessageBox.information(parent, title, message)


class RevenueBarChartWidget(QtWidgets.QWidget):
    """Lightweight QPainter vertical bar chart for daily/monthly revenue series."""

    def __init__(self, bar_color: str = "#2563EB", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._bars: list[tuple[str, float]] = []
        self._bar_color = QtGui.QColor(bar_color)
        self._prefix = "₹ "
        self.setMinimumHeight(180)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )

    def set_data(self, bars: list[tuple[str, float]], value_prefix: str = "₹ ") -> None:
        self._bars = [(str(lbl), max(0.0, float(val))) for lbl, val in bars]
        self._prefix = value_prefix
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        painter.fillRect(rect, QtGui.QColor("#FFFFFF"))

        if not self._bars:
            painter.setPen(QtGui.QColor("#64748B"))
            painter.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, "No revenue data in selected period.")
            return

        left_pad = 16
        right_pad = 16
        top_pad = 24
        bottom_pad = 34
        plot_w = max(40, rect.width() - left_pad - right_pad)
        plot_h = max(40, rect.height() - top_pad - bottom_pad)
        baseline_y = top_pad + plot_h

        max_val = max((v for _l, v in self._bars), default=0.0)
        if max_val <= 0.0:
            max_val = 1.0

        # Subtle horizontal guide lines
        grid_pen = QtGui.QPen(QtGui.QColor("#E2E8F0"), 1)
        painter.setPen(grid_pen)
        for frac in (0.0, 0.5, 1.0):
            y = int(top_pad + plot_h * (1.0 - frac))
            painter.drawLine(left_pad, y, left_pad + plot_w, y)

        count = len(self._bars)
        slot_w = plot_w / max(1, count)
        bar_w = max(10.0, min(46.0, slot_w * 0.56))

        label_font = QtGui.QFont(self.font())
        label_font.setPointSize(9)
        val_font = QtGui.QFont(self.font())
        val_font.setPointSize(8)
        val_font.setBold(True)

        for idx, (label, val) in enumerate(self._bars):
            cx = left_pad + slot_w * (idx + 0.5)
            bx = cx - bar_w / 2.0
            bh = (val / max_val) * plot_h if val > 0 else 2.0
            by = baseline_y - bh

            bar_rect = QtCore.QRectF(bx, by, bar_w, bh)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            color = self._bar_color if val > 0 else QtGui.QColor("#CBD5E1")
            painter.setBrush(color)
            painter.drawRoundedRect(bar_rect, 4.0, 4.0)

            # Value label above bar
            if val > 0:
                painter.setFont(val_font)
                painter.setPen(QtGui.QColor("#1E293B"))
                val_txt = f"{int(round(val)):,}" if val >= 100 else f"{val:.0f}"
                val_rect = QtCore.QRectF(cx - slot_w * 0.5, max(2.0, by - 18.0), slot_w, 16.0)
                painter.drawText(val_rect, QtCore.Qt.AlignmentFlag.AlignCenter, val_txt)

            # X-axis label
            painter.setFont(label_font)
            painter.setPen(QtGui.QColor("#475569"))
            lbl_rect = QtCore.QRectF(cx - slot_w * 0.5, baseline_y + 6.0, slot_w, 22.0)
            elided = painter.fontMetrics().elidedText(
                label, QtCore.Qt.TextElideMode.ElideRight, int(max(24.0, slot_w - 4.0))
            )
            painter.drawText(lbl_rect, QtCore.Qt.AlignmentFlag.AlignCenter, elided)


class PinLoginDialog(QtWidgets.QDialog):
    """Modal dialog verifying Owner or Staff PIN before opening or switching roles."""

    def __init__(self, db: Any, title: str = "Unlock HotelBilling", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.authenticated_role: str | None = None
        self.setWindowTitle(title)
        self.setMinimumWidth(360)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        heading = QtWidgets.QLabel("Enter Application PIN", self)
        heading.setStyleSheet("font-size: 16px; font-weight: 700; color: #0F172A;")
        hint = QtWidgets.QLabel(
            "Enter Owner PIN (full access) or Staff PIN (billing access only).",
            self,
        )
        hint.setProperty("mutedLabel", True)
        hint.setWordWrap(True)

        self.pin_edit = QtWidgets.QLineEdit(self)
        self.pin_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.pin_edit.setPlaceholderText("Enter PIN...")
        self.pin_edit.returnPressed.connect(self._on_submit)

        self.err_lbl = QtWidgets.QLabel("", self)
        self.err_lbl.setStyleSheet("color: #B91C1C; font-weight: 600;")
        self.err_lbl.setVisible(False)
        self.pin_edit.textChanged.connect(lambda: self.err_lbl.setVisible(False))

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel", self)
        cancel_btn.clicked.connect(self.reject)
        unlock_btn = QtWidgets.QPushButton("Unlock", self)
        unlock_btn.setProperty("variant", "primary")
        unlock_btn.clicked.connect(self._on_submit)
        btns.addWidget(cancel_btn)
        btns.addWidget(unlock_btn)

        layout.addWidget(heading)
        layout.addWidget(hint)
        layout.addWidget(self.pin_edit)
        layout.addWidget(self.err_lbl)
        layout.addLayout(btns)

    def _on_submit(self) -> None:
        pin = self.pin_edit.text().strip()
        role = self.db.authenticate_pin(pin)
        if not role:
            self.err_lbl.setText("Incorrect PIN. Please try again.")
            self.err_lbl.setVisible(True)
            self.pin_edit.selectAll()
            self.pin_edit.setFocus()
            return
        self.authenticated_role = role
        self.accept()


class AboutDialog(QtWidgets.QDialog):
    """About HotelBilling dialog showing app version, system paths, license notice, and diagnostics export."""

    def __init__(self, db: Any, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("About HotelBilling")
        self.setMinimumWidth(480)

        import platform
        import reportlab
        from app import __version__
        from app.paths import get_logs_dir

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        title = QtWidgets.QLabel(f"HotelBilling v{__version__}", self)
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #0F172A;")
        sub = QtWidgets.QLabel(
            "Hotel & Camp GST Booking Voucher Desktop Software",
            self,
        )
        sub.setProperty("mutedLabel", True)
        lay.addWidget(title)
        lay.addWidget(sub)

        info_lbl = QtWidgets.QLabel(
            f"Python: {platform.python_version()}  |  PySide6: {QtCore.__version__}  |  ReportLab: {reportlab.__version__}\n"
            f"Database: {db.db_path}\n"
            f"Backups: {db.backups_dir}\n"
            f"Logs: {get_logs_dir()}\n\n"
            "Bundled Unicode Fonts: Noto Sans, Noto Sans Devanagari & Noto Sans Gujarati (SIL OFL 1.1).",
            self,
        )
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet(
            "background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 10px; color: #334155;"
        )
        lay.addWidget(info_lbl)

        btns = QtWidgets.QHBoxLayout()
        diag_btn = QtWidgets.QPushButton("Export Diagnostics (.zip)...", self)
        diag_btn.clicked.connect(self._on_export_diagnostics)
        close_btn = QtWidgets.QPushButton("Close", self)
        close_btn.setProperty("variant", "primary")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(diag_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    def _on_export_diagnostics(self) -> None:
        from datetime import datetime
        from pathlib import Path

        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Support Diagnostics",
            f"hotelbilling_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip",
            "ZIP Archive (*.zip)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".zip"):
            dest += ".zip"
        self.db.export_diagnostics_zip(Path(dest))
        show_info(
            self,
            "Diagnostics Exported",
            f"Support diagnostics ZIP (logs + sanitized settings, no guest bills) saved to:\n{dest}",
        )
