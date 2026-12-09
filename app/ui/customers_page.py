"""Customers management screen (search, add, edit, delete)."""

from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.ui.widgets import SectionCard, confirm_action, show_error
from app.utils import format_inr


class CustomerDialog(QtWidgets.QDialog):
    """Modal dialog for adding or editing a customer."""

    def __init__(
        self,
        customer: dict[str, Any] | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Customer" if customer else "Add Customer")
        self.setMinimumWidth(420)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        form = QtWidgets.QFormLayout()
        form.setSpacing(10)

        self.name_edit = QtWidgets.QLineEdit(self)
        self.name_edit.setPlaceholderText("Full guest name *")
        self.company_edit = QtWidgets.QLineEdit(self)
        self.company_edit.setPlaceholderText("Company / Organization")
        self.gstin_edit = QtWidgets.QLineEdit(self)
        self.gstin_edit.setPlaceholderText("e.g. 27ABCDE1234F1Z5")
        self.contact_edit = QtWidgets.QLineEdit(self)
        self.contact_edit.setPlaceholderText("Phone / Mobile number")
        self.email_edit = QtWidgets.QLineEdit(self)
        self.email_edit.setPlaceholderText("guest@example.com")

        if customer:
            self.name_edit.setText(customer.get("name", ""))
            self.company_edit.setText(customer.get("company", ""))
            self.gstin_edit.setText(customer.get("gstin", ""))
            self.contact_edit.setText(customer.get("contact", ""))
            self.email_edit.setText(customer.get("email", ""))

        form.addRow("Guest Name *", self.name_edit)
        form.addRow("Company", self.company_edit)
        form.addRow("Guest GSTIN", self.gstin_edit)
        form.addRow("Contact", self.contact_edit)
        form.addRow("Email", self.email_edit)
        layout.addLayout(form)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel", self)
        cancel_btn.clicked.connect(self.reject)
        save_btn = QtWidgets.QPushButton("Save Customer", self)
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(self._on_accept)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

    def _on_accept(self) -> None:
        if not self.name_edit.text().strip():
            show_error(self, "Validation Error", "Guest Name is required.")
            self.name_edit.setFocus()
            return
        self.accept()

    def get_data(self) -> dict[str, Any]:
        return {
            "name": self.name_edit.text().strip(),
            "company": self.company_edit.text().strip(),
            "gstin": self.gstin_edit.text().strip().upper(),
            "contact": self.contact_edit.text().strip(),
            "email": self.email_edit.text().strip(),
        }


class CustomersPage(QtWidgets.QWidget):
    """Saved customers directory with search, add, edit, and delete."""

    data_changed = QtCore.Signal()

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QtWidgets.QHBoxLayout()
        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Customers", self)
        title.setProperty("pageTitle", True)
        subtitle = QtWidgets.QLabel(
            "Saved guests used for instant autocomplete in billing. New guests are added automatically.",
            self,
        )
        subtitle.setProperty("pageSubtitle", True)
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)
        header.addStretch(1)

        add_btn = QtWidgets.QPushButton("+ Add Customer", self)
        add_btn.setProperty("variant", "primary")
        add_btn.clicked.connect(self._on_add)
        header.addWidget(add_btn)
        root.addLayout(header)

        card = SectionCard("", self)

        # Toolbar
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_edit = QtWidgets.QLineEdit(self)
        self.search_edit.setPlaceholderText("Search by name, phone, company, GSTIN, or email...")
        self.search_edit.textChanged.connect(self.refresh)

        self.edit_btn = QtWidgets.QPushButton("Edit Selected", self)
        self.edit_btn.clicked.connect(self._on_edit)
        self.delete_btn = QtWidgets.QPushButton("Delete Selected", self)
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._on_delete)

        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.edit_btn)
        toolbar.addWidget(self.delete_btn)
        card.main_layout.addLayout(toolbar)

        # Table
        self.table = QtWidgets.QTableWidget(0, 7, self)
        self.table.setHorizontalHeaderLabels(
            ["Guest Name", "Company", "Contact", "Email", "GSTIN", "Bills", "Total Billed"]
        )
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._on_edit())

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        card.main_layout.addWidget(self.table, 1)

        self.count_lbl = QtWidgets.QLabel("0 customer(s)", self)
        self.count_lbl.setProperty("mutedLabel", True)
        card.main_layout.addWidget(self.count_lbl)

        root.addWidget(card, 1)
        self._update_buttons()

    def _selected_customer_id(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        if not item:
            return None
        cid = item.data(QtCore.Qt.ItemDataRole.UserRole)
        return int(cid) if isinstance(cid, int) else None

    def _update_buttons(self) -> None:
        has_sel = self._selected_customer_id() is not None
        self.edit_btn.setEnabled(has_sel)
        self.delete_btn.setEnabled(has_sel)

    def refresh(self) -> None:
        customers = self.db.list_customers(self.search_edit.text())
        self.table.setRowCount(0)
        for idx, c in enumerate(customers):
            self.table.insertRow(idx)
            name_item = QtWidgets.QTableWidgetItem(c["name"])
            name_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(c["id"]))
            name_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            bills_item = QtWidgets.QTableWidgetItem(str(c.get("bill_count", 0)))
            bills_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            total_item = QtWidgets.QTableWidgetItem(f"Rs. {format_inr(float(c.get('total_billed', 0.0)))}")
            total_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(idx, 0, name_item)
            self.table.setItem(idx, 1, QtWidgets.QTableWidgetItem(c.get("company", "")))
            self.table.setItem(idx, 2, QtWidgets.QTableWidgetItem(c.get("contact", "")))
            self.table.setItem(idx, 3, QtWidgets.QTableWidgetItem(c.get("email", "")))
            self.table.setItem(idx, 4, QtWidgets.QTableWidgetItem(c.get("gstin", "")))
            self.table.setItem(idx, 5, bills_item)
            self.table.setItem(idx, 6, total_item)

        self.count_lbl.setText(f"{len(customers)} customer(s)")
        self._update_buttons()

    def _on_add(self) -> None:
        dlg = CustomerDialog(parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.db.save_customer(dlg.get_data())
            self.refresh()
            self.data_changed.emit()

    def _on_edit(self) -> None:
        cid = self._selected_customer_id()
        if cid is None:
            return
        customer = self.db.get_customer(cid)
        if not customer:
            return
        dlg = CustomerDialog(customer=customer, parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.db.save_customer(dlg.get_data(), customer_id=cid)
            self.refresh()
            self.data_changed.emit()

    def _on_delete(self) -> None:
        cid = self._selected_customer_id()
        if cid is None:
            return
        customer = self.db.get_customer(cid)
        if not customer:
            return
        ok = confirm_action(
            self,
            "Delete Customer",
            f"Delete customer '{customer['name']}'?\n\nExisting bills will keep their guest details.",
        )
        if ok:
            self.db.delete_customer(cid)
            self.refresh()
            self.data_changed.emit()
