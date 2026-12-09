"""Bill Creation & Editing screen with live GST math, customer autofill, and PDF actions."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import tempfile
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database, DuplicateInvoiceError
from app.pdf_generator import generate_booking_voucher_pdf
from app.ui.pdf_preview import PdfPreviewDialog, print_pdf_file
from app.ui.widgets import (
    CustomerAutofillController,
    NoWheelComboBox,
    NoWheelDateEdit,
    NoWheelDateTimeEdit,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    SectionCard,
    confirm_action,
    show_error,
    show_info,
)
from app.utils import (
    BILL_STATUSES,
    amount_in_words_indian,
    calculate_bill_totals,
    calculate_room_line,
    calculate_stay_days,
    format_inr,
    parse_iso_date,
    parse_iso_datetime,
    parse_time_12h,
    validate_invoice_no,
)

PAYMENT_TYPES = ["Cash", "UPI", "Card", "Bank"]


class BillEditorPage(QtWidgets.QWidget):
    """Bill creation / edit form replicating all Booking Voucher fields."""

    bill_saved = QtCore.Signal(int, str)

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._bill_id: int | None = None
        self._bill_date: str = date.today().strftime("%Y-%m-%d")
        self._customer_id: int | None = None
        self._selected_customer_name: str = ""
        self._loading = False
        self._dirty = False

        self._settings: dict[str, Any] = {}
        self._room_types: list[dict[str, Any]] = []
        self._meal_plans: list[dict[str, Any]] = []
        self._cgst_rate: float = 2.5
        self._sgst_rate: float = 2.5

        self._build_ui()
        self.load_new_bill()

    def is_dirty(self) -> bool:
        return self._dirty

    def current_bill_id(self) -> int | None:
        return self._bill_id

    def _mark_dirty(self) -> None:
        if self._loading:
            return
        self._dirty = True
        self._update_status_badges()

    def _update_status_badges(self) -> None:
        if self._bill_id is None:
            self.page_title_lbl.setText("New Bill")
        else:
            inv = self.invoice_no_edit.text().strip()
            self.page_title_lbl.setText(f"Edit Bill — {inv}")

        if self._dirty:
            self.save_state_badge.setText("Unsaved Changes")
            self.save_state_badge.setProperty("badge", "warning")
        else:
            state_txt = "Saved" if self._bill_id is not None else "New Draft"
            self.save_state_badge.setText(state_txt)
            self.save_state_badge.setProperty("badge", "success" if self._bill_id else "info")
        self.save_state_badge.style().unpolish(self.save_state_badge)
        self.save_state_badge.style().polish(self.save_state_badge)

        if self._customer_id is not None:
            self.customer_badge.setText("Linked Saved Customer")
            self.customer_badge.setProperty("badge", "success")
        else:
            self.customer_badge.setText("New Customer (Auto-saves with bill)")
            self.customer_badge.setProperty("badge", "info")
        self.customer_badge.style().unpolish(self.customer_badge)
        self.customer_badge.style().polish(self.customer_badge)

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Sticky Action Bar
        top_bar = QtWidgets.QFrame(self)
        top_bar.setObjectName("TopBar")
        top_layout = QtWidgets.QHBoxLayout(top_bar)
        top_layout.setContentsMargins(24, 12, 24, 12)
        top_layout.setSpacing(8)

        self.page_title_lbl = QtWidgets.QLabel("New Bill", self)
        self.page_title_lbl.setProperty("pageTitle", True)

        self.save_state_badge = QtWidgets.QLabel("New Draft", self)
        self.save_state_badge.setProperty("badge", "info")
        self.save_state_badge.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed
        )

        top_layout.addWidget(self.page_title_lbl)
        top_layout.addSpacing(8)
        top_layout.addWidget(self.save_state_badge)
        top_layout.addStretch(1)

        self.new_btn = QtWidgets.QPushButton("New Bill (Ctrl+N)", self)
        self.new_btn.clicked.connect(self._on_new_clicked)

        self.preview_btn = QtWidgets.QPushButton("Preview", self)
        self.preview_btn.clicked.connect(self.preview_pdf)

        self.save_pdf_btn = QtWidgets.QPushButton("Save as PDF", self)
        self.save_pdf_btn.clicked.connect(self.save_as_pdf)

        self.print_btn = QtWidgets.QPushButton("Print", self)
        self.print_btn.setProperty("variant", "success")
        self.print_btn.clicked.connect(self.print_bill)

        self.save_btn = QtWidgets.QPushButton("Save (Ctrl+S)", self)
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setMinimumWidth(116)
        self.save_btn.clicked.connect(self.save_bill)

        top_layout.addWidget(self.new_btn)
        top_layout.addWidget(self.preview_btn)
        top_layout.addWidget(self.save_pdf_btn)
        top_layout.addWidget(self.print_btn)
        top_layout.addWidget(self.save_btn)
        outer.addWidget(top_bar)

        # Scrollable Form Body
        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        body = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(24, 16, 24, 24)
        layout.setSpacing(14)

        # ------------------------------------------------------------------
        # CARD 1: GUEST DETAILS & INVOICE DETAILS
        # ------------------------------------------------------------------
        top_split = QtWidgets.QHBoxLayout()
        top_split.setSpacing(14)

        guest_card = SectionCard("Guest Details (Type Name, Contact, or Company to Autofill)", body)
        self.customer_badge = QtWidgets.QLabel("New Customer (Auto-saves with bill)", self)
        self.customer_badge.setProperty("badge", "info")
        self.customer_badge.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed
        )
        if guest_card.header_layout:
            guest_card.header_layout.addWidget(
                self.customer_badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter
            )

        g_form = QtWidgets.QFormLayout()
        g_form.setSpacing(9)
        self.guest_name_edit = QtWidgets.QLineEdit(self)
        self.guest_name_edit.setPlaceholderText("Guest full name *")
        self.guest_contact_edit = QtWidgets.QLineEdit(self)
        self.guest_contact_edit.setPlaceholderText("Phone / Mobile number")
        self.guest_company_edit = QtWidgets.QLineEdit(self)
        self.guest_company_edit.setPlaceholderText("Company name (optional)")
        self.guest_gstin_edit = QtWidgets.QLineEdit(self)
        self.guest_gstin_edit.setPlaceholderText("Guest GSTIN (optional)")
        self.guest_email_edit = QtWidgets.QLineEdit(self)
        self.guest_email_edit.setPlaceholderText("Email address (optional)")

        g_form.addRow("Guest Name *", self.guest_name_edit)
        g_form.addRow("Contact", self.guest_contact_edit)
        g_form.addRow("Company", self.guest_company_edit)
        g_form.addRow("Guest GSTIN", self.guest_gstin_edit)
        g_form.addRow("Email", self.guest_email_edit)
        guest_card.main_layout.addLayout(g_form)

        # Attach live autocomplete across Name, Contact, Company
        self._autofill = CustomerAutofillController(
            search_fn=lambda q: self.db.search_customers(q, limit=15),
            fields=[
                (self.guest_name_edit, "name"),
                (self.guest_contact_edit, "contact"),
                (self.guest_company_edit, "company"),
            ],
            parent=self,
        )
        self._autofill.customer_selected.connect(self._apply_autofill_customer)

        self.guest_name_edit.textEdited.connect(self._on_guest_name_edited)
        for le in (
            self.guest_name_edit,
            self.guest_contact_edit,
            self.guest_company_edit,
            self.guest_gstin_edit,
            self.guest_email_edit,
        ):
            le.textChanged.connect(self._mark_dirty)

        invoice_card = SectionCard("Invoice & Booking Details", body)
        i_form = QtWidgets.QFormLayout()
        i_form.setSpacing(9)

        self.invoice_no_edit = QtWidgets.QLineEdit(self)
        self.invoice_no_edit.setPlaceholderText("e.g. 037-00813")
        self.invoice_no_edit.textChanged.connect(self._mark_dirty)

        self.register_no_edit = QtWidgets.QLineEdit(self)
        self.register_no_edit.setPlaceholderText("Hotel register serial no.")
        self.register_no_edit.textChanged.connect(self._mark_dirty)

        self.arrival_date_edit = NoWheelDateEdit(self)
        self.arrival_date_edit.setCalendarPopup(True)
        self.arrival_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.arrival_date_edit.dateChanged.connect(self._on_bill_dates_changed)

        self.departure_date_edit = NoWheelDateEdit(self)
        self.departure_date_edit.setCalendarPopup(True)
        self.departure_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.departure_date_edit.dateChanged.connect(self._on_bill_dates_changed)

        self.persons_spin = NoWheelSpinBox(self)
        self.persons_spin.setRange(1, 500)
        self.persons_spin.valueChanged.connect(self._mark_dirty)

        self.status_combo = NoWheelComboBox(self)
        self.status_combo.addItems(list(BILL_STATUSES))
        self.status_combo.setCurrentText("Confirmed")
        self.status_combo.currentTextChanged.connect(self._mark_dirty)

        self.gst_enabled_chk = QtWidgets.QCheckBox("Apply GST", self)
        self.gst_enabled_chk.toggled.connect(self._on_gst_toggled)

        i_form.addRow("Invoice No *", self.invoice_no_edit)
        i_form.addRow("Register No", self.register_no_edit)
        i_form.addRow("Arrival Date", self.arrival_date_edit)
        i_form.addRow("Departure Date", self.departure_date_edit)
        i_form.addRow("Total Persons", self.persons_spin)
        i_form.addRow("Booking Status", self.status_combo)
        i_form.addRow("Tax Setting", self.gst_enabled_chk)
        invoice_card.main_layout.addLayout(i_form)

        top_split.addWidget(guest_card, 1)
        top_split.addWidget(invoice_card, 1)
        layout.addLayout(top_split)

        # ------------------------------------------------------------------
        # CARD 2: ROOM LINES TABLE
        # ------------------------------------------------------------------
        rooms_card = SectionCard("Room Charges", body)
        add_room_btn = QtWidgets.QPushButton("+ Add Room Row", self)
        add_room_btn.setProperty("variant", "primary")
        add_room_btn.clicked.connect(lambda: self._add_room_row())
        if rooms_card.header_layout:
            rooms_card.header_layout.addWidget(add_room_btn)

        self.room_table = QtWidgets.QTableWidget(0, 14, self)
        self.room_table.setHorizontalHeaderLabels(
            [
                "Room Type",
                "HSN",
                "Check-In Date/Time",
                "Check-Out Date/Time",
                "Days",
                "Rate",
                "Amount",
                "Bed Qty",
                "Bed Amt",
                "Taxable Amt",
                "CGST",
                "SGST",
                "Line Total",
                "",
            ]
        )
        self.room_table.verticalHeader().setVisible(False)
        self.room_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.room_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.room_table.setMinimumHeight(190)

        col_widths = [175, 65, 195, 195, 62, 92, 92, 58, 86, 98, 80, 80, 100, 44]
        hdr = self.room_table.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
        for idx, w in enumerate(col_widths):
            self.room_table.setColumnWidth(idx, w)
        hdr.setStretchLastSection(False)

        rooms_card.main_layout.addWidget(self.room_table)
        layout.addWidget(rooms_card)

        # ------------------------------------------------------------------
        # CARD 3: MEAL PLAN, NOTES, AMOUNT IN WORDS & TAX TOTALS
        # ------------------------------------------------------------------
        mid_split = QtWidgets.QHBoxLayout()
        mid_split.setSpacing(14)

        notes_card = SectionCard("Meal Plan, Notes & Amount in Words", body)
        notes_form = QtWidgets.QFormLayout()
        notes_form.setSpacing(9)

        self.meal_plan_combo = NoWheelComboBox(self)
        self.meal_plan_combo.currentIndexChanged.connect(self._mark_dirty)

        self.notes_edit = QtWidgets.QPlainTextEdit(self)
        self.notes_edit.setPlaceholderText("Special requests, booking remarks, ID details, etc.")
        self.notes_edit.setMinimumHeight(68)
        self.notes_edit.setMaximumHeight(90)
        self.notes_edit.textChanged.connect(self._mark_dirty)

        self.amount_words_lbl = QtWidgets.QLabel("Rupees Zero Only", self)
        self.amount_words_lbl.setWordWrap(True)
        self.amount_words_lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; "
            "padding: 8px 10px; font-weight: 700; color: #1E3A5F;"
        )

        notes_form.addRow("Meal Plan", self.meal_plan_combo)
        notes_form.addRow("Notes", self.notes_edit)
        notes_form.addRow("Amount in Words", self.amount_words_lbl)
        notes_card.main_layout.addLayout(notes_form)

        totals_card = SectionCard("Bill Totals", body)
        t_grid = QtWidgets.QGridLayout()
        t_grid.setSpacing(8)

        self.total_before_tax_lbl = self._make_total_value_lbl()
        self.cgst_title_lbl = QtWidgets.QLabel("CGST (2.5%)", self)
        self.total_cgst_lbl = self._make_total_value_lbl()
        self.sgst_title_lbl = QtWidgets.QLabel("SGST (2.5%)", self)
        self.total_sgst_lbl = self._make_total_value_lbl()
        self.gst_amount_lbl = self._make_total_value_lbl()

        grand_title = QtWidgets.QLabel("Grand Total", self)
        grand_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        self.grand_total_lbl = QtWidgets.QLabel("Rs. 0.00", self)
        self.grand_total_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.grand_total_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #1D4ED8;")

        t_grid.addWidget(QtWidgets.QLabel("Total Before Tax", self), 0, 0)
        t_grid.addWidget(self.total_before_tax_lbl, 0, 1)
        t_grid.addWidget(self.cgst_title_lbl, 1, 0)
        t_grid.addWidget(self.total_cgst_lbl, 1, 1)
        t_grid.addWidget(self.sgst_title_lbl, 2, 0)
        t_grid.addWidget(self.total_sgst_lbl, 2, 1)
        t_grid.addWidget(QtWidgets.QLabel("Total GST Amount", self), 3, 0)
        t_grid.addWidget(self.gst_amount_lbl, 3, 1)

        divider = QtWidgets.QFrame(self)
        divider.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        divider.setStyleSheet("color: #CBD5E1;")
        t_grid.addWidget(divider, 4, 0, 1, 2)

        t_grid.addWidget(grand_title, 5, 0)
        t_grid.addWidget(self.grand_total_lbl, 5, 1)
        t_grid.setColumnStretch(0, 1)
        t_grid.setColumnStretch(1, 1)

        totals_card.main_layout.addLayout(t_grid)
        totals_card.main_layout.addStretch(1)

        mid_split.addWidget(notes_card, 3)
        mid_split.addWidget(totals_card, 2)
        layout.addLayout(mid_split)

        # ------------------------------------------------------------------
        # CARD 4: PAYMENTS RECEIVED & BALANCE
        # ------------------------------------------------------------------
        pay_card = SectionCard("Payments Received", body)
        add_pay_btn = QtWidgets.QPushButton("+ Add Payment", self)
        add_pay_btn.setProperty("variant", "primary")
        add_pay_btn.clicked.connect(lambda: self._add_payment_row())
        if pay_card.header_layout:
            pay_card.header_layout.addWidget(add_pay_btn)

        self.no_payment_lbl = QtWidgets.QLabel("No Payment Received...", self)
        self.no_payment_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.no_payment_lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px dashed #CBD5E1; border-radius: 6px; "
            "padding: 14px; color: #64748B; font-style: italic;"
        )
        pay_card.main_layout.addWidget(self.no_payment_lbl)

        self.payment_table = QtWidgets.QTableWidget(0, 4, self)
        self.payment_table.setHorizontalHeaderLabels(["Payment Date", "Payment Type", "Amount (Rs.)", ""])
        self.payment_table.verticalHeader().setVisible(False)
        self.payment_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.payment_table.setMinimumHeight(130)
        phdr = self.payment_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.payment_table.setColumnWidth(3, 46)
        pay_card.main_layout.addWidget(self.payment_table)

        bal_bar = QtWidgets.QHBoxLayout()
        bal_bar.addStretch(1)
        bal_bar.addWidget(QtWidgets.QLabel("Total Paid:", self))
        self.total_paid_lbl = QtWidgets.QLabel("Rs. 0.00", self)
        self.total_paid_lbl.setStyleSheet("font-weight: 700; color: #047857; font-size: 13px;")
        bal_bar.addWidget(self.total_paid_lbl)
        bal_bar.addSpacing(24)
        bal_bar.addWidget(QtWidgets.QLabel("Balance Due:", self))
        self.balance_due_lbl = QtWidgets.QLabel("Rs. 0.00", self)
        self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #B91C1C; font-size: 14px;")
        bal_bar.addWidget(self.balance_due_lbl)
        pay_card.main_layout.addLayout(bal_bar)

        layout.addWidget(pay_card)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    def _make_total_value_lbl(self) -> QtWidgets.QLabel:
        lbl = QtWidgets.QLabel("Rs. 0.00", self)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet("font-weight: 600; color: #0F172A;")
        return lbl

    def _reload_settings_and_masters(self) -> None:
        self._settings = self.db.get_settings()
        self._room_types = self.db.list_room_types()
        self._meal_plans = self.db.list_meal_plans()

    def refresh_masters(self) -> None:
        """Refresh dropdown choices when Settings change without losing active form entries."""
        self._reload_settings_and_masters()
        prev_meal = self.meal_plan_combo.currentText()
        self._loading = True
        try:
            self._populate_meal_plan_combo(prev_meal)
            for row in range(self.room_table.rowCount()):
                combo = self.room_table.cellWidget(row, 0)
                if isinstance(combo, QtWidgets.QComboBox):
                    current = combo.currentText()
                    self._populate_room_type_combo(combo, current)
        finally:
            self._loading = False

    def _populate_meal_plan_combo(self, selected: str = "") -> None:
        self.meal_plan_combo.clear()
        self.meal_plan_combo.addItem("")
        names = [m["name"] for m in self._meal_plans]
        for n in names:
            self.meal_plan_combo.addItem(n)
        if selected and selected not in names:
            self.meal_plan_combo.addItem(selected)
        idx = self.meal_plan_combo.findText(selected)
        self.meal_plan_combo.setCurrentIndex(max(0, idx))

    def _populate_room_type_combo(self, combo: QtWidgets.QComboBox, selected: str = "") -> None:
        combo.clear()
        names = [rt["name"] for rt in self._room_types]
        for n in names:
            combo.addItem(n)
        if selected and selected not in names:
            combo.addItem(selected)
        if selected:
            idx = combo.findText(selected)
            if idx >= 0:
                combo.setCurrentIndex(idx)

    # ------------------------------------------------------------------
    # Load New / Existing / Duplicate Bill
    # ------------------------------------------------------------------
    def load_new_bill(self) -> None:
        self._reload_settings_and_masters()
        self._loading = True
        try:
            self._bill_id = None
            self._bill_date = date.today().strftime("%Y-%m-%d")
            self._customer_id = None
            self._selected_customer_name = ""

            self.guest_name_edit.clear()
            self.guest_contact_edit.clear()
            self.guest_company_edit.clear()
            self.guest_gstin_edit.clear()
            self.guest_email_edit.clear()

            self.invoice_no_edit.setText(self.db.get_next_invoice_no())
            self.register_no_edit.clear()

            today_q = QtCore.QDate.currentDate()
            self.arrival_date_edit.setDate(today_q)
            self.departure_date_edit.setDate(today_q.addDays(1))
            self.persons_spin.setValue(1)
            self.status_combo.setCurrentText("Confirmed")

            self._cgst_rate = float(self._settings.get("cgst_rate", 2.5))
            self._sgst_rate = float(self._settings.get("sgst_rate", 2.5))
            gst_on = bool(self._settings.get("gst_enabled", 1))
            self.gst_enabled_chk.setChecked(gst_on)
            self.gst_enabled_chk.setText(
                f"Apply GST (CGST {self._cgst_rate:g}% + SGST {self._sgst_rate:g}%)"
            )

            self._populate_meal_plan_combo(self._meal_plans[0]["name"] if self._meal_plans else "")
            self.notes_edit.clear()

            self.room_table.setRowCount(0)
            self.payment_table.setRowCount(0)
            self._add_room_row(mark_dirty=False)
            self._sync_payment_empty_state()
            self._recalculate_all()
            self._dirty = False
            self._update_status_badges()
        finally:
            self._loading = False

    def load_bill(self, bill_id: int) -> None:
        bill = self.db.get_bill(bill_id)
        if not bill:
            show_error(self, "Not Found", "Could not find the selected bill.")
            return
        self._populate_from_bill_dict(bill, as_duplicate=False)

    def load_duplicate_from_bill(self, bill_id: int) -> None:
        bill = self.db.get_bill(bill_id)
        if not bill:
            show_error(self, "Not Found", "Could not find the selected bill to duplicate.")
            return
        self._populate_from_bill_dict(bill, as_duplicate=True)

    def _populate_from_bill_dict(self, bill: dict[str, Any], as_duplicate: bool) -> None:
        self._reload_settings_and_masters()
        self._loading = True
        try:
            self._bill_id = None if as_duplicate else int(bill["id"])
            self._bill_date = (
                date.today().strftime("%Y-%m-%d")
                if as_duplicate
                else (str(bill.get("bill_date", "")).strip() or date.today().strftime("%Y-%m-%d"))
            )
            self._customer_id = bill.get("customer_id")
            self._selected_customer_name = bill.get("guest_name", "") if self._customer_id else ""

            self.guest_name_edit.setText(bill.get("guest_name", ""))
            self.guest_contact_edit.setText(bill.get("guest_contact", ""))
            self.guest_company_edit.setText(bill.get("guest_company", ""))
            self.guest_gstin_edit.setText(bill.get("guest_gstin", ""))
            self.guest_email_edit.setText(bill.get("guest_email", ""))

            if as_duplicate:
                self.invoice_no_edit.setText(self.db.get_next_invoice_no())
                self.register_no_edit.clear()
            else:
                self.invoice_no_edit.setText(bill.get("invoice_no", ""))
                self.register_no_edit.setText(bill.get("register_no", ""))

            arr_d = parse_iso_date(bill["arrival_date"])
            dep_d = parse_iso_date(bill["departure_date"])
            self.arrival_date_edit.setDate(QtCore.QDate(arr_d.year, arr_d.month, arr_d.day))
            self.departure_date_edit.setDate(QtCore.QDate(dep_d.year, dep_d.month, dep_d.day))
            self.persons_spin.setValue(max(1, int(bill.get("total_persons", 1))))
            status_val = "Confirmed" if as_duplicate else str(bill.get("status", "Confirmed"))
            if self.status_combo.findText(status_val) < 0:
                status_val = "Confirmed"
            self.status_combo.setCurrentText(status_val)

            if as_duplicate:
                self._cgst_rate = float(self._settings.get("cgst_rate", 2.5))
                self._sgst_rate = float(self._settings.get("sgst_rate", 2.5))
                self.gst_enabled_chk.setChecked(bool(self._settings.get("gst_enabled", 1)))
            else:
                self._cgst_rate = float(bill.get("cgst_rate", 2.5))
                self._sgst_rate = float(bill.get("sgst_rate", 2.5))
                self.gst_enabled_chk.setChecked(bool(bill.get("gst_enabled", 1)))

            self.gst_enabled_chk.setText(
                f"Apply GST (CGST {self._cgst_rate:g}% + SGST {self._sgst_rate:g}%)"
            )

            self._populate_meal_plan_combo(bill.get("meal_plan", ""))
            self.notes_edit.setPlainText(bill.get("notes", ""))

            self.room_table.setRowCount(0)
            for line in bill.get("room_lines", []):
                self._add_room_row(line_data=line, mark_dirty=False)

            self.payment_table.setRowCount(0)
            if not as_duplicate:
                for pay in bill.get("payments", []):
                    self._add_payment_row(pay_data=pay, mark_dirty=False)

            self._sync_payment_empty_state()
            self._recalculate_all()
            self._dirty = as_duplicate
            self._update_status_badges()
        finally:
            self._loading = False

    # ------------------------------------------------------------------
    # Customer Autofill Handlers
    # ------------------------------------------------------------------
    def _apply_autofill_customer(self, customer: dict[str, Any]) -> None:
        self._loading = True
        try:
            self._customer_id = int(customer["id"])
            self._selected_customer_name = customer.get("name", "")
            self.guest_name_edit.setText(customer.get("name", ""))
            self.guest_contact_edit.setText(customer.get("contact", ""))
            self.guest_company_edit.setText(customer.get("company", ""))
            self.guest_gstin_edit.setText(customer.get("gstin", ""))
            self.guest_email_edit.setText(customer.get("email", ""))
        finally:
            self._loading = False
        self._dirty = True
        self._update_status_badges()

    def _on_guest_name_edited(self, text: str) -> None:
        if self._customer_id is not None:
            if text.strip().lower() != self._selected_customer_name.strip().lower():
                self._customer_id = None
                self._selected_customer_name = ""
                self._update_status_badges()

    # ------------------------------------------------------------------
    # Room Lines Table Management
    # ------------------------------------------------------------------
    def _default_checkin_qdt(self) -> QtCore.QDateTime:
        ci_h, ci_m = parse_time_12h(self._settings.get("default_checkin_time", "12:00 PM"))
        return QtCore.QDateTime(self.arrival_date_edit.date(), QtCore.QTime(ci_h, ci_m))

    def _default_checkout_qdt(self) -> QtCore.QDateTime:
        co_h, co_m = parse_time_12h(self._settings.get("default_checkout_time", "10:00 AM"))
        return QtCore.QDateTime(self.departure_date_edit.date(), QtCore.QTime(co_h, co_m))

    def _on_bill_dates_changed(self) -> None:
        if self._loading:
            return
        if self.departure_date_edit.date() < self.arrival_date_edit.date():
            self._loading = True
            self.departure_date_edit.setDate(self.arrival_date_edit.date().addDays(1))
            self._loading = False

        # For new bills with a single room line that hasn't been saved yet, keep dates convenient
        if self._bill_id is None and self.room_table.rowCount() == 1:
            ci_edit = self.room_table.cellWidget(0, 2)
            co_edit = self.room_table.cellWidget(0, 3)
            if isinstance(ci_edit, QtWidgets.QDateTimeEdit) and isinstance(co_edit, QtWidgets.QDateTimeEdit):
                ci_h, ci_m = parse_time_12h(self._settings.get("default_checkin_time", "12:00 PM"))
                co_h, co_m = parse_time_12h(self._settings.get("default_checkout_time", "10:00 AM"))
                ci_edit.setDateTime(QtCore.QDateTime(self.arrival_date_edit.date(), QtCore.QTime(ci_h, ci_m)))
                co_edit.setDateTime(QtCore.QDateTime(self.departure_date_edit.date(), QtCore.QTime(co_h, co_m)))
        self._mark_dirty()

    def _on_gst_toggled(self) -> None:
        self._recalculate_all()
        self._mark_dirty()

    def _add_room_row(self, line_data: dict[str, Any] | None = None, mark_dirty: bool = True) -> None:
        row = self.room_table.rowCount()
        self.room_table.insertRow(row)
        self.room_table.setRowHeight(row, 38)

        default_rt = self._room_types[0] if self._room_types else {
            "name": "Standard Room",
            "default_rate": 0.0,
            "hsn_code": self._settings.get("hsn_code", "9963") or "9963",
        }

        room_combo = NoWheelComboBox(self)
        sel_name = str(line_data.get("room_type", "")) if line_data else str(default_rt["name"])
        self._populate_room_type_combo(room_combo, sel_name)

        hsn_val = (
            str(line_data.get("hsn_code", ""))
            if line_data
            else str(default_rt.get("hsn_code", "9963"))
        )
        hsn_edit = QtWidgets.QLineEdit(hsn_val or "9963", self)
        hsn_edit.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        ci_edit = NoWheelDateTimeEdit(self)
        ci_edit.setCalendarPopup(True)
        ci_edit.setDisplayFormat("dd-MM-yyyy hh:mm AP")

        co_edit = NoWheelDateTimeEdit(self)
        co_edit.setCalendarPopup(True)
        co_edit.setDisplayFormat("dd-MM-yyyy hh:mm AP")

        if line_data and line_data.get("checkin_datetime"):
            dt = parse_iso_datetime(line_data["checkin_datetime"])
            ci_edit.setDateTime(
                QtCore.QDateTime(QtCore.QDate(dt.year, dt.month, dt.day), QtCore.QTime(dt.hour, dt.minute))
            )
        else:
            ci_edit.setDateTime(self._default_checkin_qdt())

        if line_data and line_data.get("checkout_datetime"):
            dt = parse_iso_datetime(line_data["checkout_datetime"])
            co_edit.setDateTime(
                QtCore.QDateTime(QtCore.QDate(dt.year, dt.month, dt.day), QtCore.QTime(dt.hour, dt.minute))
            )
        else:
            co_edit.setDateTime(self._default_checkout_qdt())

        days_spin = NoWheelDoubleSpinBox(self)
        days_spin.setRange(0.5, 365.0)
        days_spin.setDecimals(1)
        days_spin.setSingleStep(1.0)
        days_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        days_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        if line_data and line_data.get("days") is not None:
            days_spin.setValue(float(line_data["days"]))
        else:
            days_spin.setValue(
                float(
                    calculate_stay_days(
                        ci_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
                        co_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
                    )
                )
            )

        rate_spin = NoWheelDoubleSpinBox(self)
        rate_spin.setRange(0.0, 9_999_999.99)
        rate_spin.setDecimals(2)
        rate_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        rate_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        rate_val = (
            float(line_data["rate"])
            if line_data and line_data.get("rate") is not None
            else float(default_rt.get("default_rate", 0.0))
        )
        rate_spin.setValue(rate_val)

        bed_qty_spin = NoWheelSpinBox(self)
        bed_qty_spin.setRange(0, 50)
        bed_qty_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        bed_qty_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        bed_qty_spin.setValue(int(line_data.get("extra_bed_qty", 0)) if line_data else 0)

        bed_amt_spin = NoWheelDoubleSpinBox(self)
        bed_amt_spin.setRange(0.0, 9_999_999.99)
        bed_amt_spin.setDecimals(2)
        bed_amt_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        bed_amt_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        bed_amt_spin.setValue(float(line_data.get("extra_bed_amount", 0.0)) if line_data else 0.0)

        rm_btn = QtWidgets.QPushButton("✕", self)
        rm_btn.setProperty("variant", "danger")
        rm_btn.setToolTip("Remove room row")
        rm_btn.setFixedWidth(34)

        self.room_table.setCellWidget(row, 0, room_combo)
        self.room_table.setCellWidget(row, 1, hsn_edit)
        self.room_table.setCellWidget(row, 2, ci_edit)
        self.room_table.setCellWidget(row, 3, co_edit)
        self.room_table.setCellWidget(row, 4, days_spin)
        self.room_table.setCellWidget(row, 5, rate_spin)
        self.room_table.setItem(row, 6, self._make_readonly_num_item())
        self.room_table.setCellWidget(row, 7, bed_qty_spin)
        self.room_table.setCellWidget(row, 8, bed_amt_spin)
        self.room_table.setItem(row, 9, self._make_readonly_num_item())
        self.room_table.setItem(row, 10, self._make_readonly_num_item())
        self.room_table.setItem(row, 11, self._make_readonly_num_item())
        self.room_table.setItem(row, 12, self._make_readonly_num_item(bold=True))
        self.room_table.setCellWidget(row, 13, rm_btn)

        # Connect signals dynamically using widget lookup (safe across row deletions)
        room_combo.currentTextChanged.connect(lambda _txt, w=room_combo: self._on_room_type_changed(w))
        hsn_edit.textChanged.connect(lambda _txt: self._mark_dirty())
        ci_edit.dateTimeChanged.connect(lambda _dt, w=ci_edit: self._on_room_dt_changed(w))
        co_edit.dateTimeChanged.connect(lambda _dt, w=co_edit: self._on_room_dt_changed(w))
        days_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        rate_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        bed_qty_spin.valueChanged.connect(lambda _v, w=bed_qty_spin: self._on_bed_qty_changed(w))
        bed_amt_spin.valueChanged.connect(lambda _v, w=bed_amt_spin: self._on_bed_amt_changed(w))
        rm_btn.clicked.connect(lambda _checked=False, w=rm_btn: self._remove_room_row_by_widget(w))

        self._recalculate_all()
        if mark_dirty:
            self._mark_dirty()

    def _make_readonly_num_item(self, bold: bool = False) -> QtWidgets.QTableWidgetItem:
        item = QtWidgets.QTableWidgetItem("0.00")
        item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
        item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        if bold:
            font = QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold)
            item.setFont(font)
        return item

    def _find_row_for_widget(self, table: QtWidgets.QTableWidget, widget: QtWidgets.QWidget, col: int) -> int:
        for r in range(table.rowCount()):
            if table.cellWidget(r, col) is widget:
                return r
        return -1

    def _on_room_type_changed(self, combo: QtWidgets.QComboBox) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, combo, 0)
        if row < 0:
            return
        name = combo.currentText()
        match = next((rt for rt in self._room_types if rt["name"] == name), None)
        if match:
            hsn_edit = self.room_table.cellWidget(row, 1)
            rate_spin = self.room_table.cellWidget(row, 5)
            if isinstance(hsn_edit, QtWidgets.QLineEdit):
                hsn_edit.setText(match.get("hsn_code", "9963") or "9963")
            if isinstance(rate_spin, QtWidgets.QDoubleSpinBox):
                rate_spin.setValue(float(match.get("default_rate", 0.0)))
        self._recalculate_all()
        self._mark_dirty()

    def _on_room_dt_changed(self, dt_widget: QtWidgets.QDateTimeEdit) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, dt_widget, 2)
        if row < 0:
            row = self._find_row_for_widget(self.room_table, dt_widget, 3)
        if row < 0:
            return
        ci_edit = self.room_table.cellWidget(row, 2)
        co_edit = self.room_table.cellWidget(row, 3)
        days_spin = self.room_table.cellWidget(row, 4)
        if (
            isinstance(ci_edit, QtWidgets.QDateTimeEdit)
            and isinstance(co_edit, QtWidgets.QDateTimeEdit)
            and isinstance(days_spin, QtWidgets.QDoubleSpinBox)
        ):
            days = calculate_stay_days(
                ci_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
                co_edit.dateTime().toString("yyyy-MM-dd HH:mm"),
            )
            days_spin.blockSignals(True)
            days_spin.setValue(float(days))
            days_spin.blockSignals(False)
        self._recalculate_all()
        self._mark_dirty()

    def _on_room_numeric_changed(self) -> None:
        if self._loading:
            return
        self._recalculate_all()
        self._mark_dirty()

    def _on_bed_qty_changed(self, qty_spin: QtWidgets.QSpinBox) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, qty_spin, 7)
        if row >= 0 and qty_spin.value() == 0:
            amt_spin = self.room_table.cellWidget(row, 8)
            if isinstance(amt_spin, QtWidgets.QDoubleSpinBox) and amt_spin.value() > 0:
                amt_spin.blockSignals(True)
                amt_spin.setValue(0.0)
                amt_spin.blockSignals(False)
        self._recalculate_all()
        self._mark_dirty()

    def _on_bed_amt_changed(self, amt_spin: QtWidgets.QDoubleSpinBox) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, amt_spin, 8)
        if row >= 0 and amt_spin.value() > 0:
            qty_spin = self.room_table.cellWidget(row, 7)
            if isinstance(qty_spin, QtWidgets.QSpinBox) and qty_spin.value() == 0:
                qty_spin.blockSignals(True)
                qty_spin.setValue(1)
                qty_spin.blockSignals(False)
        self._recalculate_all()
        self._mark_dirty()

    def _remove_room_row_by_widget(self, btn: QtWidgets.QPushButton) -> None:
        row = self._find_row_for_widget(self.room_table, btn, 13)
        if row >= 0:
            self.room_table.removeRow(row)
            self._recalculate_all()
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Payments Table Management
    # ------------------------------------------------------------------
    def _add_payment_row(self, pay_data: dict[str, Any] | None = None, mark_dirty: bool = True) -> None:
        row = self.payment_table.rowCount()
        self.payment_table.insertRow(row)
        self.payment_table.setRowHeight(row, 36)

        date_edit = NoWheelDateEdit(self)
        date_edit.setCalendarPopup(True)
        date_edit.setDisplayFormat("dd-MM-yyyy")
        if pay_data and pay_data.get("payment_date"):
            d = parse_iso_date(pay_data["payment_date"])
            date_edit.setDate(QtCore.QDate(d.year, d.month, d.day))
        else:
            date_edit.setDate(QtCore.QDate.currentDate())

        type_combo = NoWheelComboBox(self)
        type_combo.addItems(PAYMENT_TYPES)
        if pay_data and pay_data.get("payment_type"):
            pt = str(pay_data["payment_type"])
            if type_combo.findText(pt) < 0:
                type_combo.addItem(pt)
            type_combo.setCurrentText(pt)

        amt_spin = NoWheelDoubleSpinBox(self)
        amt_spin.setRange(0.0, 99_999_999.99)
        amt_spin.setDecimals(2)
        amt_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        amt_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        amt_spin.setValue(float(pay_data.get("amount", 0.0)) if pay_data else 0.0)

        rm_btn = QtWidgets.QPushButton("✕", self)
        rm_btn.setProperty("variant", "danger")
        rm_btn.setFixedWidth(34)

        self.payment_table.setCellWidget(row, 0, date_edit)
        self.payment_table.setCellWidget(row, 1, type_combo)
        self.payment_table.setCellWidget(row, 2, amt_spin)
        self.payment_table.setCellWidget(row, 3, rm_btn)

        date_edit.dateChanged.connect(lambda _d: self._mark_dirty())
        type_combo.currentTextChanged.connect(lambda _t: self._mark_dirty())
        amt_spin.valueChanged.connect(lambda _v: self._on_payment_changed())
        rm_btn.clicked.connect(lambda _checked=False, w=rm_btn: self._remove_payment_row_by_widget(w))

        self._sync_payment_empty_state()
        self._recalculate_all()
        if mark_dirty:
            self._mark_dirty()

    def _remove_payment_row_by_widget(self, btn: QtWidgets.QPushButton) -> None:
        row = self._find_row_for_widget(self.payment_table, btn, 3)
        if row >= 0:
            self.payment_table.removeRow(row)
            self._sync_payment_empty_state()
            self._recalculate_all()
            self._mark_dirty()

    def _on_payment_changed(self) -> None:
        if self._loading:
            return
        self._recalculate_all()
        self._mark_dirty()

    def _sync_payment_empty_state(self) -> None:
        has_rows = self.payment_table.rowCount() > 0
        self.no_payment_lbl.setVisible(not has_rows)
        self.payment_table.setVisible(has_rows)

    # ------------------------------------------------------------------
    # Live Calculations & Payload Assembly
    # ------------------------------------------------------------------
    def _collect_room_lines(self) -> list[dict[str, Any]]:
        gst_on = self.gst_enabled_chk.isChecked()
        lines: list[dict[str, Any]] = []
        for r in range(self.room_table.rowCount()):
            room_combo = self.room_table.cellWidget(r, 0)
            hsn_edit = self.room_table.cellWidget(r, 1)
            ci_edit = self.room_table.cellWidget(r, 2)
            co_edit = self.room_table.cellWidget(r, 3)
            days_spin = self.room_table.cellWidget(r, 4)
            rate_spin = self.room_table.cellWidget(r, 5)
            bed_qty_spin = self.room_table.cellWidget(r, 7)
            bed_amt_spin = self.room_table.cellWidget(r, 8)

            days = days_spin.value() if isinstance(days_spin, QtWidgets.QDoubleSpinBox) else 1.0
            rate = rate_spin.value() if isinstance(rate_spin, QtWidgets.QDoubleSpinBox) else 0.0
            bed_qty = bed_qty_spin.value() if isinstance(bed_qty_spin, QtWidgets.QSpinBox) else 0
            bed_amt = bed_amt_spin.value() if isinstance(bed_amt_spin, QtWidgets.QDoubleSpinBox) else 0.0

            calc = calculate_room_line(
                days=days,
                rate=rate,
                extra_bed_amount=bed_amt,
                gst_enabled=gst_on,
                cgst_rate=self._cgst_rate,
                sgst_rate=self._sgst_rate,
            )

            lines.append(
                {
                    "room_type": room_combo.currentText() if isinstance(room_combo, QtWidgets.QComboBox) else "",
                    "hsn_code": (hsn_edit.text().strip() if isinstance(hsn_edit, QtWidgets.QLineEdit) else "9963") or "9963",
                    "checkin_datetime": ci_edit.dateTime().toString("yyyy-MM-dd HH:mm") if isinstance(ci_edit, QtWidgets.QDateTimeEdit) else "",
                    "checkout_datetime": co_edit.dateTime().toString("yyyy-MM-dd HH:mm") if isinstance(co_edit, QtWidgets.QDateTimeEdit) else "",
                    "days": days,
                    "rate": rate,
                    "extra_bed_qty": bed_qty,
                    "extra_bed_amount": bed_amt,
                    **calc,
                }
            )
        return lines

    def _collect_payments(self) -> list[dict[str, Any]]:
        payments: list[dict[str, Any]] = []
        for r in range(self.payment_table.rowCount()):
            date_edit = self.payment_table.cellWidget(r, 0)
            type_combo = self.payment_table.cellWidget(r, 1)
            amt_spin = self.payment_table.cellWidget(r, 2)
            payments.append(
                {
                    "payment_date": date_edit.date().toString("yyyy-MM-dd") if isinstance(date_edit, QtWidgets.QDateEdit) else date.today().strftime("%Y-%m-%d"),
                    "payment_type": type_combo.currentText() if isinstance(type_combo, QtWidgets.QComboBox) else "Cash",
                    "amount": amt_spin.value() if isinstance(amt_spin, QtWidgets.QDoubleSpinBox) else 0.0,
                }
            )
        return payments

    def _recalculate_all(self) -> None:
        lines = self._collect_room_lines()
        for r, line in enumerate(lines):
            for col, key in (
                (6, "amount"),
                (9, "taxable_amount"),
                (10, "cgst_amount"),
                (11, "sgst_amount"),
                (12, "line_total"),
            ):
                item = self.room_table.item(r, col)
                if item:
                    item.setText(format_inr(line[key]))

        payments = self._collect_payments()
        totals = calculate_bill_totals(lines, payments)

        gst_on = self.gst_enabled_chk.isChecked()
        self.cgst_title_lbl.setText(f"CGST ({self._cgst_rate:g}%)" if gst_on else "CGST (Off)")
        self.sgst_title_lbl.setText(f"SGST ({self._sgst_rate:g}%)" if gst_on else "SGST (Off)")

        self.total_before_tax_lbl.setText(f"Rs. {format_inr(totals['total_before_tax'])}")
        self.total_cgst_lbl.setText(f"Rs. {format_inr(totals['total_cgst'])}")
        self.total_sgst_lbl.setText(f"Rs. {format_inr(totals['total_sgst'])}")
        self.gst_amount_lbl.setText(f"Rs. {format_inr(totals['gst_amount'])}")
        self.grand_total_lbl.setText(f"Rs. {format_inr(totals['grand_total'])}")
        self.amount_words_lbl.setText(amount_in_words_indian(totals["grand_total"]))

        self.total_paid_lbl.setText(f"Rs. {format_inr(totals['total_paid'])}")
        bal = totals["balance_due"]
        self.balance_due_lbl.setText(f"Rs. {format_inr(bal)}")
        if bal > 0.009:
            self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #B91C1C; font-size: 14px;")
        else:
            self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #047857; font-size: 14px;")

    def build_bill_payload(self) -> dict[str, Any]:
        lines = self._collect_room_lines()
        payments = self._collect_payments()
        totals = calculate_bill_totals(lines, payments)
        return {
            "id": self._bill_id,
            "invoice_no": self.invoice_no_edit.text().strip(),
            "register_no": self.register_no_edit.text().strip(),
            "bill_date": self._bill_date,
            "status": self.status_combo.currentText(),
            "customer_id": self._customer_id,
            "guest_name": self.guest_name_edit.text().strip(),
            "guest_gstin": self.guest_gstin_edit.text().strip().upper(),
            "guest_company": self.guest_company_edit.text().strip(),
            "guest_contact": self.guest_contact_edit.text().strip(),
            "guest_email": self.guest_email_edit.text().strip(),
            "arrival_date": self.arrival_date_edit.date().toString("yyyy-MM-dd"),
            "departure_date": self.departure_date_edit.date().toString("yyyy-MM-dd"),
            "total_persons": self.persons_spin.value(),
            "meal_plan": self.meal_plan_combo.currentText().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
            "gst_enabled": 1 if self.gst_enabled_chk.isChecked() else 0,
            "cgst_rate": self._cgst_rate,
            "sgst_rate": self._sgst_rate,
            "room_lines": lines,
            "payments": payments,
            **totals,
        }

    # ------------------------------------------------------------------
    # Save / New / Preview / Save PDF / Print
    # ------------------------------------------------------------------
    def _on_new_clicked(self) -> None:
        if self._dirty:
            ok = confirm_action(
                self,
                "Unsaved Changes",
                "Discard unsaved changes on the current bill and start a new bill?",
            )
            if not ok:
                return
        self.load_new_bill()

    def save_bill(self) -> int | None:
        payload = self.build_bill_payload()
        if not payload["guest_name"]:
            show_error(self, "Missing Guest Name", "Please enter the Guest Name before saving.")
            self.guest_name_edit.setFocus()
            return None
        try:
            payload["invoice_no"] = validate_invoice_no(payload["invoice_no"])
        except ValueError as exc:
            show_error(self, "Invalid Invoice No", str(exc))
            self.invoice_no_edit.setFocus()
            return None

        try:
            saved_id = self.db.save_bill(payload, bill_id=self._bill_id)
        except DuplicateInvoiceError as exc:
            show_error(self, "Duplicate Invoice Number", str(exc))
            self.invoice_no_edit.setFocus()
            return None
        except Exception as exc:
            show_error(self, "Save Error", f"Could not save bill:\n{exc}")
            return None

        saved = self.db.get_bill(saved_id)
        if saved:
            self._bill_id = saved_id
            self._customer_id = saved.get("customer_id")
            self._selected_customer_name = saved.get("guest_name", "")
        self._dirty = False
        self._update_status_badges()
        self.bill_saved.emit(saved_id, payload["invoice_no"])
        return saved_id

    def _suggested_pdf_name(self) -> str:
        inv = self.invoice_no_edit.text().strip() or "BookingVoucher"
        guest = self.guest_name_edit.text().strip() or "Guest"
        clean = f"{inv}_{guest}".replace("/", "-").replace("\\", "-").replace(" ", "_")
        return f"{clean}.pdf"

    def _generate_temp_pdf(self) -> Path:
        payload = self.build_bill_payload()
        if not payload["guest_name"]:
            payload["guest_name"] = "-"
        if not payload["invoice_no"]:
            payload["invoice_no"] = "DRAFT"
        with tempfile.NamedTemporaryFile(
            suffix=".pdf", prefix="hb_voucher_", delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
        return generate_booking_voucher_pdf(payload, self.db.get_settings(), tmp_path)

    def preview_pdf(self) -> None:
        tmp_pdf = self._generate_temp_pdf()
        dlg = PdfPreviewDialog(tmp_pdf, self._suggested_pdf_name(), parent=self, cleanup_temp=True)
        dlg.exec()

    def save_as_pdf(self) -> None:
        if self._dirty and self.guest_name_edit.text().strip():
            # Keep DB synced seamlessly when saving PDF of a valid bill
            if self.save_bill() is None:
                return
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Booking Voucher PDF",
            self._suggested_pdf_name(),
            "PDF Files (*.pdf)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".pdf"):
            dest += ".pdf"
        payload = self.build_bill_payload()
        if not payload["guest_name"]:
            payload["guest_name"] = "-"
        generate_booking_voucher_pdf(payload, self.db.get_settings(), Path(dest))
        show_info(self, "PDF Saved", f"Booking Voucher PDF saved to:\n{dest}")

    def print_bill(self) -> None:
        if self._dirty and self.guest_name_edit.text().strip():
            if self.save_bill() is None:
                return
        tmp_pdf = self._generate_temp_pdf()
        print_pdf_file(self, tmp_pdf, self._suggested_pdf_name(), delete_after=True)
