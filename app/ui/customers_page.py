"""Customers management screen (search, add, edit, delete, merge duplicates, CSV/Excel import/export)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.exporter import (
    export_customers_to_csv,
    export_customers_to_excel,
    parse_customers_import_file,
)
from app.ui.setup_wizard import MergeCustomersDialog
from app.ui.widgets import SectionCard, confirm_action, show_error, show_info
from app.utils import format_inr, validate_gstin


class CustomerDialog(QtWidgets.QDialog):
    """Modal dialog for adding or editing a customer."""

    def __init__(
        self,
        customer: dict[str, Any] | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Customer" if customer else "Add Customer")
        self.setMinimumWidth(460)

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
        self.gstin_edit.textChanged.connect(self._on_gstin_changed)
        self.contact_edit = QtWidgets.QLineEdit(self)
        self.contact_edit.setPlaceholderText("Guest phone / mobile")
        self.email_edit = QtWidgets.QLineEdit(self)
        self.email_edit.setPlaceholderText("guest@example.com")
        self.booker_contact_edit = QtWidgets.QLineEdit(self)
        self.booker_contact_edit.setPlaceholderText("Booker / Agent phone (if different)")
        self.booker_email_edit = QtWidgets.QLineEdit(self)
        self.booker_email_edit.setPlaceholderText("Booker / Agent email (optional)")
        self.address_edit = QtWidgets.QLineEdit(self)
        self.address_edit.setPlaceholderText("Street / City (optional)")
        self.state_edit = QtWidgets.QLineEdit(self)
        self.state_edit.setPlaceholderText("State (auto-filled from GSTIN)")

        if customer:
            self.name_edit.setText(customer.get("name", ""))
            self.company_edit.setText(customer.get("company", ""))
            self.gstin_edit.setText(customer.get("gstin", ""))
            self.contact_edit.setText(customer.get("contact", ""))
            self.email_edit.setText(customer.get("email", ""))
            self.booker_contact_edit.setText(customer.get("booker_contact", ""))
            self.booker_email_edit.setText(customer.get("booker_email", ""))
            self.address_edit.setText(customer.get("address", ""))
            self.state_edit.setText(customer.get("state", ""))

        form.addRow("Lead Guest Name *", self.name_edit)
        form.addRow("Company / Agent", self.company_edit)
        form.addRow("Company GSTIN", self.gstin_edit)
        form.addRow("Guest Contact", self.contact_edit)
        form.addRow("Guest Email", self.email_edit)
        form.addRow("Booker Contact", self.booker_contact_edit)
        form.addRow("Booker Email", self.booker_email_edit)
        form.addRow("Address", self.address_edit)
        form.addRow("State", self.state_edit)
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

    def _on_gstin_changed(self, text: str) -> None:
        _, state_name, _ = validate_gstin(text)
        if state_name:
            self.state_edit.setText(state_name)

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
            "booker_contact": self.booker_contact_edit.text().strip(),
            "booker_email": self.booker_email_edit.text().strip(),
            "address": self.address_edit.text().strip(),
            "state": self.state_edit.text().strip(),
        }


class CustomersPage(QtWidgets.QWidget):
    """Saved customers directory with search, CRUD, merge duplicates, and CSV/Excel import/export."""

    data_changed = QtCore.Signal()

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._current_customers: list[dict[str, Any]] = []
        self._actor_role = "Owner"
        self._build_ui()

    def set_actor_role(self, role: str) -> None:
        self._actor_role = role or "Owner"
        self._update_buttons()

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

        merge_btn = QtWidgets.QPushButton("Merge Duplicates...", self)
        merge_btn.clicked.connect(self._on_merge_duplicates)
        imp_btn = QtWidgets.QPushButton("Import CSV/Excel...", self)
        imp_btn.clicked.connect(self._on_import)
        exp_csv_btn = QtWidgets.QPushButton("Export CSV", self)
        exp_csv_btn.clicked.connect(self._on_export_csv)
        exp_xlsx_btn = QtWidgets.QPushButton("Export Excel", self)
        exp_xlsx_btn.clicked.connect(self._on_export_excel)

        add_btn = QtWidgets.QPushButton("+ Add Customer", self)
        add_btn.setProperty("variant", "primary")
        add_btn.clicked.connect(self._on_add)

        header.addWidget(merge_btn)
        header.addWidget(imp_btn)
        header.addWidget(exp_csv_btn)
        header.addWidget(exp_xlsx_btn)
        header.addWidget(add_btn)
        root.addLayout(header)

        card = SectionCard("", self)

        # Toolbar
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_edit = QtWidgets.QLineEdit(self)
        self.search_edit.setPlaceholderText("Search by name, phone, company, GSTIN, state, or email...")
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
        self.table = QtWidgets.QTableWidget(0, 8, self)
        self.table.setHorizontalHeaderLabels(
            ["Guest Name", "Company", "Contact", "Email", "GSTIN", "State", "Bills", "Total Billed"]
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
        hdr.setSectionResizeMode(6, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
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
        self.delete_btn.setEnabled(has_sel and self._actor_role == "Owner")

    def refresh(self) -> None:
        customers = self.db.list_customers(self.search_edit.text())
        self._current_customers = customers
        self.table.setRowCount(0)
        for idx, c in enumerate(customers):
            self.table.insertRow(idx)
            name_item = QtWidgets.QTableWidgetItem(c["name"])
            name_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(c["id"]))
            name_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            bills_item = QtWidgets.QTableWidgetItem(str(c.get("bill_count", 0)))
            bills_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            total_item = QtWidgets.QTableWidgetItem(f"₹ {format_inr(float(c.get('total_billed', 0.0)))}")
            total_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(idx, 0, name_item)
            self.table.setItem(idx, 1, QtWidgets.QTableWidgetItem(c.get("company", "")))
            self.table.setItem(idx, 2, QtWidgets.QTableWidgetItem(c.get("contact", "")))
            self.table.setItem(idx, 3, QtWidgets.QTableWidgetItem(c.get("email", "")))
            self.table.setItem(idx, 4, QtWidgets.QTableWidgetItem(c.get("gstin", "")))
            self.table.setItem(idx, 5, QtWidgets.QTableWidgetItem(c.get("state", "")))
            self.table.setItem(idx, 6, bills_item)
            self.table.setItem(idx, 7, total_item)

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
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can delete customers.")
            return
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
            self.db.delete_customer(cid, actor_role=self._actor_role)
            self.refresh()
            self.data_changed.emit()

    def _on_merge_duplicates(self) -> None:
        dlg = MergeCustomersDialog(self.db, parent=self)
        dlg.exec()
        if dlg.merged_any:
            self.refresh()
            self.data_changed.emit()

    def _on_import(self) -> None:
        src, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Import Customers",
            "",
            "CSV or Excel (*.csv *.xlsx)",
        )
        if not src:
            return
        try:
            items = parse_customers_import_file(Path(src))
        except Exception as exc:
            show_error(self, "Import Failed", str(exc))
            return
        count = 0
        for cust in items:
            self.db.save_customer(cust)
            count += 1
        self.refresh()
        self.data_changed.emit()
        show_info(self, "Import Complete", f"Imported {count} customer(s).")

    def _on_export_csv(self) -> None:
        if not self._current_customers:
            show_error(self, "Nothing to Export", "No customers available to export.")
            return
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Customers to CSV",
            f"customers_{datetime.now().strftime('%Y%m%d')}.csv",
            "CSV File (*.csv)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".csv"):
            dest += ".csv"
        export_customers_to_csv(self._current_customers, Path(dest))
        show_info(self, "Export Complete", f"Exported {len(self._current_customers)} customer(s).")

    def _on_export_excel(self) -> None:
        if not self._current_customers:
            show_error(self, "Nothing to Export", "No customers available to export.")
            return
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Customers to Excel",
            f"customers_{datetime.now().strftime('%Y%m%d')}.xlsx",
            "Excel Workbook (*.xlsx)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".xlsx"):
            dest += ".xlsx"
        export_customers_to_excel(self._current_customers, Path(dest))
        show_info(self, "Export Complete", f"Exported {len(self._current_customers)} customer(s).")
