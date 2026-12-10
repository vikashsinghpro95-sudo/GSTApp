"""Bill Creation & Editing screen with live GST slabs, services, discount/round-off, receipts, and WhatsApp share."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database, DuplicateInvoiceError
from app.paths import get_app_data_dir
from app.pdf_generator import generate_booking_voucher_pdf, generate_payment_receipt_pdf
from app.ui.pdf_preview import PdfPreviewDialog, print_pdf_file
from app.ui.setup_wizard import CancellationDialog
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
    build_whatsapp_url,
    calculate_bill_totals,
    calculate_extra_bed_amount,
    calculate_room_line,
    calculate_service_line,
    calculate_stay_days,
    format_display_date,
    format_inr,
    lookup_gst_slab_rate,
    lookup_seasonal_rate,
    parse_iso_date,
    parse_iso_datetime,
    parse_time_12h,
    round_money,
    split_stay_by_seasons,
    validate_contact_and_email,
    validate_gstin,
    validate_invoice_no,
)

PAYMENT_TYPES = ["Cash", "UPI", "Card", "Bank"]


def reveal_in_file_manager(path: Path) -> None:
    """Open Finder/Explorer selecting the generated PDF file (best-effort, cross-platform)."""
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{path}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent)))
    except Exception:
        pass


class _EnterAddRowFilter(QtCore.QObject):
    """Triggers callback when Enter/Return is pressed on the last cell of the last table row."""

    def __init__(self, table: QtWidgets.QTableWidget, target_col: int, add_fn, parent: QtCore.QObject) -> None:
        super().__init__(parent)
        self._table = table
        self._col = target_col
        self._add_fn = add_fn

    def eventFilter(self, obj: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.KeyPress:
            key_ev = event  # type: ignore[assignment]
            if key_ev.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                last_row = self._table.rowCount() - 1
                if last_row >= 0 and self._table.cellWidget(last_row, self._col) is obj:
                    QtCore.QTimer.singleShot(0, self._add_fn)
                    return True
        return super().eventFilter(obj, event)


class BillEditorPage(QtWidgets.QWidget):
    """Bill creation / edit form supporting all hotel GST, service, payment, and cancellation flows."""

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
        self._seasonal_tariffs: list[dict[str, Any]] = []
        self._cgst_rate: float = 2.5
        self._sgst_rate: float = 2.5
        self._cancellation_charge: float = 0.0
        self._cancellation_note: str = ""
        self._actor_role: str = "Owner"

        self._build_ui()
        self.load_new_bill()

    def set_actor_role(self, role: str) -> None:
        self._actor_role = role or "Owner"
        model = self.status_combo.model()
        idx = self.status_combo.findText("Cancelled")
        if idx >= 0 and isinstance(model, QtGui.QStandardItemModel):
            item = model.item(idx)
            if item is not None:
                item.setEnabled(self._actor_role == "Owner")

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
        top_layout.setContentsMargins(20, 10, 20, 10)
        top_layout.setSpacing(6)

        self.page_title_lbl = QtWidgets.QLabel("New Bill", self)
        self.page_title_lbl.setProperty("pageTitle", True)

        self.save_state_badge = QtWidgets.QLabel("New Draft", self)
        self.save_state_badge.setProperty("badge", "info")
        self.save_state_badge.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed
        )

        top_layout.addWidget(self.page_title_lbl)
        top_layout.addSpacing(6)
        top_layout.addWidget(self.save_state_badge)
        top_layout.addStretch(1)

        self.new_btn = QtWidgets.QPushButton("New (Ctrl+N)", self)
        self.new_btn.clicked.connect(self._on_new_clicked)

        self.preview_btn = QtWidgets.QPushButton("Preview", self)
        self.preview_btn.clicked.connect(self.preview_pdf)

        self.save_pdf_btn = QtWidgets.QPushButton("Save PDF", self)
        self.save_pdf_btn.clicked.connect(self.save_as_pdf)

        self.print_btn = QtWidgets.QPushButton("Print (Ctrl+P)", self)
        self.print_btn.setProperty("variant", "success")
        self.print_btn.clicked.connect(self.print_bill)

        self.whatsapp_btn = QtWidgets.QPushButton("WhatsApp Share", self)
        wa_menu = QtWidgets.QMenu(self.whatsapp_btn)
        wa_menu.addAction("Share Booking Voucher", self.share_via_whatsapp)
        wa_menu.addAction("Send Payment Reminder", self.send_payment_reminder)
        self.whatsapp_btn.setMenu(wa_menu)

        self.save_new_btn = QtWidgets.QPushButton("Save & New", self)
        self.save_new_btn.clicked.connect(self.save_and_new)

        self.save_btn = QtWidgets.QPushButton("Save (Ctrl+S)", self)
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setMinimumWidth(104)
        self.save_btn.clicked.connect(self.save_bill)

        for b in (
            self.new_btn,
            self.preview_btn,
            self.save_pdf_btn,
            self.print_btn,
            self.whatsapp_btn,
            self.save_new_btn,
            self.save_btn,
        ):
            top_layout.addWidget(b)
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

        guest_card = SectionCard("Bill To (Company / Agent) & Lead Guest (Type to Autofill)", body)
        self.customer_badge = QtWidgets.QLabel("New Customer (Auto-saves with bill)", self)
        self.customer_badge.setProperty("badge", "info")
        self.customer_badge.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed
        )
        if guest_card.header_layout:
            guest_card.header_layout.addWidget(
                self.customer_badge, 0, QtCore.Qt.AlignmentFlag.AlignVCenter
            )

        billto_hdr = QtWidgets.QLabel("Bill To (Company / Agent)", self)
        billto_hdr.setStyleSheet("font-size: 11px; font-weight: 700; color: #1E3A5F; text-transform: uppercase;")
        guest_card.main_layout.addWidget(billto_hdr)

        bt_form = QtWidgets.QFormLayout()
        bt_form.setSpacing(6)
        self.guest_company_edit = QtWidgets.QLineEdit(self)
        self.guest_company_edit.setPlaceholderText("Company / Travel Agent name (optional)")
        self.guest_gstin_edit = QtWidgets.QLineEdit(self)
        self.guest_gstin_edit.setPlaceholderText("15-char Company GSTIN (optional)")
        self.guest_state_edit = QtWidgets.QLineEdit(self)
        self.guest_state_edit.setPlaceholderText("State (auto-filled from valid GSTIN)")
        self.guest_address_edit = QtWidgets.QLineEdit(self)
        self.guest_address_edit.setPlaceholderText("Company / Billing Address (optional)")
        self.booker_contact_edit = QtWidgets.QLineEdit(self)
        self.booker_contact_edit.setPlaceholderText("Booker / Agent phone (optional)")
        self.booker_email_edit = QtWidgets.QLineEdit(self)
        self.booker_email_edit.setPlaceholderText("Booker / Agent email (optional)")

        bt_form.addRow("Company / Agent", self.guest_company_edit)
        bt_form.addRow("Company GSTIN", self.guest_gstin_edit)
        bt_form.addRow("State", self.guest_state_edit)
        bt_form.addRow("Billing Address", self.guest_address_edit)
        bt_form.addRow("Booker Contact", self.booker_contact_edit)
        bt_form.addRow("Booker Email", self.booker_email_edit)
        guest_card.main_layout.addLayout(bt_form)

        lead_hdr = QtWidgets.QLabel("Lead Guest Details", self)
        lead_hdr.setStyleSheet("font-size: 11px; font-weight: 700; color: #1E3A5F; margin-top: 4px; text-transform: uppercase;")
        guest_card.main_layout.addWidget(lead_hdr)

        g_form = QtWidgets.QFormLayout()
        g_form.setSpacing(6)
        self.guest_name_edit = QtWidgets.QLineEdit(self)
        self.guest_name_edit.setPlaceholderText("Lead guest full name * (English, Hindi, Gujarati)")
        self.guest_contact_edit = QtWidgets.QLineEdit(self)
        self.guest_contact_edit.setPlaceholderText("Guest Phone / Mobile number")
        self.guest_email_edit = QtWidgets.QLineEdit(self)
        self.guest_email_edit.setPlaceholderText("Guest email address (optional)")

        self.guest_warn_lbl = QtWidgets.QLabel("", self)
        self.guest_warn_lbl.setWordWrap(True)
        self.guest_warn_lbl.setStyleSheet("color: #B45309; font-size: 11px; font-weight: 600;")
        self.guest_warn_lbl.setVisible(False)

        g_form.addRow("Lead Guest *", self.guest_name_edit)
        g_form.addRow("Guest Contact", self.guest_contact_edit)
        g_form.addRow("Guest Email", self.guest_email_edit)
        guest_card.main_layout.addLayout(g_form)
        guest_card.main_layout.addWidget(self.guest_warn_lbl)

        self._autofill = CustomerAutofillController(
            search_fn=lambda q: self.db.search_customers(q, limit=15),
            fields=[
                (self.guest_name_edit, "name"),
                (self.guest_contact_edit, "contact"),
                (self.guest_company_edit, "company"),
                (self.guest_gstin_edit, "gstin"),
                (self.booker_contact_edit, "booker_contact"),
            ],
            parent=self,
        )
        self._autofill.customer_selected.connect(self._apply_autofill_customer)

        self.guest_name_edit.textEdited.connect(self._on_guest_name_edited)
        self.guest_gstin_edit.textChanged.connect(self._on_guest_validation_changed)
        self.guest_contact_edit.textChanged.connect(self._on_guest_validation_changed)
        self.guest_email_edit.textChanged.connect(self._on_guest_validation_changed)
        self.booker_contact_edit.textChanged.connect(self._on_guest_validation_changed)
        self.booker_email_edit.textChanged.connect(self._on_guest_validation_changed)
        for le in (
            self.guest_name_edit,
            self.guest_contact_edit,
            self.guest_company_edit,
            self.guest_gstin_edit,
            self.guest_email_edit,
            self.guest_address_edit,
            self.guest_state_edit,
            self.booker_contact_edit,
            self.booker_email_edit,
        ):
            le.textChanged.connect(self._mark_dirty)

        invoice_card = SectionCard("Invoice & Booking Details", body)
        i_form = QtWidgets.QFormLayout()
        i_form.setSpacing(8)

        self.invoice_no_edit = QtWidgets.QLineEdit(self)
        self.invoice_no_edit.setMaxLength(16)
        self.invoice_no_edit.setPlaceholderText("e.g. 037-00813 (max 16 chars)")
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

        status_row = QtWidgets.QHBoxLayout()
        self.status_combo = NoWheelComboBox(self)
        self.status_combo.addItems(list(BILL_STATUSES))
        self.status_combo.setCurrentText("Confirmed")
        self.status_combo.currentTextChanged.connect(self._on_status_changed)
        self.cancel_calc_btn = QtWidgets.QPushButton("Cancel Charge...", self)
        self.cancel_calc_btn.clicked.connect(self._open_cancellation_dialog)
        status_row.addWidget(self.status_combo, 1)
        status_row.addWidget(self.cancel_calc_btn)

        self.booking_source_edit = QtWidgets.QLineEdit(self)
        self.booking_source_edit.setPlaceholderText("Direct / Walk-in / Agent / OTA (optional)")
        self.booking_source_edit.textChanged.connect(self._mark_dirty)

        self.advance_note_edit = QtWidgets.QLineEdit(self)
        self.advance_note_edit.setPlaceholderText("Advance / guarantee note (optional)")
        self.advance_note_edit.textChanged.connect(self._mark_dirty)

        self.gst_enabled_chk = QtWidgets.QCheckBox("Apply GST", self)
        self.gst_enabled_chk.toggled.connect(self._on_gst_toggled)

        i_form.addRow("Invoice No *", self.invoice_no_edit)
        i_form.addRow("Register No", self.register_no_edit)
        i_form.addRow("Arrival Date", self.arrival_date_edit)
        i_form.addRow("Departure Date", self.departure_date_edit)
        i_form.addRow("Total Persons", self.persons_spin)
        i_form.addRow("Booking Status", status_row)
        i_form.addRow("Booking Source", self.booking_source_edit)
        i_form.addRow("Advance Note", self.advance_note_edit)
        i_form.addRow("Tax Setting", self.gst_enabled_chk)
        invoice_card.main_layout.addLayout(i_form)

        top_split.addWidget(guest_card, 1)
        top_split.addWidget(invoice_card, 1)
        layout.addLayout(top_split)

        # ------------------------------------------------------------------
        # CARD 2: ROOM CHARGES TABLE + QUICK-ADD / DUPLICATE / APPLY DATES
        # ------------------------------------------------------------------
        rooms_card = SectionCard("Room Charges", body)
        if rooms_card.header_layout:
            rooms_card.header_layout.addWidget(QtWidgets.QLabel("No. of rooms:", self))
            self.multi_room_spin = NoWheelSpinBox(self)
            self.multi_room_spin.setRange(1, 25)
            self.multi_room_spin.setValue(1)
            self.multi_room_spin.setFixedWidth(56)

            add_multi_btn = QtWidgets.QPushButton("+ Add Room(s)", self)
            add_multi_btn.setProperty("variant", "primary")
            add_multi_btn.clicked.connect(self._on_add_multiple_rooms)

            dup_row_btn = QtWidgets.QPushButton("Duplicate Row", self)
            dup_row_btn.clicked.connect(self._on_duplicate_room_row)

            apply_dates_btn = QtWidgets.QPushButton("Apply Bill Dates to All Rows", self)
            apply_dates_btn.clicked.connect(self._on_apply_bill_dates_to_all)

            split_season_btn = QtWidgets.QPushButton("Split Seasons", self)
            split_season_btn.setToolTip("Split rows whose stay spans multiple seasonal tariff ranges")
            split_season_btn.clicked.connect(self._on_split_all_rooms_by_seasons)

            rooms_card.header_layout.addWidget(self.multi_room_spin)
            rooms_card.header_layout.addWidget(add_multi_btn)
            rooms_card.header_layout.addWidget(dup_row_btn)
            rooms_card.header_layout.addWidget(apply_dates_btn)
            rooms_card.header_layout.addWidget(split_season_btn)

        self.room_table = QtWidgets.QTableWidget(0, 16, self)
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
                "CGST %",
                "CGST",
                "SGST %",
                "SGST",
                "Line Total",
                "",
            ]
        )
        self.room_table.verticalHeader().setVisible(False)
        self.room_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.room_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.room_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.room_table.setMinimumHeight(185)

        col_widths = [165, 62, 190, 190, 58, 88, 88, 56, 86, 94, 62, 76, 62, 76, 96, 42]
        hdr = self.room_table.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
        for idx, w in enumerate(col_widths):
            self.room_table.setColumnWidth(idx, w)
        hdr.setStretchLastSection(False)

        self._room_enter_filter = _EnterAddRowFilter(
            self.room_table, 12, lambda: self._add_room_row(), self
        )

        rooms_card.main_layout.addWidget(self.room_table)
        layout.addWidget(rooms_card)

        # ------------------------------------------------------------------
        # CARD 2B: ADDITIONAL SERVICES TABLE
        # ------------------------------------------------------------------
        svc_card = SectionCard("Additional Services (Meals, Transport, Sightseeing, etc.)", body)
        add_svc_btn = QtWidgets.QPushButton("+ Add Service", self)
        add_svc_btn.clicked.connect(lambda: self._add_service_row())
        if svc_card.header_layout:
            svc_card.header_layout.addWidget(add_svc_btn)

        self.service_table = QtWidgets.QTableWidget(0, 10, self)
        self.service_table.setHorizontalHeaderLabels(
            ["Description", "SAC/HSN", "Qty", "Rate", "Amount", "GST %", "CGST", "SGST", "Line Total", ""]
        )
        self.service_table.verticalHeader().setVisible(False)
        self.service_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.service_table.setMinimumHeight(105)
        shdr = self.service_table.horizontalHeader()
        shdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Interactive)
        shdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c_i, w in ((1, 74), (2, 64), (3, 94), (4, 94), (5, 70), (6, 80), (7, 80), (8, 100), (9, 42)):
            self.service_table.setColumnWidth(c_i, w)
        self._svc_enter_filter = _EnterAddRowFilter(
            self.service_table, 5, lambda: self._add_service_row(), self
        )
        svc_card.main_layout.addWidget(self.service_table)
        layout.addWidget(svc_card)

        # ------------------------------------------------------------------
        # CARD 3: MEAL PLAN, NOTES, DISCOUNT, ROUND-OFF & TAX TOTALS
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

        self.cancel_info_lbl = QtWidgets.QLabel("", self)
        self.cancel_info_lbl.setWordWrap(True)
        self.cancel_info_lbl.setStyleSheet("color: #B91C1C; font-weight: 600; font-size: 12px;")
        self.cancel_info_lbl.setVisible(False)

        notes_form.addRow("Meal Plan", self.meal_plan_combo)
        notes_form.addRow("Notes", self.notes_edit)
        notes_form.addRow("Amount in Words", self.amount_words_lbl)
        notes_card.main_layout.addLayout(notes_form)
        notes_card.main_layout.addWidget(self.cancel_info_lbl)

        totals_card = SectionCard("Bill Totals, Discount & Round-Off", body)
        t_grid = QtWidgets.QGridLayout()
        t_grid.setSpacing(8)

        self.discount_type_combo = NoWheelComboBox(self)
        self.discount_type_combo.addItem("No Discount", "none")
        self.discount_type_combo.addItem("Percent (%)", "percent")
        self.discount_type_combo.addItem("Fixed (₹)", "fixed")
        self.discount_type_combo.currentIndexChanged.connect(self._on_discount_changed)

        self.discount_val_spin = NoWheelDoubleSpinBox(self)
        self.discount_val_spin.setRange(0.0, 9_999_999.99)
        self.discount_val_spin.setDecimals(2)
        self.discount_val_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.discount_val_spin.setEnabled(False)
        self.discount_val_spin.valueChanged.connect(self._on_discount_changed)

        self.round_off_chk = QtWidgets.QCheckBox("Round-off to Nearest Rupee", self)
        self.round_off_chk.toggled.connect(self._on_round_off_toggled)

        self.subtotal_lbl = self._make_total_value_lbl()
        self.discount_amt_lbl = self._make_total_value_lbl()
        self.total_before_tax_lbl = self._make_total_value_lbl()
        self.total_cgst_lbl = self._make_total_value_lbl()
        self.total_sgst_lbl = self._make_total_value_lbl()
        self.gst_amount_lbl = self._make_total_value_lbl()
        self.round_off_lbl = self._make_total_value_lbl()

        grand_title = QtWidgets.QLabel("Grand Total", self)
        grand_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        self.grand_total_lbl = QtWidgets.QLabel("₹ 0.00", self)
        self.grand_total_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.grand_total_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #1D4ED8;")

        disc_row = QtWidgets.QHBoxLayout()
        disc_row.addWidget(self.discount_type_combo, 1)
        disc_row.addWidget(self.discount_val_spin, 1)

        t_grid.addWidget(QtWidgets.QLabel("Sub-Total", self), 0, 0)
        t_grid.addWidget(self.subtotal_lbl, 0, 1)
        t_grid.addLayout(disc_row, 1, 0)
        t_grid.addWidget(self.discount_amt_lbl, 1, 1)
        t_grid.addWidget(QtWidgets.QLabel("Total Before Tax", self), 2, 0)
        t_grid.addWidget(self.total_before_tax_lbl, 2, 1)
        t_grid.addWidget(QtWidgets.QLabel("CGST Total", self), 3, 0)
        t_grid.addWidget(self.total_cgst_lbl, 3, 1)
        t_grid.addWidget(QtWidgets.QLabel("SGST Total", self), 4, 0)
        t_grid.addWidget(self.total_sgst_lbl, 4, 1)
        t_grid.addWidget(QtWidgets.QLabel("Total GST Amount", self), 5, 0)
        t_grid.addWidget(self.gst_amount_lbl, 5, 1)
        t_grid.addWidget(self.round_off_chk, 6, 0)
        t_grid.addWidget(self.round_off_lbl, 6, 1)

        divider = QtWidgets.QFrame(self)
        divider.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        divider.setStyleSheet("color: #CBD5E1;")
        t_grid.addWidget(divider, 7, 0, 1, 2)

        t_grid.addWidget(grand_title, 8, 0)
        t_grid.addWidget(self.grand_total_lbl, 8, 1)
        t_grid.setColumnStretch(0, 1)
        t_grid.setColumnStretch(1, 1)

        totals_card.main_layout.addLayout(t_grid)
        totals_card.main_layout.addStretch(1)

        mid_split.addWidget(notes_card, 3)
        mid_split.addWidget(totals_card, 2)
        layout.addLayout(mid_split)

        # ------------------------------------------------------------------
        # CARD 4: ADVANCE / BOOKING PAYMENT + PAYMENTS RECEIVED & BALANCE
        # ------------------------------------------------------------------
        pay_card = SectionCard("Advance & Payments Received", body)
        add_pay_btn = QtWidgets.QPushButton("+ Add Payment", self)
        add_pay_btn.setProperty("variant", "primary")
        add_pay_btn.clicked.connect(lambda: self._add_payment_row())
        if pay_card.header_layout:
            pay_card.header_layout.addWidget(add_pay_btn)

        adv_frame = QtWidgets.QFrame(self)
        adv_frame.setStyleSheet(
            "background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px; padding: 6px;"
        )
        adv_row = QtWidgets.QHBoxLayout(adv_frame)
        adv_row.setContentsMargins(8, 6, 8, 6)
        adv_row.setSpacing(8)

        adv_lbl = QtWidgets.QLabel("Advance / Booking Amt:", self)
        adv_lbl.setStyleSheet("font-weight: 700; color: #1E3A5F; border: none;")

        self.advance_amount_spin = NoWheelDoubleSpinBox(self)
        self.advance_amount_spin.setRange(0.0, 99_999_999.99)
        self.advance_amount_spin.setDecimals(2)
        self.advance_amount_spin.setPrefix("₹ ")
        self.advance_amount_spin.setMinimumWidth(118)

        self.advance_date_edit = NoWheelDateEdit(self)
        self.advance_date_edit.setCalendarPopup(True)
        self.advance_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.advance_date_edit.setDate(QtCore.QDate.currentDate())

        self.advance_mode_combo = NoWheelComboBox(self)
        self.advance_mode_combo.addItems(PAYMENT_TYPES)

        self.advance_ref_edit = QtWidgets.QLineEdit(self)
        self.advance_ref_edit.setPlaceholderText("Advance Ref / UTR / Receipt No.")

        self.apply_advance_btn = QtWidgets.QPushButton("Record Advance", self)
        self.apply_advance_btn.setProperty("variant", "success")
        self.apply_advance_btn.clicked.connect(self._sync_advance_payment_row)

        for w in (self.advance_amount_spin,):
            w.valueChanged.connect(lambda _v: self._on_advance_fields_edited())
        self.advance_date_edit.dateChanged.connect(lambda _d: self._on_advance_fields_edited())
        self.advance_mode_combo.currentTextChanged.connect(lambda _t: self._on_advance_fields_edited())
        self.advance_ref_edit.textChanged.connect(lambda _t: self._on_advance_fields_edited())

        adv_row.addWidget(adv_lbl)
        adv_row.addWidget(self.advance_amount_spin)
        adv_row.addWidget(QtWidgets.QLabel("Date:", self))
        adv_row.addWidget(self.advance_date_edit)
        adv_row.addWidget(QtWidgets.QLabel("Mode:", self))
        adv_row.addWidget(self.advance_mode_combo)
        adv_row.addWidget(self.advance_ref_edit, 1)
        adv_row.addWidget(self.apply_advance_btn)
        pay_card.main_layout.addWidget(adv_frame)

        self.no_payment_lbl = QtWidgets.QLabel("No Payment Received...", self)
        self.no_payment_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.no_payment_lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px dashed #CBD5E1; border-radius: 6px; "
            "padding: 14px; color: #64748B; font-style: italic;"
        )
        pay_card.main_layout.addWidget(self.no_payment_lbl)

        self.payment_table = QtWidgets.QTableWidget(0, 6, self)
        self.payment_table.setHorizontalHeaderLabels(
            ["Payment Date", "Payment Type", "Amount (₹)", "Reference", "Receipt", ""]
        )
        self.payment_table.verticalHeader().setVisible(False)
        self.payment_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.payment_table.setMinimumHeight(130)
        phdr = self.payment_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Fixed)
        phdr.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.payment_table.setColumnWidth(4, 92)
        self.payment_table.setColumnWidth(5, 46)
        pay_card.main_layout.addWidget(self.payment_table)

        bal_bar = QtWidgets.QHBoxLayout()
        bal_bar.addStretch(1)
        bal_bar.addWidget(QtWidgets.QLabel("Total Paid:", self))
        self.total_paid_lbl = QtWidgets.QLabel("₹ 0.00", self)
        self.total_paid_lbl.setStyleSheet("font-weight: 700; color: #047857; font-size: 13px;")
        bal_bar.addWidget(self.total_paid_lbl)
        bal_bar.addSpacing(24)
        bal_bar.addWidget(QtWidgets.QLabel("Balance Due:", self))
        self.balance_due_lbl = QtWidgets.QLabel("₹ 0.00", self)
        self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #B91C1C; font-size: 14px;")
        bal_bar.addWidget(self.balance_due_lbl)
        pay_card.main_layout.addLayout(bal_bar)

        layout.addWidget(pay_card)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    def _make_total_value_lbl(self) -> QtWidgets.QLabel:
        lbl = QtWidgets.QLabel("₹ 0.00", self)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        lbl.setStyleSheet("font-weight: 600; color: #0F172A;")
        return lbl

    def _reload_settings_and_masters(self) -> None:
        self._settings = self.db.get_settings()
        self._room_types = self.db.list_room_types()
        self._meal_plans = self.db.list_meal_plans()
        self._seasonal_tariffs = self.db.list_seasonal_tariffs()

    def refresh_masters(self) -> None:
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
            self._cancellation_charge = 0.0
            self._cancellation_note = ""

            self.guest_name_edit.clear()
            self.guest_contact_edit.clear()
            self.guest_company_edit.clear()
            self.guest_gstin_edit.clear()
            self.guest_email_edit.clear()
            self.guest_address_edit.clear()
            self.guest_state_edit.clear()
            self.booker_contact_edit.clear()
            self.booker_email_edit.clear()
            self.guest_warn_lbl.setVisible(False)

            self.advance_amount_spin.setValue(0.0)
            self.advance_date_edit.setDate(QtCore.QDate.currentDate())
            self.advance_mode_combo.setCurrentIndex(0)
            self.advance_ref_edit.clear()

            self.invoice_no_edit.setText(self.db.get_next_invoice_no())
            self.register_no_edit.clear()
            self.booking_source_edit.clear()
            self.advance_note_edit.clear()

            today_q = QtCore.QDate.currentDate()
            self.arrival_date_edit.setDate(today_q)
            self.departure_date_edit.setDate(today_q.addDays(1))
            self.persons_spin.setValue(1)
            self.status_combo.setCurrentText("Confirmed")
            self._update_cancellation_display()

            self._cgst_rate = float(self._settings.get("cgst_rate", 2.5))
            self._sgst_rate = float(self._settings.get("sgst_rate", 2.5))
            gst_on = bool(self._settings.get("gst_enabled", 1))
            self.gst_enabled_chk.setChecked(gst_on)
            self.gst_enabled_chk.setText(
                f"Apply GST (Default {self._cgst_rate:g}% + {self._sgst_rate:g}%)"
            )

            self.discount_type_combo.setCurrentIndex(0)
            self.discount_val_spin.setValue(0.0)
            self.discount_val_spin.setEnabled(False)
            self.round_off_chk.setChecked(bool(self._settings.get("round_off_enabled", 0)))

            self._populate_meal_plan_combo(self._meal_plans[0]["name"] if self._meal_plans else "")
            self.notes_edit.clear()

            self.room_table.setRowCount(0)
            self.service_table.setRowCount(0)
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
            self.guest_address_edit.setText(bill.get("guest_address", ""))
            self.guest_state_edit.setText(bill.get("guest_state", ""))
            self.booker_contact_edit.setText(bill.get("booker_contact", ""))
            self.booker_email_edit.setText(bill.get("booker_email", ""))

            if as_duplicate:
                self.invoice_no_edit.setText(self.db.get_next_invoice_no())
                self.register_no_edit.clear()
                self._cancellation_charge = 0.0
                self._cancellation_note = ""
            else:
                self.invoice_no_edit.setText(bill.get("invoice_no", ""))
                self.register_no_edit.setText(bill.get("register_no", ""))
                self._cancellation_charge = float(bill.get("cancellation_charge", 0.0))
                self._cancellation_note = str(bill.get("cancellation_note", ""))

            self.booking_source_edit.setText(bill.get("booking_source", ""))
            self.advance_note_edit.setText(bill.get("advance_note", ""))

            arr_d = parse_iso_date(bill["arrival_date"])
            dep_d = parse_iso_date(bill["departure_date"])
            self.arrival_date_edit.setDate(QtCore.QDate(arr_d.year, arr_d.month, arr_d.day))
            self.departure_date_edit.setDate(QtCore.QDate(dep_d.year, dep_d.month, dep_d.day))
            self.persons_spin.setValue(max(1, int(bill.get("total_persons", 1))))

            status_val = "Confirmed" if as_duplicate else str(bill.get("status", "Confirmed"))
            if self.status_combo.findText(status_val) < 0:
                status_val = "Confirmed"
            self.status_combo.setCurrentText(status_val)
            self._update_cancellation_display()

            if as_duplicate:
                self._cgst_rate = float(self._settings.get("cgst_rate", 2.5))
                self._sgst_rate = float(self._settings.get("sgst_rate", 2.5))
                self.gst_enabled_chk.setChecked(bool(self._settings.get("gst_enabled", 1)))
                self.round_off_chk.setChecked(bool(self._settings.get("round_off_enabled", 0)))
            else:
                self._cgst_rate = float(bill.get("cgst_rate", 2.5))
                self._sgst_rate = float(bill.get("sgst_rate", 2.5))
                self.gst_enabled_chk.setChecked(bool(bill.get("gst_enabled", 1)))
                has_ro = abs(float(bill.get("round_off", 0.0))) > 0.0001
                self.round_off_chk.setChecked(has_ro or bool(self._settings.get("round_off_enabled", 0)))

            self.gst_enabled_chk.setText(
                f"Apply GST (Default {self._cgst_rate:g}% + {self._sgst_rate:g}%)"
            )

            d_type = str(bill.get("discount_type", "none")).lower()
            d_idx = max(0, self.discount_type_combo.findData(d_type))
            self.discount_type_combo.setCurrentIndex(d_idx)
            self.discount_val_spin.setValue(float(bill.get("discount_value", 0.0)))
            self.discount_val_spin.setEnabled(d_idx > 0)

            self._populate_meal_plan_combo(bill.get("meal_plan", ""))
            self.notes_edit.setPlainText(bill.get("notes", ""))

            self.room_table.setRowCount(0)
            for line in bill.get("room_lines", []):
                self._add_room_row(line_data=line, mark_dirty=False)

            self.service_table.setRowCount(0)
            for svc in bill.get("service_lines", []):
                self._add_service_row(svc_data=svc, mark_dirty=False)

            self.payment_table.setRowCount(0)
            self.advance_amount_spin.setValue(0.0)
            self.advance_date_edit.setDate(QtCore.QDate.currentDate())
            self.advance_mode_combo.setCurrentIndex(0)
            self.advance_ref_edit.clear()
            if not as_duplicate:
                adv_loaded = False
                for pay in bill.get("payments", []):
                    self._add_payment_row(pay_data=pay, mark_dirty=False)
                    if pay.get("is_advance") and not adv_loaded:
                        adv_loaded = True
                        self.advance_amount_spin.setValue(float(pay.get("amount", 0.0)))
                        if pay.get("payment_date"):
                            ad = parse_iso_date(pay["payment_date"])
                            self.advance_date_edit.setDate(QtCore.QDate(ad.year, ad.month, ad.day))
                        if pay.get("payment_type"):
                            self.advance_mode_combo.setCurrentText(str(pay["payment_type"]))
                        self.advance_ref_edit.setText(str(pay.get("reference", "")))

            self._sync_payment_empty_state()
            self._on_guest_validation_changed()
            self._recalculate_all()
            self._dirty = as_duplicate
            self._update_status_badges()
        finally:
            self._loading = False

    # ------------------------------------------------------------------
    # Guest Validation & Autofill
    # ------------------------------------------------------------------
    def _on_guest_validation_changed(self) -> None:
        warnings: list[str] = []
        gstin_txt = self.guest_gstin_edit.text().strip().upper()
        if gstin_txt:
            ok, state_name, msg = validate_gstin(gstin_txt)
            if state_name and not self._loading:
                self.guest_state_edit.setText(state_name)
            if not ok and msg:
                warnings.append(msg)
        warnings.extend(
            validate_contact_and_email(
                self.guest_contact_edit.text(),
                self.guest_email_edit.text(),
            )
        )
        warnings.extend(
            validate_contact_and_email(
                self.booker_contact_edit.text(),
                self.booker_email_edit.text(),
            )
        )
        if warnings:
            self.guest_warn_lbl.setText("Note: " + "  |  ".join(warnings))
            self.guest_warn_lbl.setVisible(True)
        else:
            self.guest_warn_lbl.setVisible(False)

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
            self.guest_address_edit.setText(customer.get("address", ""))
            self.guest_state_edit.setText(customer.get("state", ""))
            self.booker_contact_edit.setText(customer.get("booker_contact", ""))
            self.booker_email_edit.setText(customer.get("booker_email", ""))
        finally:
            self._loading = False
        self._on_guest_validation_changed()
        self._dirty = True
        self._update_status_badges()

    def _on_guest_name_edited(self, text: str) -> None:
        if self._customer_id is not None:
            if text.strip().lower() != self._selected_customer_name.strip().lower():
                self._customer_id = None
                self._selected_customer_name = ""
                self._update_status_badges()

    # ------------------------------------------------------------------
    # Status & Cancellation
    # ------------------------------------------------------------------
    def _update_cancellation_display(self) -> None:
        is_can = self.status_combo.currentText() == "Cancelled"
        self.cancel_calc_btn.setVisible(is_can or self._cancellation_charge > 0)
        if self._cancellation_charge > 0 or is_can:
            note_txt = f" ({self._cancellation_note})" if self._cancellation_note else ""
            self.cancel_info_lbl.setText(
                f"Cancelled Booking — Charge: ₹ {format_inr(self._cancellation_charge)}{note_txt}"
            )
            self.cancel_info_lbl.setVisible(self._cancellation_charge > 0 or is_can)
        else:
            self.cancel_info_lbl.setVisible(False)

    def _on_status_changed(self, new_status: str) -> None:
        if self._loading:
            return
        if new_status == "Cancelled" and self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can cancel bills.")
            self.status_combo.blockSignals(True)
            self.status_combo.setCurrentText("Confirmed")
            self.status_combo.blockSignals(False)
            return
        self._update_cancellation_display()
        self._mark_dirty()
        if new_status == "Cancelled":
            self._open_cancellation_dialog()

    def _open_cancellation_dialog(self) -> None:
        lines = self._collect_room_lines()
        svcs = self._collect_service_lines()
        base = sum(l["line_total"] for l in lines) + sum(s["line_total"] for s in svcs)
        dlg = CancellationDialog(
            base_amount=base,
            arrival_date_iso=self.arrival_date_edit.date().toString("yyyy-MM-dd"),
            tiers=self._settings.get("cancellation_tiers", []),
            current_charge=self._cancellation_charge,
            current_note=self._cancellation_note,
            parent=self,
        )
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._cancellation_charge, self._cancellation_note = dlg.get_result()
            self._update_cancellation_display()
            self._mark_dirty()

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

        if self._bill_id is None and self.room_table.rowCount() == 1:
            ci_edit = self.room_table.cellWidget(0, 2)
            co_edit = self.room_table.cellWidget(0, 3)
            d_spin = self.room_table.cellWidget(0, 4)
            if isinstance(ci_edit, QtWidgets.QDateTimeEdit) and isinstance(co_edit, QtWidgets.QDateTimeEdit):
                ci_qdt = self._default_checkin_qdt()
                co_qdt = self._default_checkout_qdt()
                self._loading = True
                try:
                    ci_edit.setDateTime(ci_qdt)
                    co_edit.setDateTime(co_qdt)
                    if isinstance(d_spin, QtWidgets.QDoubleSpinBox):
                        days = calculate_stay_days(
                            ci_qdt.toString("yyyy-MM-dd HH:mm"),
                            co_qdt.toString("yyyy-MM-dd HH:mm"),
                        )
                        d_spin.setValue(float(days))
                    self._auto_update_bed_amount(0)
                finally:
                    self._loading = False
                if self._seasonal_tariffs:
                    self._on_split_all_rooms_by_seasons(quiet=True)
                self._recalculate_all()
        self._mark_dirty()

    def _on_apply_bill_dates_to_all(self) -> None:
        ci_qdt = self._default_checkin_qdt()
        co_qdt = self._default_checkout_qdt()
        self._loading = True
        try:
            for r in range(self.room_table.rowCount()):
                ci_edit = self.room_table.cellWidget(r, 2)
                co_edit = self.room_table.cellWidget(r, 3)
                if isinstance(ci_edit, QtWidgets.QDateTimeEdit) and isinstance(co_edit, QtWidgets.QDateTimeEdit):
                    ci_edit.setDateTime(ci_qdt)
                    co_edit.setDateTime(co_qdt)
                    days = calculate_stay_days(
                        ci_qdt.toString("yyyy-MM-dd HH:mm"),
                        co_qdt.toString("yyyy-MM-dd HH:mm"),
                    )
                    d_spin = self.room_table.cellWidget(r, 4)
                    if isinstance(d_spin, QtWidgets.QDoubleSpinBox):
                        d_spin.setValue(float(days))
                    self._auto_update_bed_amount(r)
        finally:
            self._loading = False
        if self._seasonal_tariffs:
            self._on_split_all_rooms_by_seasons(quiet=True)
        self._recalculate_all()
        self._mark_dirty()

    def _on_split_all_rooms_by_seasons(self, quiet: bool = False) -> None:
        lines = self._collect_room_lines()
        if not lines or not self._seasonal_tariffs:
            return
        new_lines: list[dict[str, Any]] = []
        did_split = False
        ci_time_def = str(self._settings.get("default_checkin_time", "12:00 PM"))
        for line in lines:
            rt_name = line["room_type"]
            match = next((rt for rt in self._room_types if rt["name"] == rt_name), None)
            base_rate = float(match.get("default_rate", line["rate"])) if match else float(line["rate"])
            segs = split_stay_by_seasons(
                room_type=rt_name,
                hsn_code=line["hsn_code"],
                checkin_datetime=line["checkin_datetime"],
                checkout_datetime=line["checkout_datetime"],
                seasonal_tariffs=self._seasonal_tariffs,
                default_rate=base_rate,
                default_checkin_time=ci_time_def,
            )
            if len(segs) > 1:
                did_split = True
                for seg_idx, seg in enumerate(segs):
                    seg_copy = dict(line)
                    seg_copy.update(seg)
                    if seg_idx > 0:
                        seg_copy["extra_bed_qty"] = 0
                        seg_copy["extra_bed_amount"] = 0.0
                    else:
                        bed_rate = float(self._settings.get("extra_bed_rate", 0.0))
                        per_night = bool(self._settings.get("extra_bed_per_night", 1))
                        if bed_rate > 0 and seg_copy.get("extra_bed_qty", 0) > 0:
                            seg_copy["extra_bed_amount"] = calculate_extra_bed_amount(
                                seg_copy["extra_bed_qty"], seg["days"], bed_rate, per_night=per_night
                            )
                    new_lines.append(seg_copy)
            else:
                if len(segs) == 1 and any(
                    str(t.get("room_type", "")).strip().lower() in (rt_name.strip().lower(), "", "*")
                    for t in self._seasonal_tariffs
                ):
                    line_copy = dict(line)
                    line_copy["rate"] = segs[0]["rate"]
                    new_lines.append(line_copy)
                else:
                    new_lines.append(line)

        if did_split or not quiet:
            self._loading = True
            try:
                self.room_table.setRowCount(0)
                for l in new_lines:
                    self._add_room_row(line_data=l, mark_dirty=False)
            finally:
                self._loading = False
            self._recalculate_all()
            if did_split:
                self._mark_dirty()

    def _on_add_multiple_rooms(self) -> None:
        count = self.multi_room_spin.value()
        lines = self._collect_room_lines()
        template = dict(lines[-1]) if lines else None
        for _ in range(count):
            self._add_room_row(line_data=template, mark_dirty=True)

    def _on_duplicate_room_row(self) -> None:
        sel = self.room_table.currentRow()
        lines = self._collect_room_lines()
        if not lines:
            self._add_room_row(mark_dirty=True)
            return
        idx = sel if 0 <= sel < len(lines) else len(lines) - 1
        self._add_room_row(line_data=dict(lines[idx]), mark_dirty=True)

    def _on_gst_toggled(self) -> None:
        self._recalculate_all()
        self._mark_dirty()

    def _on_discount_changed(self) -> None:
        self.discount_val_spin.setEnabled(self.discount_type_combo.currentIndex() > 0)
        if not self._loading:
            self._recalculate_all()
            self._mark_dirty()

    def _on_round_off_toggled(self) -> None:
        if not self._loading:
            self._recalculate_all()
            self._mark_dirty()

    def _slab_rates_for_tariff(self, rate: float) -> tuple[float, float] | None:
        if not self._settings.get("use_tariff_slabs"):
            return None
        return lookup_gst_slab_rate(rate, self._settings.get("gst_slabs", []))

    def _add_room_row(self, line_data: dict[str, Any] | None = None, mark_dirty: bool = True) -> None:
        row = self.room_table.rowCount()
        self.room_table.insertRow(row)
        self.room_table.setRowHeight(row, 38)

        default_rt = self._room_types[0] if self._room_types else {
            "name": "",
            "default_rate": 0.0,
            "hsn_code": self._settings.get("hsn_code", "9963") or "9963",
        }

        room_combo = NoWheelComboBox(self)
        room_combo.setEditable(True)
        sel_name = str(line_data.get("room_type", "")) if line_data else str(default_rt["name"])
        self._populate_room_type_combo(room_combo, sel_name)

        hsn_val = (
            str(line_data.get("hsn_code", ""))
            if line_data
            else str(default_rt.get("hsn_code", self._settings.get("hsn_code", "9963") or "9963"))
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
        default_rt_rate = float(default_rt.get("default_rate", 0.0))
        ci_iso = ci_edit.date().toString("yyyy-MM-dd")
        seasonal_default = (
            lookup_seasonal_rate(sel_name, ci_iso, self._seasonal_tariffs, default_rt_rate)
            if self._seasonal_tariffs
            else default_rt_rate
        )
        rate_val = (
            float(line_data["rate"])
            if line_data and line_data.get("rate") is not None
            else seasonal_default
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
        bed_amt_spin.setProperty("manual_override", False)
        if line_data and line_data.get("extra_bed_amount") is not None:
            bed_amt_spin.setValue(float(line_data["extra_bed_amount"]))
            if float(line_data["extra_bed_amount"]) > 0:
                bed_amt_spin.setProperty("manual_override", True)

        cgst_spin = NoWheelDoubleSpinBox(self)
        cgst_spin.setRange(0.0, 50.0)
        cgst_spin.setDecimals(2)
        cgst_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        cgst_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        sgst_spin = NoWheelDoubleSpinBox(self)
        sgst_spin.setRange(0.0, 50.0)
        sgst_spin.setDecimals(2)
        sgst_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        sgst_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        if line_data and "cgst_rate" in line_data:
            cgst_spin.setValue(float(line_data["cgst_rate"]))
            sgst_spin.setValue(float(line_data.get("sgst_rate", line_data["cgst_rate"])))
        else:
            slab = self._slab_rates_for_tariff(rate_val)
            if slab:
                cgst_spin.setValue(slab[0])
                sgst_spin.setValue(slab[1])
            else:
                cgst_spin.setValue(self._cgst_rate)
                sgst_spin.setValue(self._sgst_rate)

        sgst_spin.installEventFilter(self._room_enter_filter)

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
        self.room_table.setCellWidget(row, 10, cgst_spin)
        self.room_table.setItem(row, 11, self._make_readonly_num_item())
        self.room_table.setCellWidget(row, 12, sgst_spin)
        self.room_table.setItem(row, 13, self._make_readonly_num_item())
        self.room_table.setItem(row, 14, self._make_readonly_num_item(bold=True))
        self.room_table.setCellWidget(row, 15, rm_btn)

        room_combo.currentTextChanged.connect(lambda _txt, w=room_combo: self._on_room_type_changed(w))
        hsn_edit.textChanged.connect(lambda _txt: self._mark_dirty())
        ci_edit.dateTimeChanged.connect(lambda _dt, w=ci_edit: self._on_room_dt_changed(w))
        co_edit.dateTimeChanged.connect(lambda _dt, w=co_edit: self._on_room_dt_changed(w))
        days_spin.valueChanged.connect(lambda _v, w=days_spin: self._on_days_changed(w))
        rate_spin.valueChanged.connect(lambda _v, w=rate_spin: self._on_rate_changed(w))
        bed_qty_spin.valueChanged.connect(lambda _v, w=bed_qty_spin: self._on_bed_qty_changed(w))
        bed_amt_spin.valueChanged.connect(lambda _v, w=bed_amt_spin: self._on_bed_amt_changed(w))
        cgst_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        sgst_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        rm_btn.clicked.connect(lambda _checked=False, w=rm_btn: self._remove_room_row_by_widget(w))

        self._recalculate_all()
        if mark_dirty:
            self._mark_dirty()

    def _make_readonly_num_item(self, bold: bool = False) -> QtWidgets.QTableWidgetItem:
        item = QtWidgets.QTableWidgetItem("0.00")
        item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
        item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        if bold:
            item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))
        return item

    def _find_row_for_widget(self, table: QtWidgets.QTableWidget, widget: QtWidgets.QWidget, col: int) -> int:
        for r in range(table.rowCount()):
            if table.cellWidget(r, col) is widget:
                return r
        return -1

    def _auto_update_bed_amount(self, row: int) -> None:
        qty_spin = self.room_table.cellWidget(row, 7)
        amt_spin = self.room_table.cellWidget(row, 8)
        days_spin = self.room_table.cellWidget(row, 4)
        if not (
            isinstance(qty_spin, QtWidgets.QSpinBox)
            and isinstance(amt_spin, QtWidgets.QDoubleSpinBox)
            and isinstance(days_spin, QtWidgets.QDoubleSpinBox)
        ):
            return
        if amt_spin.property("manual_override"):
            return
        bed_rate = float(self._settings.get("extra_bed_rate", 0.0))
        per_night = bool(self._settings.get("extra_bed_per_night", 1))
        if qty_spin.value() == 0:
            calc = 0.0
        elif bed_rate > 0:
            calc = calculate_extra_bed_amount(
                qty_spin.value(), days_spin.value(), bed_rate, per_night=per_night
            )
        else:
            return
        amt_spin.blockSignals(True)
        amt_spin.setValue(calc)
        amt_spin.blockSignals(False)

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
            ci_edit = self.room_table.cellWidget(row, 2)
            if isinstance(hsn_edit, QtWidgets.QLineEdit):
                hsn_edit.setText(match.get("hsn_code", "9963") or "9963")
            if isinstance(rate_spin, QtWidgets.QDoubleSpinBox):
                base_r = float(match.get("default_rate", 0.0))
                if self._seasonal_tariffs and isinstance(ci_edit, QtWidgets.QDateTimeEdit):
                    base_r = lookup_seasonal_rate(
                        name, ci_edit.date().toString("yyyy-MM-dd"), self._seasonal_tariffs, base_r
                    )
                rate_spin.setValue(base_r)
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
            self._auto_update_bed_amount(row)
            if self._seasonal_tariffs:
                self._on_split_all_rooms_by_seasons(quiet=True)
        self._recalculate_all()
        self._mark_dirty()

    def _on_days_changed(self, days_spin: QtWidgets.QDoubleSpinBox) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, days_spin, 4)
        if row >= 0:
            self._auto_update_bed_amount(row)
        self._recalculate_all()
        self._mark_dirty()

    def _on_rate_changed(self, rate_spin: QtWidgets.QDoubleSpinBox) -> None:
        if self._loading:
            return
        row = self._find_row_for_widget(self.room_table, rate_spin, 5)
        if row >= 0:
            slab = self._slab_rates_for_tariff(rate_spin.value())
            if slab:
                cg_w = self.room_table.cellWidget(row, 10)
                sg_w = self.room_table.cellWidget(row, 12)
                if isinstance(cg_w, QtWidgets.QDoubleSpinBox) and isinstance(sg_w, QtWidgets.QDoubleSpinBox):
                    cg_w.blockSignals(True)
                    sg_w.blockSignals(True)
                    cg_w.setValue(slab[0])
                    sg_w.setValue(slab[1])
                    cg_w.blockSignals(False)
                    sg_w.blockSignals(False)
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
        if row >= 0:
            amt_spin = self.room_table.cellWidget(row, 8)
            if isinstance(amt_spin, QtWidgets.QDoubleSpinBox):
                if qty_spin.value() == 0:
                    amt_spin.setProperty("manual_override", False)
                    amt_spin.blockSignals(True)
                    amt_spin.setValue(0.0)
                    amt_spin.blockSignals(False)
                else:
                    amt_spin.setProperty("manual_override", False)
                    self._auto_update_bed_amount(row)
        self._recalculate_all()
        self._mark_dirty()

    def _on_bed_amt_changed(self, amt_spin: QtWidgets.QDoubleSpinBox) -> None:
        if self._loading:
            return
        amt_spin.setProperty("manual_override", True)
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
        row = self._find_row_for_widget(self.room_table, btn, 15)
        if row >= 0:
            self.room_table.removeRow(row)
            self._recalculate_all()
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Additional Services Table Management
    # ------------------------------------------------------------------
    def _add_service_row(self, svc_data: dict[str, Any] | None = None, mark_dirty: bool = True) -> None:
        row = self.service_table.rowCount()
        self.service_table.insertRow(row)
        self.service_table.setRowHeight(row, 36)

        desc_edit = QtWidgets.QLineEdit(str(svc_data.get("description", "")) if svc_data else "", self)
        desc_edit.setPlaceholderText("e.g. Airport Pickup / Extra Dinner")

        hsn_edit = QtWidgets.QLineEdit(
            str(svc_data.get("hsn_code", self._settings.get("hsn_code", "9963") or "9963"))
            if svc_data
            else str(self._settings.get("hsn_code", "9963") or "9963"),
            self,
        )
        hsn_edit.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        qty_spin = NoWheelDoubleSpinBox(self)
        qty_spin.setRange(0.1, 9999.0)
        qty_spin.setDecimals(1)
        qty_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        qty_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        qty_spin.setValue(float(svc_data.get("qty", 1.0)) if svc_data else 1.0)

        rate_spin = NoWheelDoubleSpinBox(self)
        rate_spin.setRange(0.0, 9_999_999.99)
        rate_spin.setDecimals(2)
        rate_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        rate_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        rate_spin.setValue(float(svc_data.get("rate", 0.0)) if svc_data else 0.0)

        gst_spin = NoWheelDoubleSpinBox(self)
        gst_spin.setRange(0.0, 50.0)
        gst_spin.setDecimals(2)
        gst_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        gst_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        default_gst = self._cgst_rate + self._sgst_rate
        gst_spin.setValue(float(svc_data.get("gst_rate", default_gst)) if svc_data else default_gst)
        gst_spin.installEventFilter(self._svc_enter_filter)

        rm_btn = QtWidgets.QPushButton("✕", self)
        rm_btn.setProperty("variant", "danger")
        rm_btn.setFixedWidth(34)

        self.service_table.setCellWidget(row, 0, desc_edit)
        self.service_table.setCellWidget(row, 1, hsn_edit)
        self.service_table.setCellWidget(row, 2, qty_spin)
        self.service_table.setCellWidget(row, 3, rate_spin)
        self.service_table.setItem(row, 4, self._make_readonly_num_item())
        self.service_table.setCellWidget(row, 5, gst_spin)
        self.service_table.setItem(row, 6, self._make_readonly_num_item())
        self.service_table.setItem(row, 7, self._make_readonly_num_item())
        self.service_table.setItem(row, 8, self._make_readonly_num_item(bold=True))
        self.service_table.setCellWidget(row, 9, rm_btn)

        desc_edit.textChanged.connect(lambda _t: self._mark_dirty())
        hsn_edit.textChanged.connect(lambda _t: self._mark_dirty())
        qty_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        rate_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        gst_spin.valueChanged.connect(lambda _v: self._on_room_numeric_changed())
        rm_btn.clicked.connect(lambda _c=False, w=rm_btn: self._remove_service_row_by_widget(w))

        self._recalculate_all()
        if mark_dirty:
            self._mark_dirty()

    def _remove_service_row_by_widget(self, btn: QtWidgets.QPushButton) -> None:
        row = self._find_row_for_widget(self.service_table, btn, 9)
        if row >= 0:
            self.service_table.removeRow(row)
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
        amt_spin.setProperty("is_advance", 1 if (pay_data and pay_data.get("is_advance")) else 0)

        ref_edit = QtWidgets.QLineEdit(str(pay_data.get("reference", "")) if pay_data else "", self)
        ref_edit.setPlaceholderText("UTR / Ref / Advance")

        rcpt_btn = QtWidgets.QPushButton("Receipt PDF", self)
        rcpt_btn.setToolTip("Preview single-payment Receipt PDF")

        rm_btn = QtWidgets.QPushButton("✕", self)
        rm_btn.setProperty("variant", "danger")
        rm_btn.setFixedWidth(34)

        self.payment_table.setCellWidget(row, 0, date_edit)
        self.payment_table.setCellWidget(row, 1, type_combo)
        self.payment_table.setCellWidget(row, 2, amt_spin)
        self.payment_table.setCellWidget(row, 3, ref_edit)
        self.payment_table.setCellWidget(row, 4, rcpt_btn)
        self.payment_table.setCellWidget(row, 5, rm_btn)

        date_edit.dateChanged.connect(lambda _d: self._mark_dirty())
        type_combo.currentTextChanged.connect(lambda _t: self._mark_dirty())
        amt_spin.valueChanged.connect(lambda _v: self._on_payment_changed())
        ref_edit.textChanged.connect(lambda _t: self._mark_dirty())
        rcpt_btn.clicked.connect(lambda _c=False, w=rcpt_btn: self._preview_single_payment_receipt(w))
        rm_btn.clicked.connect(lambda _checked=False, w=rm_btn: self._remove_payment_row_by_widget(w))

        self._sync_payment_empty_state()
        self._recalculate_all()
        if mark_dirty:
            self._mark_dirty()

    def _on_advance_fields_edited(self) -> None:
        if self._loading:
            return
        self._sync_advance_payment_row()

    def _sync_advance_payment_row(self) -> None:
        adv_amt = self.advance_amount_spin.value()
        adv_date = self.advance_date_edit.date().toString("yyyy-MM-dd")
        adv_mode = self.advance_mode_combo.currentText()
        adv_ref = self.advance_ref_edit.text().strip()

        adv_row_idx = -1
        for r in range(self.payment_table.rowCount()):
            w = self.payment_table.cellWidget(r, 2)
            if isinstance(w, QtWidgets.QDoubleSpinBox) and w.property("is_advance"):
                adv_row_idx = r
                break

        if adv_amt <= 0.0001:
            if adv_row_idx >= 0:
                self.payment_table.removeRow(adv_row_idx)
                self._sync_payment_empty_state()
                self._recalculate_all()
                self._mark_dirty()
            return

        if adv_row_idx < 0:
            self._add_payment_row(
                pay_data={
                    "payment_date": adv_date,
                    "payment_type": adv_mode,
                    "amount": adv_amt,
                    "reference": adv_ref,
                    "is_advance": 1,
                },
                mark_dirty=True,
            )
            return

        self._loading = True
        try:
            dw = self.payment_table.cellWidget(adv_row_idx, 0)
            tw = self.payment_table.cellWidget(adv_row_idx, 1)
            aw = self.payment_table.cellWidget(adv_row_idx, 2)
            rw = self.payment_table.cellWidget(adv_row_idx, 3)
            if isinstance(dw, QtWidgets.QDateEdit):
                d = parse_iso_date(adv_date)
                dw.setDate(QtCore.QDate(d.year, d.month, d.day))
            if isinstance(tw, QtWidgets.QComboBox):
                tw.setCurrentText(adv_mode)
            if isinstance(aw, QtWidgets.QDoubleSpinBox):
                aw.setValue(adv_amt)
            if isinstance(rw, QtWidgets.QLineEdit):
                rw.setText(adv_ref)
        finally:
            self._loading = False
        self._sync_payment_empty_state()
        self._recalculate_all()
        self._mark_dirty()

    def _remove_payment_row_by_widget(self, btn: QtWidgets.QPushButton) -> None:
        row = self._find_row_for_widget(self.payment_table, btn, 5)
        if row >= 0:
            aw = self.payment_table.cellWidget(row, 2)
            is_adv = isinstance(aw, QtWidgets.QDoubleSpinBox) and aw.property("is_advance")
            self.payment_table.removeRow(row)
            if is_adv:
                self._loading = True
                self.advance_amount_spin.setValue(0.0)
                self._loading = False
            self._sync_payment_empty_state()
            self._recalculate_all()
            self._mark_dirty()

    def _preview_single_payment_receipt(self, btn: QtWidgets.QPushButton) -> None:
        row = self._find_row_for_widget(self.payment_table, btn, 4)
        if row < 0:
            return
        payload = self.build_bill_payload()
        payments = payload.get("payments", [])
        if row >= len(payments):
            return
        with tempfile.NamedTemporaryFile(suffix=".pdf", prefix="hb_receipt_", delete=False) as tmp:
            tmp_pdf = Path(tmp.name)
        generate_payment_receipt_pdf(payload, payments[row], row + 1, self.db.get_settings(), tmp_pdf)
        inv = payload.get("invoice_no") or "DRAFT"
        dlg = PdfPreviewDialog(tmp_pdf, f"{inv}_Receipt_{row + 1}.pdf", parent=self, cleanup_temp=True)
        dlg.exec()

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
        bed_rate = float(self._settings.get("extra_bed_rate", 0.0))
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
            cg_spin = self.room_table.cellWidget(r, 10)
            sg_spin = self.room_table.cellWidget(r, 12)

            days = days_spin.value() if isinstance(days_spin, QtWidgets.QDoubleSpinBox) else 1.0
            rate = rate_spin.value() if isinstance(rate_spin, QtWidgets.QDoubleSpinBox) else 0.0
            bed_qty = bed_qty_spin.value() if isinstance(bed_qty_spin, QtWidgets.QSpinBox) else 0
            bed_amt = bed_amt_spin.value() if isinstance(bed_amt_spin, QtWidgets.QDoubleSpinBox) else 0.0
            cg_r = cg_spin.value() if isinstance(cg_spin, QtWidgets.QDoubleSpinBox) else self._cgst_rate
            sg_r = sg_spin.value() if isinstance(sg_spin, QtWidgets.QDoubleSpinBox) else self._sgst_rate

            calc = calculate_room_line(
                days=days,
                rate=rate,
                extra_bed_amount=bed_amt,
                gst_enabled=gst_on,
                cgst_rate=cg_r,
                sgst_rate=sg_r,
            )

            lines.append(
                {
                    "room_type": room_combo.currentText().strip() if isinstance(room_combo, QtWidgets.QComboBox) else "",
                    "hsn_code": (hsn_edit.text().strip() if isinstance(hsn_edit, QtWidgets.QLineEdit) else "9963") or "9963",
                    "checkin_datetime": ci_edit.dateTime().toString("yyyy-MM-dd HH:mm") if isinstance(ci_edit, QtWidgets.QDateTimeEdit) else "",
                    "checkout_datetime": co_edit.dateTime().toString("yyyy-MM-dd HH:mm") if isinstance(co_edit, QtWidgets.QDateTimeEdit) else "",
                    "days": days,
                    "rate": rate,
                    "extra_bed_qty": bed_qty,
                    "extra_bed_rate": bed_rate,
                    "extra_bed_amount": bed_amt,
                    "cgst_rate": cg_r,
                    "sgst_rate": sg_r,
                    **calc,
                }
            )
        return lines

    def _collect_service_lines(self) -> list[dict[str, Any]]:
        gst_on = self.gst_enabled_chk.isChecked()
        services: list[dict[str, Any]] = []
        for r in range(self.service_table.rowCount()):
            desc_w = self.service_table.cellWidget(r, 0)
            hsn_w = self.service_table.cellWidget(r, 1)
            qty_w = self.service_table.cellWidget(r, 2)
            rate_w = self.service_table.cellWidget(r, 3)
            gst_w = self.service_table.cellWidget(r, 5)

            qty = qty_w.value() if isinstance(qty_w, QtWidgets.QDoubleSpinBox) else 1.0
            rate = rate_w.value() if isinstance(rate_w, QtWidgets.QDoubleSpinBox) else 0.0
            gst_r = gst_w.value() if isinstance(gst_w, QtWidgets.QDoubleSpinBox) else (self._cgst_rate + self._sgst_rate)
            sc = calculate_service_line(qty=qty, rate=rate, gst_enabled=gst_on, gst_rate=gst_r)
            services.append(
                {
                    "description": desc_w.text().strip() if isinstance(desc_w, QtWidgets.QLineEdit) else "",
                    "hsn_code": (hsn_w.text().strip() if isinstance(hsn_w, QtWidgets.QLineEdit) else "9963") or "9963",
                    "qty": qty,
                    "rate": rate,
                    "gst_rate": gst_r,
                    **sc,
                }
            )
        return services

    def _collect_payments(self) -> list[dict[str, Any]]:
        payments: list[dict[str, Any]] = []
        for r in range(self.payment_table.rowCount()):
            date_edit = self.payment_table.cellWidget(r, 0)
            type_combo = self.payment_table.cellWidget(r, 1)
            amt_spin = self.payment_table.cellWidget(r, 2)
            ref_edit = self.payment_table.cellWidget(r, 3)
            payments.append(
                {
                    "payment_date": date_edit.date().toString("yyyy-MM-dd") if isinstance(date_edit, QtWidgets.QDateEdit) else date.today().strftime("%Y-%m-%d"),
                    "payment_type": type_combo.currentText() if isinstance(type_combo, QtWidgets.QComboBox) else "Cash",
                    "reference": ref_edit.text().strip() if isinstance(ref_edit, QtWidgets.QLineEdit) else "",
                    "is_advance": 1 if (isinstance(amt_spin, QtWidgets.QDoubleSpinBox) and amt_spin.property("is_advance")) else 0,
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
                (11, "cgst_amount"),
                (13, "sgst_amount"),
                (14, "line_total"),
            ):
                item = self.room_table.item(r, col)
                if item:
                    item.setText(format_inr(line[key]))

        services = self._collect_service_lines()
        for r, svc in enumerate(services):
            for col, key in ((4, "amount"), (6, "cgst_amount"), (7, "sgst_amount"), (8, "line_total")):
                item = self.service_table.item(r, col)
                if item:
                    item.setText(format_inr(svc[key]))

        payments = self._collect_payments()
        d_type = str(self.discount_type_combo.currentData() or "none")
        d_val = self.discount_val_spin.value()
        ro_on = self.round_off_chk.isChecked()

        totals = calculate_bill_totals(
            lines,
            payments,
            service_lines=services,
            discount_type=d_type,
            discount_value=d_val,
            round_off_enabled=ro_on,
        )

        self.subtotal_lbl.setText(f"₹ {format_inr(totals['subtotal_before_discount'])}")
        self.discount_amt_lbl.setText(
            f"- ₹ {format_inr(totals['discount_amount'])}" if totals["discount_amount"] > 0 else "₹ 0.00"
        )
        self.total_before_tax_lbl.setText(f"₹ {format_inr(totals['total_before_tax'])}")
        self.total_cgst_lbl.setText(f"₹ {format_inr(totals['total_cgst'])}")
        self.total_sgst_lbl.setText(f"₹ {format_inr(totals['total_sgst'])}")
        self.gst_amount_lbl.setText(f"₹ {format_inr(totals['gst_amount'])}")
        ro_val = totals["round_off"]
        if abs(ro_val) < 0.0001:
            self.round_off_lbl.setText("₹ 0.00")
        else:
            sign = "+" if ro_val >= 0 else "-"
            self.round_off_lbl.setText(f"{sign} ₹ {format_inr(abs(ro_val))}")
        self.grand_total_lbl.setText(f"₹ {format_inr(totals['grand_total'])}")
        self.amount_words_lbl.setText(amount_in_words_indian(totals["grand_total"]))

        self.total_paid_lbl.setText(f"₹ {format_inr(totals['total_paid'])}")
        bal = totals["balance_due"]
        self.balance_due_lbl.setText(f"₹ {format_inr(bal)}")
        if bal > 0.009:
            self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #B91C1C; font-size: 14px;")
        else:
            self.balance_due_lbl.setStyleSheet("font-weight: 700; color: #047857; font-size: 14px;")

    def build_bill_payload(self) -> dict[str, Any]:
        lines = self._collect_room_lines()
        services = [s for s in self._collect_service_lines() if s["description"] or s["rate"] > 0]
        payments = self._collect_payments()
        d_type = str(self.discount_type_combo.currentData() or "none")
        d_val = self.discount_val_spin.value()
        ro_on = self.round_off_chk.isChecked()

        totals = calculate_bill_totals(
            lines,
            payments,
            service_lines=services,
            discount_type=d_type,
            discount_value=d_val,
            round_off_enabled=ro_on,
        )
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
            "guest_address": self.guest_address_edit.text().strip(),
            "guest_state": self.guest_state_edit.text().strip(),
            "booker_contact": self.booker_contact_edit.text().strip(),
            "booker_email": self.booker_email_edit.text().strip(),
            "booking_source": self.booking_source_edit.text().strip(),
            "advance_note": self.advance_note_edit.text().strip(),
            "arrival_date": self.arrival_date_edit.date().toString("yyyy-MM-dd"),
            "departure_date": self.departure_date_edit.date().toString("yyyy-MM-dd"),
            "total_persons": self.persons_spin.value(),
            "meal_plan": self.meal_plan_combo.currentText().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
            "gst_enabled": 1 if self.gst_enabled_chk.isChecked() else 0,
            "cgst_rate": self._cgst_rate,
            "sgst_rate": self._sgst_rate,
            "discount_type": d_type,
            "discount_value": d_val,
            "round_off_enabled": ro_on,
            "cancellation_charge": self._cancellation_charge,
            "cancellation_note": self._cancellation_note,
            "room_lines": lines,
            "service_lines": services,
            "payments": payments,
            **totals,
        }

    # ------------------------------------------------------------------
    # Save / Save & New / Preview / PDF / Print / WhatsApp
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
        if payload.get("status") == "Cancelled" and self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can save or set a bill to Cancelled.")
            return None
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
            saved_id = self.db.save_bill(payload, bill_id=self._bill_id, actor_role=self._actor_role)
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

    def save_and_new(self) -> None:
        if self.save_bill() is not None:
            self.load_new_bill()
            self.guest_name_edit.setFocus()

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

    def share_via_whatsapp(self) -> None:
        payload = self.build_bill_payload()
        if not payload["guest_name"]:
            show_error(self, "Missing Guest", "Enter Guest Name before sharing.")
            return
        vouchers_dir = get_app_data_dir() / "shared_vouchers"
        vouchers_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = vouchers_dir / self._suggested_pdf_name()
        generate_booking_voucher_pdf(payload, self.db.get_settings(), pdf_path)

        hotel = self._settings.get("hotel_name") or "our hotel"
        msg = (
            f"Hello {payload['guest_name']},\n"
            f"Please find your Booking Voucher ({payload['invoice_no']}) from {hotel}.\n"
            f"Check-In: {format_display_date(payload['arrival_date'])} | "
            f"Check-Out: {format_display_date(payload['departure_date'])}\n"
            f"Grand Total: ₹ {format_inr(payload['grand_total'])}\n"
            f"Balance Due: ₹ {format_inr(payload['balance_due'])}"
        )
        url = build_whatsapp_url(payload.get("guest_contact", ""), msg)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        reveal_in_file_manager(pdf_path)

    def send_payment_reminder(self) -> None:
        payload = self.build_bill_payload()
        if not payload["guest_name"]:
            show_error(self, "Missing Guest", "Enter Guest Name before sending reminder.")
            return
        hotel = self._settings.get("hotel_name") or "our hotel"
        bal = float(payload.get("balance_due", 0.0))
        upi_id = str(self._settings.get("upi_id", "")).strip()
        upi_note = f"\nUPI ID: {upi_id}" if upi_id else ""
        msg = (
            f"Dear {payload['guest_name']},\n"
            f"Friendly payment reminder from {hotel} for Invoice {payload['invoice_no']}.\n"
            f"Total Amount: ₹ {format_inr(payload['grand_total'])}\n"
            f"Paid: ₹ {format_inr(payload['total_paid'])}\n"
            f"Balance Due: ₹ {format_inr(bal)}{upi_note}\n"
            f"Thank you!"
        )
        url = build_whatsapp_url(payload.get("guest_contact", ""), msg)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
