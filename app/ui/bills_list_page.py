"""Bills list screen with sortable columns, debounced search, quick filters, Quick Payment, Recycle Bin, and export."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import tempfile
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.exporter import export_bills_to_csv, export_bills_to_excel
from app.pdf_generator import generate_booking_voucher_pdf
from app.ui.pdf_preview import PdfPreviewDialog
from app.ui.widgets import (
    NoWheelComboBox,
    NoWheelDateEdit,
    NoWheelDoubleSpinBox,
    SectionCard,
    confirm_action,
    show_error,
    show_info,
)
from app.utils import BILL_STATUSES, format_display_date, format_inr, get_financial_year_range

SORT_KEY_ROLE = QtCore.Qt.ItemDataRole.UserRole + 1


class _SortableTableItem(QtWidgets.QTableWidgetItem):
    """QTableWidgetItem supporting numeric and ISO-date sorting via SORT_KEY_ROLE."""

    def __init__(self, text: str, sort_value: Any = None) -> None:
        super().__init__(text)
        self.setData(SORT_KEY_ROLE, text.lower() if sort_value is None else sort_value)

    def __lt__(self, other: QtWidgets.QTableWidgetItem) -> bool:
        a = self.data(SORT_KEY_ROLE)
        b = other.data(SORT_KEY_ROLE)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                return str(a) < str(b)
        return super().__lt__(other)


class QuickPaymentDialog(QtWidgets.QDialog):
    """Quick dialog for adding a payment directly from Bills History."""

    def __init__(self, bill: dict[str, Any], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Add Payment — {bill.get('invoice_no', '')}")
        self.setMinimumWidth(380)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        bal = max(0.0, float(bill.get("balance_due", 0.0)))
        info = QtWidgets.QLabel(
            f"Guest: {bill.get('guest_name', '')}\n"
            f"Grand Total: ₹ {format_inr(float(bill.get('grand_total', 0.0)))}  |  "
            f"Current Balance Due: ₹ {format_inr(bal)}",
            self,
        )
        info.setWordWrap(True)
        info.setProperty("mutedLabel", True)
        lay.addWidget(info)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)

        self.date_edit = NoWheelDateEdit(self)
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd-MM-yyyy")
        self.date_edit.setDate(QtCore.QDate.currentDate())

        self.mode_combo = NoWheelComboBox(self)
        self.mode_combo.addItems(["Cash", "UPI", "Card", "Bank"])

        self.amount_spin = NoWheelDoubleSpinBox(self)
        self.amount_spin.setRange(0.01, 99_999_999.99)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setPrefix("₹ ")
        self.amount_spin.setValue(bal if bal > 0 else 100.0)

        self.ref_edit = QtWidgets.QLineEdit(self)
        self.ref_edit.setPlaceholderText("UTR / Reference (optional)")

        form.addRow("Payment Date", self.date_edit)
        form.addRow("Payment Mode", self.mode_combo)
        form.addRow("Amount", self.amount_spin)
        form.addRow("Reference", self.ref_edit)
        lay.addLayout(form)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Cancel", self)
        cancel_btn.clicked.connect(self.reject)
        save_btn = QtWidgets.QPushButton("Record Payment", self)
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        lay.addLayout(btns)

    def get_payment(self) -> tuple[str, str, float]:
        return (
            self.date_edit.date().toString("yyyy-MM-dd"),
            self.mode_combo.currentText(),
            float(self.amount_spin.value()),
        )

    def get_reference(self) -> str:
        return self.ref_edit.text().strip()


class BillsListPage(QtWidgets.QWidget):
    """Searchable, sortable, and filterable directory of active bills and Recycle Bin."""

    edit_bill_requested = QtCore.Signal(int)
    duplicate_bill_requested = QtCore.Signal(int)
    new_bill_requested = QtCore.Signal()
    bills_changed = QtCore.Signal()

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._current_bills: list[dict] = []
        self._recycle_bin_mode = False
        self._actor_role = "Owner"

        self._search_timer = QtCore.QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self.refresh)

        self._build_ui()

    def set_actor_role(self, role: str) -> None:
        self._actor_role = role or "Owner"
        self._update_buttons()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QtWidgets.QHBoxLayout()
        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        self.page_title_lbl = QtWidgets.QLabel("Bills & Booking Vouchers", self)
        self.page_title_lbl.setProperty("pageTitle", True)
        self.page_sub_lbl = QtWidgets.QLabel(
            "Search, sort, filter, add quick payments, duplicate, print, or export bills.",
            self,
        )
        self.page_sub_lbl.setProperty("pageSubtitle", True)
        title_box.addWidget(self.page_title_lbl)
        title_box.addWidget(self.page_sub_lbl)
        header.addLayout(title_box)
        header.addStretch(1)

        self.recycle_toggle_btn = QtWidgets.QPushButton("Recycle Bin", self)
        self.recycle_toggle_btn.setCheckable(True)
        self.recycle_toggle_btn.toggled.connect(self._on_recycle_toggled)

        export_csv_btn = QtWidgets.QPushButton("Export CSV", self)
        export_csv_btn.clicked.connect(self._on_export_csv)
        export_xlsx_btn = QtWidgets.QPushButton("Export Excel (.xlsx)", self)
        export_xlsx_btn.clicked.connect(self._on_export_excel)
        new_btn = QtWidgets.QPushButton("+ New Bill (Ctrl+N)", self)
        new_btn.setProperty("variant", "primary")
        new_btn.clicked.connect(self.new_bill_requested.emit)

        header.addWidget(self.recycle_toggle_btn)
        header.addWidget(export_csv_btn)
        header.addWidget(export_xlsx_btn)
        header.addWidget(new_btn)
        root.addLayout(header)

        card = SectionCard("", self)

        # Filter Toolbar Row 1
        filters = QtWidgets.QHBoxLayout()
        filters.setSpacing(8)

        self.search_edit = QtWidgets.QLineEdit(self)
        self.search_edit.setPlaceholderText(
            "Search by guest name, invoice no, phone, company, GSTIN, or register no..."
        )
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.returnPressed.connect(self.refresh)

        self.quick_period_combo = NoWheelComboBox(self)
        self.quick_period_combo.addItem("All Dates", "all")
        self.quick_period_combo.addItem("Today", "today")
        self.quick_period_combo.addItem("This Week", "this_week")
        self.quick_period_combo.addItem("This Month", "this_month")
        self.quick_period_combo.addItem("This Financial Year", "this_fy")
        self.quick_period_combo.addItem("Custom Date Range", "custom")
        self.quick_period_combo.currentIndexChanged.connect(self._on_quick_period_changed)

        self.date_field_combo = NoWheelComboBox(self)
        self.date_field_combo.addItem("Arrival Date", "arrival_date")
        self.date_field_combo.addItem("Check-out Date", "departure_date")
        self.date_field_combo.currentIndexChanged.connect(self.refresh)

        self.from_date_edit = NoWheelDateEdit(self)
        self.from_date_edit.setCalendarPopup(True)
        self.from_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.from_date_edit.setDate(QtCore.QDate.currentDate().addMonths(-1))
        self.from_date_edit.setEnabled(False)
        self.from_date_edit.dateChanged.connect(self._on_custom_dates_edited)

        self.to_date_edit = NoWheelDateEdit(self)
        self.to_date_edit.setCalendarPopup(True)
        self.to_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.to_date_edit.setDate(QtCore.QDate.currentDate())
        self.to_date_edit.setEnabled(False)
        self.to_date_edit.dateChanged.connect(self._on_custom_dates_edited)

        self.status_combo = NoWheelComboBox(self)
        self.status_combo.addItem("All Statuses", "all")
        for st in BILL_STATUSES:
            self.status_combo.addItem(st, st)
        self.status_combo.currentIndexChanged.connect(self.refresh)

        self.balance_combo = NoWheelComboBox(self)
        self.balance_combo.addItem("All Balances", "all")
        self.balance_combo.addItem("Balance Due Only", "due")
        self.balance_combo.addItem("Fully Paid Only", "paid")
        self.balance_combo.currentIndexChanged.connect(self.refresh)

        clear_btn = QtWidgets.QPushButton("Reset", self)
        clear_btn.clicked.connect(self._reset_filters)

        filters.addWidget(self.search_edit, 2)
        filters.addWidget(self.quick_period_combo)
        filters.addWidget(self.date_field_combo)
        filters.addWidget(self.from_date_edit)
        filters.addWidget(QtWidgets.QLabel("to", self))
        filters.addWidget(self.to_date_edit)
        filters.addWidget(self.status_combo)
        filters.addWidget(self.balance_combo)
        filters.addWidget(clear_btn)
        card.main_layout.addLayout(filters)

        # Action Bar
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(8)
        self.edit_btn = QtWidgets.QPushButton("Edit", self)
        self.edit_btn.setProperty("variant", "primary")
        self.edit_btn.clicked.connect(self._on_edit)

        self.pay_btn = QtWidgets.QPushButton("+ Quick Payment", self)
        self.pay_btn.setProperty("variant", "success")
        self.pay_btn.clicked.connect(self._on_quick_payment)

        self.dup_btn = QtWidgets.QPushButton("Duplicate", self)
        self.dup_btn.clicked.connect(self._on_duplicate)

        self.preview_btn = QtWidgets.QPushButton("Preview PDF", self)
        self.preview_btn.clicked.connect(self._on_preview_pdf)

        self.save_pdf_btn = QtWidgets.QPushButton("Save PDF...", self)
        self.save_pdf_btn.clicked.connect(self._on_save_pdf)

        self.delete_btn = QtWidgets.QPushButton("Move to Recycle Bin", self)
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._on_delete)

        self.restore_btn = QtWidgets.QPushButton("Restore Bill", self)
        self.restore_btn.setProperty("variant", "success")
        self.restore_btn.clicked.connect(self._on_restore)
        self.restore_btn.setVisible(False)

        self.perm_delete_btn = QtWidgets.QPushButton("Delete Permanently", self)
        self.perm_delete_btn.setProperty("variant", "danger")
        self.perm_delete_btn.clicked.connect(self._on_permanent_delete)
        self.perm_delete_btn.setVisible(False)

        actions.addWidget(self.edit_btn)
        actions.addWidget(self.pay_btn)
        actions.addWidget(self.dup_btn)
        actions.addWidget(self.preview_btn)
        actions.addWidget(self.save_pdf_btn)
        actions.addWidget(self.restore_btn)
        actions.addStretch(1)
        actions.addWidget(self.delete_btn)
        actions.addWidget(self.perm_delete_btn)
        card.main_layout.addLayout(actions)

        # Sortable Table
        self.table = QtWidgets.QTableWidget(0, 11, self)
        self.table.setHorizontalHeaderLabels(
            [
                "Invoice No",
                "Reg. No",
                "Status",
                "Arrival",
                "Departure",
                "Guest Name",
                "Contact",
                "Rooms",
                "Grand Total",
                "Paid",
                "Balance Due",
            ]
        )
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._on_row_double_click())

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(7, QtWidgets.QHeaderView.ResizeMode.Stretch)
        card.main_layout.addWidget(self.table, 1)

        self.summary_lbl = QtWidgets.QLabel("", self)
        self.summary_lbl.setProperty("mutedLabel", True)
        card.main_layout.addWidget(self.summary_lbl)

        root.addWidget(card, 1)
        self._update_buttons()

    def _on_search_changed(self) -> None:
        self._search_timer.start()

    def _on_quick_period_changed(self) -> None:
        preset = self.quick_period_combo.currentData() or "all"
        today = date.today()
        d_from = ""
        d_to = ""
        if preset == "today":
            d_from = d_to = today.isoformat()
        elif preset == "this_week":
            start = today - timedelta(days=today.weekday())
            d_from = start.isoformat()
            d_to = (start + timedelta(days=6)).isoformat()
        elif preset == "this_month":
            d_from = today.replace(day=1).isoformat()
            d_to = today.isoformat()
        elif preset == "this_fy":
            d_from, d_to = get_financial_year_range(today)

        enabled = preset != "all"
        self.from_date_edit.setEnabled(enabled)
        self.to_date_edit.setEnabled(enabled)
        if d_from and d_to:
            self.from_date_edit.blockSignals(True)
            self.to_date_edit.blockSignals(True)
            self.from_date_edit.setDate(QtCore.QDate.fromString(d_from, "yyyy-MM-dd"))
            self.to_date_edit.setDate(QtCore.QDate.fromString(d_to, "yyyy-MM-dd"))
            self.from_date_edit.blockSignals(False)
            self.to_date_edit.blockSignals(False)
        self.refresh()

    def _on_custom_dates_edited(self) -> None:
        if self.quick_period_combo.currentData() != "custom":
            idx = self.quick_period_combo.findData("custom")
            if idx >= 0:
                self.quick_period_combo.blockSignals(True)
                self.quick_period_combo.setCurrentIndex(idx)
                self.quick_period_combo.blockSignals(False)
        self.refresh()

    def _on_recycle_toggled(self, checked: bool) -> None:
        self._recycle_bin_mode = checked
        if checked:
            self.page_title_lbl.setText("Recycle Bin (Deleted Bills)")
            self.page_sub_lbl.setText("Restore deleted bills or permanently delete them.")
            self.recycle_toggle_btn.setText("Back to Active Bills")
        else:
            self.page_title_lbl.setText("Bills & Booking Vouchers")
            self.page_sub_lbl.setText(
                "Search, sort, filter, add quick payments, duplicate, print, or export bills."
            )
            self.recycle_toggle_btn.setText("Recycle Bin")

        for btn in (
            self.edit_btn,
            self.pay_btn,
            self.dup_btn,
            self.preview_btn,
            self.save_pdf_btn,
            self.delete_btn,
        ):
            btn.setVisible(not checked)
        self.restore_btn.setVisible(checked)
        self.perm_delete_btn.setVisible(checked)
        self.refresh()

    def _on_row_double_click(self) -> None:
        if not self._recycle_bin_mode:
            self._on_edit()

    def _reset_filters(self) -> None:
        self.search_edit.clear()
        self.quick_period_combo.setCurrentIndex(0)
        self.date_field_combo.setCurrentIndex(0)
        self.status_combo.setCurrentIndex(0)
        self.balance_combo.setCurrentIndex(0)
        self.refresh()

    def _selected_bill_id(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        if not item:
            return None
        bid = item.data(QtCore.Qt.ItemDataRole.UserRole)
        return int(bid) if isinstance(bid, int) else None

    def _update_buttons(self) -> None:
        has_sel = self._selected_bill_id() is not None
        is_owner = self._actor_role == "Owner"
        for btn in (self.edit_btn, self.pay_btn, self.dup_btn, self.preview_btn, self.save_pdf_btn):
            btn.setEnabled(has_sel)
        self.delete_btn.setEnabled(has_sel and is_owner)
        self.restore_btn.setEnabled(has_sel and is_owner)
        self.perm_delete_btn.setEnabled(has_sel and is_owner)

    def refresh(self) -> None:
        date_from = ""
        date_to = ""
        if (self.quick_period_combo.currentData() or "all") != "all":
            date_from = self.from_date_edit.date().toString("yyyy-MM-dd")
            date_to = self.to_date_edit.date().toString("yyyy-MM-dd")

        bills = self.db.list_bills(
            search=self.search_edit.text(),
            date_from=date_from,
            date_to=date_to,
            balance_filter=self.balance_combo.currentData() or "all",
            status_filter=self.status_combo.currentData() or "all",
            deleted_only=self._recycle_bin_mode,
            date_field=self.date_field_combo.currentData() or "arrival_date",
        )
        self._current_bills = bills
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        sum_total = 0.0
        sum_paid = 0.0
        sum_due = 0.0

        status_palette = {
            "Cancelled": ("#FEE2E2", "#991B1B"),
            "Checked-in": ("#DBEAFE", "#1D4ED8"),
            "Checked-out": ("#DCFCE7", "#166534"),
            "Draft": ("#FEF3C7", "#92400E"),
            "Confirmed": ("#E0F2FE", "#0369A1"),
        }

        for idx, b in enumerate(bills):
            self.table.insertRow(idx)
            inv_item = _SortableTableItem(b["invoice_no"], b["invoice_no"].lower())
            inv_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(b["id"]))
            inv_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            status_txt = str(b.get("status", "Confirmed"))
            status_item = _SortableTableItem(status_txt, status_txt.lower())
            status_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            bg_hex, fg_hex = status_palette.get(status_txt, ("#F1F5F9", "#334155"))
            status_item.setBackground(QtGui.QColor(bg_hex))
            status_item.setForeground(QtGui.QColor(fg_hex))
            status_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            arr_iso = str(b.get("arrival_date", ""))
            dep_iso = str(b.get("departure_date", ""))
            arr_item = _SortableTableItem(format_display_date(arr_iso), arr_iso)
            arr_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            dep_item = _SortableTableItem(format_display_date(dep_iso), dep_iso)
            dep_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            grand = float(b["grand_total"])
            paid = float(b["total_paid"])
            bal = float(b["balance_due"])
            if status_txt != "Cancelled":
                sum_total += grand
                sum_paid += paid
                sum_due += max(0.0, bal)

            grand_item = _SortableTableItem(f"₹ {format_inr(grand)}", grand)
            grand_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            paid_item = _SortableTableItem(f"₹ {format_inr(paid)}", paid)
            paid_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            bal_item = _SortableTableItem(f"₹ {format_inr(bal)}", bal)
            bal_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            bal_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))
            bal_item.setForeground(QtGui.QColor("#B91C1C" if bal > 0.009 else "#047857"))

            self.table.setItem(idx, 0, inv_item)
            self.table.setItem(idx, 1, _SortableTableItem(b.get("register_no", "")))
            self.table.setItem(idx, 2, status_item)
            self.table.setItem(idx, 3, arr_item)
            self.table.setItem(idx, 4, dep_item)
            self.table.setItem(idx, 5, _SortableTableItem(b["guest_name"]))
            self.table.setItem(idx, 6, _SortableTableItem(b.get("guest_contact", "")))
            self.table.setItem(idx, 7, _SortableTableItem(b.get("room_summary") or "-"))
            self.table.setItem(idx, 8, grand_item)
            self.table.setItem(idx, 9, paid_item)
            self.table.setItem(idx, 10, bal_item)

        self.table.setSortingEnabled(True)
        prefix = "Recycle Bin: " if self._recycle_bin_mode else ""
        self.summary_lbl.setText(
            f"{prefix}{len(bills)} bill(s) shown  |  Total Billed: ₹ {format_inr(sum_total)}  |  "
            f"Paid: ₹ {format_inr(sum_paid)}  |  Balance Due: ₹ {format_inr(sum_due)}"
        )
        self._update_buttons()

    def _on_edit(self) -> None:
        bid = self._selected_bill_id()
        if bid is not None:
            self.edit_bill_requested.emit(bid)

    def _on_quick_payment(self) -> None:
        bid = self._selected_bill_id()
        if bid is None:
            return
        bill = self.db.get_bill(bid)
        if not bill:
            return
        dlg = QuickPaymentDialog(bill, parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            p_date, p_mode, p_amt = dlg.get_payment()
            self.db.add_payment_to_bill(
                bid,
                p_date,
                p_mode,
                p_amt,
                actor_role=self._actor_role,
                reference=dlg.get_reference(),
            )
            self.refresh()
            self.bills_changed.emit()
            show_info(self, "Payment Added", f"Recorded ₹ {format_inr(p_amt)} ({p_mode}) against {bill['invoice_no']}.")

    def _on_duplicate(self) -> None:
        bid = self._selected_bill_id()
        if bid is not None:
            self.duplicate_bill_requested.emit(bid)

    def _on_delete(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can delete bills.")
            return
        bid = self._selected_bill_id()
        if bid is None:
            return
        bill = self.db.get_bill(bid)
        if not bill:
            return
        ok = confirm_action(
            self,
            "Move to Recycle Bin",
            f"Move Invoice '{bill['invoice_no']}' for '{bill['guest_name']}' to the Recycle Bin?\n\n"
            "You can restore it later from Recycle Bin.",
        )
        if ok:
            self.db.soft_delete_bill(bid, actor_role=self._actor_role)
            self.refresh()
            self.bills_changed.emit()

    def _on_restore(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can restore deleted bills.")
            return
        bid = self._selected_bill_id()
        if bid is None:
            return
        self.db.restore_bill(bid, actor_role=self._actor_role)
        self.refresh()
        self.bills_changed.emit()

    def _on_permanent_delete(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can permanently delete bills.")
            return
        bid = self._selected_bill_id()
        if bid is None:
            return
        bill = self.db.get_bill(bid)
        if not bill:
            return
        ok = confirm_action(
            self,
            "Permanently Delete Bill",
            f"Permanently delete Invoice '{bill['invoice_no']}' for '{bill['guest_name']}'?\n\n"
            "This cannot be undone.",
        )
        if ok:
            self.db.permanently_delete_bill(bid, actor_role=self._actor_role)
            self.refresh()
            self.bills_changed.emit()

    def _on_preview_pdf(self) -> None:
        bid = self._selected_bill_id()
        if bid is None:
            return
        bill = self.db.get_bill(bid)
        if not bill:
            return
        settings = self.db.get_settings()
        with tempfile.NamedTemporaryFile(
            suffix=".pdf", prefix="hb_preview_", delete=False
        ) as tmp:
            tmp_pdf = Path(tmp.name)
        generate_booking_voucher_pdf(bill, settings, tmp_pdf)
        safe_name = f"{bill['invoice_no']}_{bill['guest_name']}".replace("/", "-").replace(" ", "_")
        dlg = PdfPreviewDialog(tmp_pdf, f"{safe_name}.pdf", parent=self, cleanup_temp=True)
        dlg.exec()

    def _on_save_pdf(self) -> None:
        bid = self._selected_bill_id()
        if bid is None:
            return
        bill = self.db.get_bill(bid)
        if not bill:
            return
        safe_name = f"{bill['invoice_no']}_{bill['guest_name']}.pdf".replace("/", "-").replace(" ", "_")
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Booking Voucher PDF",
            safe_name,
            "PDF Files (*.pdf)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".pdf"):
            dest += ".pdf"
        generate_booking_voucher_pdf(bill, self.db.get_settings(), Path(dest))
        show_info(self, "PDF Saved", f"Booking Voucher PDF saved to:\n{dest}")

    def _on_export_excel(self) -> None:
        if not self._current_bills:
            show_error(self, "Nothing to Export", "There are no bills matching the current filters.")
            return
        default_name = f"hotel_bills_{datetime.now().strftime('%Y%m%d')}.xlsx"
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Bills to Excel",
            default_name,
            "Excel Workbook (*.xlsx)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".xlsx"):
            dest += ".xlsx"
        export_bills_to_excel(self._current_bills, Path(dest), db=self.db)
        show_info(self, "Export Complete", f"Exported {len(self._current_bills)} bill(s) to:\n{dest}")

    def _on_export_csv(self) -> None:
        if not self._current_bills:
            show_error(self, "Nothing to Export", "There are no bills matching the current filters.")
            return
        default_name = f"hotel_bills_{datetime.now().strftime('%Y%m%d')}.csv"
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Bills to CSV",
            default_name,
            "CSV File (*.csv)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".csv"):
            dest += ".csv"
        export_bills_to_csv(self._current_bills, Path(dest))
        show_info(self, "Export Complete", f"Exported {len(self._current_bills)} bill(s) to:\n{dest}")
