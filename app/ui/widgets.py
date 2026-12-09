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
