"""Hotel setup, tax/invoice config, room types, meal plans, terms, and backup management."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database, InvalidBackupError, hash_pin
from app.ui.widgets import (
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    SectionCard,
    confirm_action,
    show_error,
    show_info,
)
from app.utils import format_invoice_number, get_financial_year_label, parse_time_12h


class SettingsPage(QtWidgets.QWidget):
    """Settings screen for hotel configuration and database backups."""

    settings_saved = QtCore.Signal()
    database_restored = QtCore.Signal()

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._logo_data: bytes | None = None
        self._logo_filename: str = ""
        self._signature_data: bytes | None = None
        self._signature_filename: str = ""
        self._actor_role: str = "Owner"
        self._has_owner_pin = False
        self._has_staff_pin = False
        self._build_ui()
        self.refresh()

    def set_actor_role(self, role: str) -> None:
        self._actor_role = role or "Owner"
        is_owner = self._actor_role == "Owner"
        for w in (self.save_btn, self.wizard_btn, self.sample_btn, self.import_btn, self.import_profile_btn):
            w.setEnabled(is_owner)

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Sticky Top Header Bar
        top_bar = QtWidgets.QFrame(self)
        top_bar.setObjectName("TopBar")
        top_layout = QtWidgets.QHBoxLayout(top_bar)
        top_layout.setContentsMargins(24, 14, 24, 14)

        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Settings & Hotel Setup", self)
        title.setProperty("pageTitle", True)
        subtitle = QtWidgets.QLabel(
            "Configure hotel profile, GST & invoice numbering, room types, meal plans, terms, and backups.",
            self,
        )
        subtitle.setProperty("pageSubtitle", True)
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        top_layout.addLayout(title_box)
        top_layout.addStretch(1)

        self.wizard_btn = QtWidgets.QPushButton("Setup Wizard...", self)
        self.wizard_btn.clicked.connect(self._on_open_wizard)
        self.sample_btn = QtWidgets.QPushButton("Load Sample Data", self)
        self.sample_btn.clicked.connect(self._on_load_sample_data)

        self.save_btn = QtWidgets.QPushButton("Save Settings", self)
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setMinimumWidth(140)
        self.save_btn.clicked.connect(self._on_save)
        top_layout.addWidget(self.wizard_btn)
        top_layout.addWidget(self.sample_btn)
        top_layout.addWidget(self.save_btn)
        outer.addWidget(top_bar)

        # Scrollable Content
        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(content)
        layout.setContentsMargins(24, 18, 24, 24)
        layout.setSpacing(16)

        # 1. Hotel Profile & Logo
        profile_card = SectionCard("Hotel Profile & Branding", content)
        prof_split = QtWidgets.QHBoxLayout()
        prof_split.setSpacing(20)

        form_left = QtWidgets.QFormLayout()
        form_left.setSpacing(10)
        self.hotel_name_edit = QtWidgets.QLineEdit(self)
        self.hotel_name_edit.setPlaceholderText("e.g. Grand Heritage Hotel")
        self.address_edit = QtWidgets.QPlainTextEdit(self)
        self.address_edit.setPlaceholderText("Full hotel street address, city, state, PIN")
        self.address_edit.setMaximumHeight(68)
        self.phones_edit = QtWidgets.QLineEdit(self)
        self.phones_edit.setPlaceholderText("e.g. +91 98765 43210, 022-23456789")
        self.email_edit = QtWidgets.QLineEdit(self)
        self.email_edit.setPlaceholderText("reservations@hotel.com")
        self.website_edit = QtWidgets.QLineEdit(self)
        self.website_edit.setPlaceholderText("www.yourhotel.com")

        form_left.addRow("Hotel Name *", self.hotel_name_edit)
        form_left.addRow("Address", self.address_edit)
        form_left.addRow("Phone Numbers", self.phones_edit)
        form_left.addRow("Email", self.email_edit)
        form_left.addRow("Website", self.website_edit)

        logo_box = QtWidgets.QVBoxLayout()
        logo_box.setSpacing(8)
        logo_lbl = QtWidgets.QLabel("Hotel Logo (Shown on Booking Voucher)", self)
        logo_lbl.setProperty("fieldLabel", True)
        self.logo_preview = QtWidgets.QLabel("No Logo Uploaded", self)
        self.logo_preview.setFixedSize(210, 125)
        self.logo_preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setStyleSheet(
            "background: #F8FAFC; border: 1.5px dashed #CBD5E1; border-radius: 8px; color: #64748B;"
        )

        logo_btns = QtWidgets.QHBoxLayout()
        upload_logo_btn = QtWidgets.QPushButton("Upload Logo...", self)
        upload_logo_btn.clicked.connect(self._on_upload_logo)
        clear_logo_btn = QtWidgets.QPushButton("Remove", self)
        clear_logo_btn.setProperty("variant", "danger")
        clear_logo_btn.clicked.connect(self._on_clear_logo)
        logo_btns.addWidget(upload_logo_btn)
        logo_btns.addWidget(clear_logo_btn)

        logo_box.addWidget(logo_lbl)
        logo_box.addWidget(self.logo_preview)
        logo_box.addLayout(logo_btns)
        logo_box.addStretch(1)

        prof_split.addLayout(form_left, 2)
        prof_split.addLayout(logo_box, 1)
        profile_card.main_layout.addLayout(prof_split)
        layout.addWidget(profile_card)

        # 2. Tax, GST, Invoice Numbering & Check-in/Check-out Times
        tax_card = SectionCard("Tax, Invoice Numbering & Default Timings", content)
        tax_grid = QtWidgets.QGridLayout()
        tax_grid.setSpacing(12)

        self.gstin_edit = QtWidgets.QLineEdit(self)
        self.gstin_edit.setPlaceholderText("e.g. 27ABCDE1234F1Z5")
        self.hsn_edit = QtWidgets.QLineEdit(self)
        self.hsn_edit.setPlaceholderText("9963")

        self.gst_toggle = QtWidgets.QCheckBox("Enable GST Calculation on New Bills", self)
        self.gst_toggle.toggled.connect(self._on_gst_toggled)

        self.cgst_spin = NoWheelDoubleSpinBox(self)
        self.cgst_spin.setRange(0.0, 50.0)
        self.cgst_spin.setDecimals(2)
        self.cgst_spin.setSuffix(" %")

        self.sgst_spin = NoWheelDoubleSpinBox(self)
        self.sgst_spin.setRange(0.0, 50.0)
        self.sgst_spin.setDecimals(2)
        self.sgst_spin.setSuffix(" %")

        self.prefix_edit = QtWidgets.QLineEdit(self)
        self.prefix_edit.setPlaceholderText("037-")
        self.prefix_edit.textChanged.connect(self._update_invoice_preview)

        self.next_num_spin = NoWheelSpinBox(self)
        self.next_num_spin.setRange(1, 9_999_999)
        self.next_num_spin.valueChanged.connect(self._update_invoice_preview)

        self.padding_spin = NoWheelSpinBox(self)
        self.padding_spin.setRange(1, 10)
        self.padding_spin.valueChanged.connect(self._update_invoice_preview)

        self.invoice_preview_lbl = QtWidgets.QLabel("", self)
        self.invoice_preview_lbl.setProperty("badge", "info")
        self.invoice_preview_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed
        )

        self.checkin_time_edit = QtWidgets.QTimeEdit(self)
        self.checkin_time_edit.setDisplayFormat("hh:mm AP")
        self.checkout_time_edit = QtWidgets.QTimeEdit(self)
        self.checkout_time_edit.setDisplayFormat("hh:mm AP")

        self.extra_bed_rate_spin = NoWheelDoubleSpinBox(self)
        self.extra_bed_rate_spin.setRange(0.0, 999_999.99)
        self.extra_bed_rate_spin.setDecimals(2)
        self.extra_bed_rate_spin.setPrefix("₹ ")

        self.extra_bed_mode_combo = NoWheelComboBox(self)
        self.extra_bed_mode_combo.addItem("Per Night (Qty × Nights × Rate)", 1)
        self.extra_bed_mode_combo.addItem("Per Stay (Qty × Rate)", 0)

        self.round_off_chk = QtWidgets.QCheckBox("Auto Round-Off Grand Total to Nearest Rupee", self)
        self.fy_numbering_chk = QtWidgets.QCheckBox(
            "Financial-Year Invoice Numbering (prefix e.g. 2026-27/ and auto-reset every 1 April)",
            self,
        )
        self.fy_numbering_chk.toggled.connect(self._update_invoice_preview)

        tax_grid.addWidget(QtWidgets.QLabel("Hotel GSTIN"), 0, 0)
        tax_grid.addWidget(self.gstin_edit, 0, 1)
        tax_grid.addWidget(QtWidgets.QLabel("Default HSN / SAC"), 0, 2)
        tax_grid.addWidget(self.hsn_edit, 0, 3)

        tax_grid.addWidget(self.gst_toggle, 1, 0, 1, 2)
        tax_grid.addWidget(QtWidgets.QLabel("CGST Rate"), 1, 2)
        tax_grid.addWidget(self.cgst_spin, 1, 3)
        tax_grid.addWidget(QtWidgets.QLabel("SGST Rate"), 1, 4)
        tax_grid.addWidget(self.sgst_spin, 1, 5)

        tax_grid.addWidget(QtWidgets.QLabel("Invoice Prefix"), 2, 0)
        tax_grid.addWidget(self.prefix_edit, 2, 1)
        tax_grid.addWidget(QtWidgets.QLabel("Next Invoice Number"), 2, 2)
        tax_grid.addWidget(self.next_num_spin, 2, 3)
        tax_grid.addWidget(QtWidgets.QLabel("Digits Padding"), 2, 4)
        tax_grid.addWidget(self.padding_spin, 2, 5)

        tax_grid.addWidget(QtWidgets.QLabel("Next Invoice Preview"), 3, 0)
        tax_grid.addWidget(self.invoice_preview_lbl, 3, 1)
        tax_grid.addWidget(QtWidgets.QLabel("Default Check-In Time"), 3, 2)
        tax_grid.addWidget(self.checkin_time_edit, 3, 3)
        tax_grid.addWidget(QtWidgets.QLabel("Default Check-Out Time"), 3, 4)
        tax_grid.addWidget(self.checkout_time_edit, 3, 5)

        tax_grid.addWidget(QtWidgets.QLabel("Extra Bed Rate"), 4, 0)
        tax_grid.addWidget(self.extra_bed_rate_spin, 4, 1)
        tax_grid.addWidget(QtWidgets.QLabel("Extra Bed Basis"), 4, 2)
        tax_grid.addWidget(self.extra_bed_mode_combo, 4, 3, 1, 3)
        tax_grid.addWidget(self.round_off_chk, 5, 0, 1, 3)
        tax_grid.addWidget(self.fy_numbering_chk, 5, 3, 1, 3)

        tax_card.main_layout.addLayout(tax_grid)
        layout.addWidget(tax_card)

        # 2B. User-Configurable Tariff GST Slabs & Cancellation Tiers
        policies_row = QtWidgets.QHBoxLayout()
        policies_row.setSpacing(14)

        slabs_card = SectionCard("Tariff-Based GST Slabs (User-Configurable)", content)
        self.use_slabs_chk = QtWidgets.QCheckBox(
            "Auto-select room line GST % from nightly tariff slabs (verify rates with your CA)", self
        )
        slabs_card.main_layout.addWidget(self.use_slabs_chk)
        slab_bar = QtWidgets.QHBoxLayout()
        add_slab_btn = QtWidgets.QPushButton("+ Add Slab", self)
        add_slab_btn.clicked.connect(lambda: self._add_slab_row(0.0, 0.0, 0.0))
        del_slab_btn = QtWidgets.QPushButton("Remove", self)
        del_slab_btn.setProperty("variant", "danger")
        del_slab_btn.clicked.connect(self._remove_selected_slab)
        slab_bar.addWidget(add_slab_btn)
        slab_bar.addWidget(del_slab_btn)
        slab_bar.addStretch(1)
        slabs_card.main_layout.addLayout(slab_bar)

        self.slabs_table = QtWidgets.QTableWidget(0, 3, self)
        self.slabs_table.setHorizontalHeaderLabels(["Min Rate/Night (₹)", "Max Rate/Night (₹)", "Total GST %"])
        self.slabs_table.verticalHeader().setVisible(False)
        self.slabs_table.setMinimumHeight(125)
        self.slabs_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        slabs_card.main_layout.addWidget(self.slabs_table)

        cancel_card = SectionCard("Cancellation Policy Tiers", content)
        can_bar = QtWidgets.QHBoxLayout()
        add_tier_btn = QtWidgets.QPushButton("+ Add Tier", self)
        add_tier_btn.clicked.connect(lambda: self._add_tier_row(0, 0, 0.0, ""))
        del_tier_btn = QtWidgets.QPushButton("Remove", self)
        del_tier_btn.setProperty("variant", "danger")
        del_tier_btn.clicked.connect(self._remove_selected_tier)
        can_bar.addWidget(add_tier_btn)
        can_bar.addWidget(del_tier_btn)
        can_bar.addStretch(1)
        cancel_card.main_layout.addLayout(can_bar)

        self.tiers_table = QtWidgets.QTableWidget(0, 4, self)
        self.tiers_table.setHorizontalHeaderLabels(["Min Days", "Max Days", "Charge %", "Label"])
        self.tiers_table.verticalHeader().setVisible(False)
        self.tiers_table.setMinimumHeight(125)
        thdr = self.tiers_table.horizontalHeader()
        thdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        thdr.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
        cancel_card.main_layout.addWidget(self.tiers_table)

        policies_row.addWidget(slabs_card, 1)
        policies_row.addWidget(cancel_card, 1)
        layout.addLayout(policies_row)

        # 3. Room Types & Meal Plans Master (Side-by-side)
        masters_row = QtWidgets.QHBoxLayout()
        masters_row.setSpacing(14)

        room_card = SectionCard("Room Types Master", content)
        room_toolbar = QtWidgets.QHBoxLayout()
        add_room_btn = QtWidgets.QPushButton("+ Add Room Type", self)
        add_room_btn.clicked.connect(lambda: self._add_room_type_row("", 0.0, self.hsn_edit.text().strip() or "9963"))
        del_room_btn = QtWidgets.QPushButton("Remove Selected", self)
        del_room_btn.setProperty("variant", "danger")
        del_room_btn.clicked.connect(self._remove_selected_room_type)
        room_toolbar.addWidget(add_room_btn)
        room_toolbar.addWidget(del_room_btn)
        room_toolbar.addStretch(1)
        room_card.main_layout.addLayout(room_toolbar)

        self.room_types_table = QtWidgets.QTableWidget(0, 3, self)
        self.room_types_table.setHorizontalHeaderLabels(["Room Type Name", "Default Rate (₹)", "HSN / SAC"])
        self.room_types_table.verticalHeader().setVisible(False)
        self.room_types_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.room_types_table.setMinimumHeight(180)
        rhdr = self.room_types_table.horizontalHeader()
        rhdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        rhdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        rhdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        room_card.main_layout.addWidget(self.room_types_table)

        meal_card = SectionCard("Meal Plan Options", content)
        meal_toolbar = QtWidgets.QHBoxLayout()
        add_meal_btn = QtWidgets.QPushButton("+ Add Meal Plan", self)
        add_meal_btn.clicked.connect(lambda: self._add_meal_plan_row(""))
        del_meal_btn = QtWidgets.QPushButton("Remove Selected", self)
        del_meal_btn.setProperty("variant", "danger")
        del_meal_btn.clicked.connect(self._remove_selected_meal_plan)
        meal_toolbar.addWidget(add_meal_btn)
        meal_toolbar.addWidget(del_meal_btn)
        meal_toolbar.addStretch(1)
        meal_card.main_layout.addLayout(meal_toolbar)

        self.meal_plans_table = QtWidgets.QTableWidget(0, 1, self)
        self.meal_plans_table.setHorizontalHeaderLabels(["Meal Plan Option"])
        self.meal_plans_table.verticalHeader().setVisible(False)
        self.meal_plans_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.meal_plans_table.setMinimumHeight(180)
        self.meal_plans_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        meal_card.main_layout.addWidget(self.meal_plans_table)

        masters_row.addWidget(room_card, 3)
        masters_row.addWidget(meal_card, 2)
        layout.addLayout(masters_row)

        # 3B. Seasonal Tariffs (Optional Date-Range Rates)
        seasons_card = SectionCard("Seasonal Tariffs (Date-Range Room Rates)", content)
        seasons_bar = QtWidgets.QHBoxLayout()
        add_season_btn = QtWidgets.QPushButton("+ Add Season Rate", self)
        add_season_btn.clicked.connect(
            lambda: self._add_season_row(
                "Peak Season",
                self._first_room_type_name(),
                datetime.now().strftime("%Y-12-20"),
                datetime.now().strftime("%Y-12-31"),
                0.0,
            )
        )
        del_season_btn = QtWidgets.QPushButton("Remove Selected", self)
        del_season_btn.setProperty("variant", "danger")
        del_season_btn.clicked.connect(self._remove_selected_season)
        seasons_hint = QtWidgets.QLabel(
            "New room rows look up arrival date rates here; stays crossing seasons split automatically into separate lines.",
            self,
        )
        seasons_hint.setProperty("mutedLabel", True)
        seasons_bar.addWidget(add_season_btn)
        seasons_bar.addWidget(del_season_btn)
        seasons_bar.addWidget(seasons_hint, 1)
        seasons_card.main_layout.addLayout(seasons_bar)

        self.seasons_table = QtWidgets.QTableWidget(0, 5, self)
        self.seasons_table.setHorizontalHeaderLabels(
            ["Season Name", "Room Type (* = All)", "Start Date (YYYY-MM-DD)", "End Date (YYYY-MM-DD)", "Nightly Rate (₹)"]
        )
        self.seasons_table.verticalHeader().setVisible(False)
        self.seasons_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.seasons_table.setMinimumHeight(125)
        shdr = self.seasons_table.horizontalHeader()
        shdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        seasons_card.main_layout.addWidget(self.seasons_table)
        layout.addWidget(seasons_card)

        # 4. PDF Layout, Signature / Stamp, UPI QR & Footer
        pdf_card = SectionCard("PDF Voucher Layout, Signature, UPI QR & Footer", content)
        pdf_split = QtWidgets.QHBoxLayout()
        pdf_split.setSpacing(20)

        pdf_form = QtWidgets.QFormLayout()
        pdf_form.setSpacing(9)
        self.pdf_layout_combo = NoWheelComboBox(self)
        self.pdf_layout_combo.addItem("Classic Layout (Booking Voucher)", "classic")
        self.pdf_layout_combo.addItem("Modern Layout", "modern")

        self.footer_text_edit = QtWidgets.QPlainTextEdit(self)
        self.footer_text_edit.setPlaceholderText("e.g. E. & O.E.\nBank: HDFC Bank, A/c: 1234567890, IFSC: HDFC0001234")
        self.footer_text_edit.setMaximumHeight(64)

        self.upi_id_edit = QtWidgets.QLineEdit(self)
        self.upi_id_edit.setPlaceholderText("Optional UPI ID for balance QR (e.g. hotel@okicici)")
        self.upi_payee_edit = QtWidgets.QLineEdit(self)
        self.upi_payee_edit.setPlaceholderText("Payee Name (defaults to Hotel Name)")

        pdf_form.addRow("PDF Layout Mode", self.pdf_layout_combo)
        pdf_form.addRow("Footer / Bank Details", self.footer_text_edit)
        pdf_form.addRow("UPI ID (for QR)", self.upi_id_edit)
        pdf_form.addRow("UPI Payee Name", self.upi_payee_edit)

        sig_box = QtWidgets.QVBoxLayout()
        sig_box.setSpacing(8)
        sig_lbl = QtWidgets.QLabel("Manager Signature / Stamp (Optional)", self)
        sig_lbl.setProperty("fieldLabel", True)
        self.sig_preview = QtWidgets.QLabel("No Signature / Stamp", self)
        self.sig_preview.setFixedSize(210, 95)
        self.sig_preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.sig_preview.setStyleSheet(
            "background: #F8FAFC; border: 1.5px dashed #CBD5E1; border-radius: 8px; color: #64748B;"
        )
        sig_btns = QtWidgets.QHBoxLayout()
        up_sig_btn = QtWidgets.QPushButton("Upload Signature...", self)
        up_sig_btn.clicked.connect(self._on_upload_signature)
        clr_sig_btn = QtWidgets.QPushButton("Remove", self)
        clr_sig_btn.setProperty("variant", "danger")
        clr_sig_btn.clicked.connect(self._on_clear_signature)
        sig_btns.addWidget(up_sig_btn)
        sig_btns.addWidget(clr_sig_btn)
        sig_box.addWidget(sig_lbl)
        sig_box.addWidget(self.sig_preview)
        sig_box.addLayout(sig_btns)
        sig_box.addStretch(1)

        pdf_split.addLayout(pdf_form, 2)
        pdf_split.addLayout(sig_box, 1)
        pdf_card.main_layout.addLayout(pdf_split)
        layout.addWidget(pdf_card)

        # 5. Terms & Policy
        terms_card = SectionCard("Terms & Policy", content)
        tm_row = QtWidgets.QHBoxLayout()
        tm_row.setSpacing(8)
        tm_lbl = QtWidgets.QLabel("Terms Placement on Voucher PDF:", self)
        self.terms_mode_combo = NoWheelComboBox(self)
        self.terms_mode_combo.addItem("Auto (Same Page if Fits, Next Page Otherwise)", "auto")
        self.terms_mode_combo.addItem("Separate Page (Always Start on Page 2)", "separate")
        self.terms_mode_combo.addItem("Do Not Print Terms", "none")
        tm_row.addWidget(tm_lbl)
        tm_row.addWidget(self.terms_mode_combo)
        tm_row.addStretch(1)
        terms_card.main_layout.addLayout(tm_row)

        terms_hint = QtWidgets.QLabel(
            "Markup: ':' or **...** = bold headings, '- '/'• ' = bullets, **bold** inline. "
            "Placeholders supported: {gst_note}, {hotel_name}, {checkin_time}, {checkout_time}.",
            self,
        )
        terms_hint.setWordWrap(True)
        terms_hint.setProperty("mutedLabel", True)
        terms_card.main_layout.addWidget(terms_hint)
        self.terms_edit = QtWidgets.QPlainTextEdit(self)
        self.terms_edit.setMinimumHeight(170)
        self.terms_edit.setPlaceholderText("Enter hotel terms, check-in/out rules, and cancellation policy...")
        terms_card.main_layout.addWidget(self.terms_edit)
        layout.addWidget(terms_card)

        # 6. Security & Role-Based App PIN
        security_card = SectionCard("Security & Access PIN (Owner / Staff Roles)", content)
        self.pin_enabled_chk = QtWidgets.QCheckBox(
            "Require PIN lock on startup (Staff cannot delete bills/customers, cancel bills, edit settings, or import backups)",
            self,
        )
        security_card.main_layout.addWidget(self.pin_enabled_chk)

        pin_form = QtWidgets.QFormLayout()
        pin_form.setSpacing(8)
        self.owner_pin_edit = QtWidgets.QLineEdit(self)
        self.owner_pin_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.owner_pin_edit.setPlaceholderText("Set/change Owner PIN (4-12 digits or text)")
        self.staff_pin_edit = QtWidgets.QLineEdit(self)
        self.staff_pin_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.staff_pin_edit.setPlaceholderText("Optional Staff PIN (leave blank to keep/unset)")
        self.pin_status_lbl = QtWidgets.QLabel("", self)
        self.pin_status_lbl.setProperty("mutedLabel", True)
        pin_form.addRow("Owner PIN", self.owner_pin_edit)
        pin_form.addRow("Staff PIN (Optional)", self.staff_pin_edit)
        security_card.main_layout.addLayout(pin_form)
        security_card.main_layout.addWidget(self.pin_status_lbl)
        layout.addWidget(security_card)

        # 7. Database Storage & Backups
        backup_card = SectionCard("Database Storage & Backups", content)
        self.db_info_lbl = QtWidgets.QLabel("", self)
        self.db_info_lbl.setWordWrap(True)
        self.db_info_lbl.setProperty("mutedLabel", True)
        backup_card.main_layout.addWidget(self.db_info_lbl)

        sec_row = QtWidgets.QHBoxLayout()
        sec_row.setSpacing(8)
        self.secondary_backup_edit = QtWidgets.QLineEdit(self)
        self.secondary_backup_edit.setPlaceholderText(
            "Optional mirror backup folder (e.g. OneDrive, Google Drive, or USB drive)"
        )
        browse_sec_btn = QtWidgets.QPushButton("Browse...", self)
        browse_sec_btn.clicked.connect(self._on_browse_secondary_backup)
        clear_sec_btn = QtWidgets.QPushButton("Clear", self)
        clear_sec_btn.clicked.connect(self.secondary_backup_edit.clear)
        sec_row.addWidget(QtWidgets.QLabel("Secondary Backup Folder:", self))
        sec_row.addWidget(self.secondary_backup_edit, 1)
        sec_row.addWidget(browse_sec_btn)
        sec_row.addWidget(clear_sec_btn)
        backup_card.main_layout.addLayout(sec_row)

        backup_btns = QtWidgets.QHBoxLayout()
        export_btn = QtWidgets.QPushButton("Export Backup (.db)...", self)
        export_btn.clicked.connect(self._on_export_backup)
        self.import_btn = QtWidgets.QPushButton("Import Backup (.db)...", self)
        self.import_btn.setProperty("variant", "danger")
        self.import_btn.clicked.connect(self._on_import_backup)
        now_btn = QtWidgets.QPushButton("Create Backup Now", self)
        now_btn.clicked.connect(self._on_backup_now)
        integrity_btn = QtWidgets.QPushButton("Run Integrity Check", self)
        integrity_btn.clicked.connect(self._on_run_integrity_check)
        open_dir_btn = QtWidgets.QPushButton("Open Backups Folder", self)
        open_dir_btn.clicked.connect(
            lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.db.backups_dir)))
        )

        backup_btns.addWidget(export_btn)
        backup_btns.addWidget(self.import_btn)
        backup_btns.addWidget(now_btn)
        backup_btns.addWidget(integrity_btn)
        backup_btns.addWidget(open_dir_btn)
        backup_btns.addStretch(1)
        backup_card.main_layout.addLayout(backup_btns)

        reseller_btns = QtWidgets.QHBoxLayout()
        export_prof_btn = QtWidgets.QPushButton("Export Setup Profile (.json)...", self)
        export_prof_btn.clicked.connect(self._on_export_settings_profile)
        self.import_profile_btn = QtWidgets.QPushButton("Import Setup Profile (.json)...", self)
        self.import_profile_btn.clicked.connect(self._on_import_settings_profile)
        diag_zip_btn = QtWidgets.QPushButton("Export Diagnostics (.zip)...", self)
        diag_zip_btn.clicked.connect(self._on_export_diagnostics)
        reseller_btns.addWidget(export_prof_btn)
        reseller_btns.addWidget(self.import_profile_btn)
        reseller_btns.addWidget(diag_zip_btn)
        reseller_btns.addStretch(1)
        backup_card.main_layout.addLayout(reseller_btns)
        layout.addWidget(backup_card)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def _on_gst_toggled(self, checked: bool) -> None:
        self.cgst_spin.setEnabled(checked)
        self.sgst_spin.setEnabled(checked)

    def _update_invoice_preview(self) -> None:
        prefix = self.prefix_edit.text()
        if self.fy_numbering_chk.isChecked():
            prefix = get_financial_year_label()
        preview = format_invoice_number(
            prefix,
            self.next_num_spin.value(),
            self.padding_spin.value(),
        )
        self.invoice_preview_lbl.setText(f"Preview: {preview}")

    def _refresh_logo_preview(self) -> None:
        if self._logo_data:
            pix = QtGui.QPixmap()
            if pix.loadFromData(self._logo_data):
                scaled = pix.scaled(
                    self.logo_preview.size() - QtCore.QSize(12, 12),
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
                self.logo_preview.setPixmap(scaled)
                return
        self.logo_preview.setPixmap(QtGui.QPixmap())
        self.logo_preview.setText("No Logo Uploaded")

    def _on_upload_logo(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select Hotel Logo",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        p = Path(path)
        data = p.read_bytes()
        pix = QtGui.QPixmap()
        if not pix.loadFromData(data):
            show_error(self, "Invalid Image", "The selected file could not be loaded as an image.")
            return
        self._logo_data = data
        self._logo_filename = p.name
        self._refresh_logo_preview()

    def _on_clear_logo(self) -> None:
        self._logo_data = None
        self._logo_filename = ""
        self._refresh_logo_preview()

    def _refresh_signature_preview(self) -> None:
        if self._signature_data:
            pix = QtGui.QPixmap()
            if pix.loadFromData(self._signature_data):
                scaled = pix.scaled(
                    self.sig_preview.size() - QtCore.QSize(12, 12),
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
                self.sig_preview.setPixmap(scaled)
                return
        self.sig_preview.setPixmap(QtGui.QPixmap())
        self.sig_preview.setText("No Signature / Stamp")

    def _on_upload_signature(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select Manager Signature / Stamp Image",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        p = Path(path)
        data = p.read_bytes()
        pix = QtGui.QPixmap()
        if not pix.loadFromData(data):
            show_error(self, "Invalid Image", "The selected file could not be loaded as an image.")
            return
        self._signature_data = data
        self._signature_filename = p.name
        self._refresh_signature_preview()

    def _on_clear_signature(self) -> None:
        self._signature_data = None
        self._signature_filename = ""
        self._refresh_signature_preview()

    def _add_room_type_row(self, name: str, rate: float, hsn: str) -> None:
        row = self.room_types_table.rowCount()
        self.room_types_table.insertRow(row)

        name_item = QtWidgets.QTableWidgetItem(name)
        rate_spin = NoWheelDoubleSpinBox(self)
        rate_spin.setRange(0.0, 9_999_999.99)
        rate_spin.setDecimals(2)
        rate_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        rate_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        rate_spin.setValue(float(rate))

        hsn_item = QtWidgets.QTableWidgetItem(hsn)
        hsn_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        self.room_types_table.setItem(row, 0, name_item)
        self.room_types_table.setCellWidget(row, 1, rate_spin)
        self.room_types_table.setItem(row, 2, hsn_item)

    def _remove_selected_room_type(self) -> None:
        rows = sorted({idx.row() for idx in self.room_types_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.room_types_table.removeRow(r)

    def _add_meal_plan_row(self, name: str) -> None:
        row = self.meal_plans_table.rowCount()
        self.meal_plans_table.insertRow(row)
        self.meal_plans_table.setItem(row, 0, QtWidgets.QTableWidgetItem(name))

    def _remove_selected_meal_plan(self) -> None:
        rows = sorted({idx.row() for idx in self.meal_plans_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.meal_plans_table.removeRow(r)

    def _first_room_type_name(self) -> str:
        if self.room_types_table.rowCount() > 0:
            item = self.room_types_table.item(0, 0)
            if item and item.text().strip():
                return item.text().strip()
        return "*"

    def _add_season_row(
        self, season_name: str, room_type: str, start_d: str, end_d: str, rate: float
    ) -> None:
        row = self.seasons_table.rowCount()
        self.seasons_table.insertRow(row)
        self.seasons_table.setItem(row, 0, QtWidgets.QTableWidgetItem(season_name))
        self.seasons_table.setItem(row, 1, QtWidgets.QTableWidgetItem(room_type))
        self.seasons_table.setItem(row, 2, QtWidgets.QTableWidgetItem(start_d))
        self.seasons_table.setItem(row, 3, QtWidgets.QTableWidgetItem(end_d))
        r_spin = NoWheelDoubleSpinBox(self)
        r_spin.setRange(0.0, 9_999_999.99)
        r_spin.setDecimals(2)
        r_spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        r_spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        r_spin.setValue(float(rate))
        self.seasons_table.setCellWidget(row, 4, r_spin)

    def _remove_selected_season(self) -> None:
        rows = sorted({idx.row() for idx in self.seasons_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.seasons_table.removeRow(r)

    def _add_slab_row(self, min_r: float, max_r: float, gst_pct: float) -> None:
        row = self.slabs_table.rowCount()
        self.slabs_table.insertRow(row)
        for col, val in ((0, min_r), (1, max_r), (2, gst_pct)):
            sp = NoWheelDoubleSpinBox(self)
            sp.setRange(0.0, 9_999_999.0)
            sp.setDecimals(2)
            sp.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            sp.setValue(float(val))
            self.slabs_table.setCellWidget(row, col, sp)

    def _remove_selected_slab(self) -> None:
        rows = sorted({idx.row() for idx in self.slabs_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.slabs_table.removeRow(r)

    def _add_tier_row(self, min_d: int, max_d: int, pct: float, label: str) -> None:
        row = self.tiers_table.rowCount()
        self.tiers_table.insertRow(row)
        for col, val in ((0, min_d), (1, max_d)):
            sp = NoWheelSpinBox(self)
            sp.setRange(0, 9999)
            sp.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            sp.setValue(int(val))
            self.tiers_table.setCellWidget(row, col, sp)
        pct_sp = NoWheelDoubleSpinBox(self)
        pct_sp.setRange(0.0, 100.0)
        pct_sp.setDecimals(1)
        pct_sp.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        pct_sp.setValue(float(pct))
        self.tiers_table.setCellWidget(row, 2, pct_sp)
        self.tiers_table.setItem(row, 3, QtWidgets.QTableWidgetItem(label))

    def _remove_selected_tier(self) -> None:
        rows = sorted({idx.row() for idx in self.tiers_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.tiers_table.removeRow(r)

    def _on_open_wizard(self) -> None:
        from app.ui.setup_wizard import SetupWizard

        wiz = SetupWizard(self.db, parent=self)
        if wiz.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.refresh()
            self.settings_saved.emit()

    def _on_load_sample_data(self) -> None:
        if confirm_action(
            self,
            "Load Sample Data",
            "Populate sample hotel details, room types, meal plans, terms, and a sample bill?",
        ):
            self.db.load_sample_data(include_sample_bills=True)
            self.refresh()
            self.database_restored.emit()
            show_info(self, "Sample Data Loaded", "Sample hotel setup and sample booking loaded.")

    def refresh(self) -> None:
        s = self.db.get_settings()
        self.hotel_name_edit.setText(s.get("hotel_name", ""))
        self._logo_data = s.get("logo_data")
        self._logo_filename = s.get("logo_filename", "")
        self._refresh_logo_preview()

        self.address_edit.setPlainText(s.get("address", ""))
        self.phones_edit.setText(s.get("phones", ""))
        self.email_edit.setText(s.get("email", ""))
        self.website_edit.setText(s.get("website", ""))
        self.gstin_edit.setText(s.get("gstin", ""))
        self.hsn_edit.setText(s.get("hsn_code", "9963"))

        gst_on = bool(s.get("gst_enabled", 1))
        self.gst_toggle.setChecked(gst_on)
        self.cgst_spin.setValue(float(s.get("cgst_rate", 2.5)))
        self.sgst_spin.setValue(float(s.get("sgst_rate", 2.5)))
        self._on_gst_toggled(gst_on)

        self.prefix_edit.setText(s.get("invoice_prefix", "037-"))
        self.next_num_spin.setValue(int(s.get("next_invoice_number", 1)))
        self.padding_spin.setValue(int(s.get("invoice_padding", 5)))
        self.fy_numbering_chk.setChecked(bool(s.get("fy_numbering_enabled", 0)))
        self._update_invoice_preview()

        self._has_owner_pin = bool(str(s.get("owner_pin_hash", "") or "").strip())
        self._has_staff_pin = bool(str(s.get("staff_pin_hash", "") or "").strip())
        self.pin_enabled_chk.setChecked(bool(s.get("pin_enabled", 0)))
        self.owner_pin_edit.clear()
        self.staff_pin_edit.clear()
        o_txt = "Configured" if self._has_owner_pin else "Not set"
        st_txt = "Configured" if self._has_staff_pin else "Not set"
        self.pin_status_lbl.setText(f"PIN Status — Owner PIN: {o_txt}  |  Staff PIN: {st_txt}")
        self.secondary_backup_edit.setText(s.get("secondary_backup_dir", ""))

        ci_h, ci_m = parse_time_12h(s.get("default_checkin_time", "12:00 PM"))
        co_h, co_m = parse_time_12h(s.get("default_checkout_time", "10:00 AM"))
        self.checkin_time_edit.setTime(QtCore.QTime(ci_h, ci_m))
        self.checkout_time_edit.setTime(QtCore.QTime(co_h, co_m))

        self.extra_bed_rate_spin.setValue(float(s.get("extra_bed_rate", 0.0)))
        eb_mode = 1 if s.get("extra_bed_per_night", 1) else 0
        self.extra_bed_mode_combo.setCurrentIndex(max(0, self.extra_bed_mode_combo.findData(eb_mode)))
        self.round_off_chk.setChecked(bool(s.get("round_off_enabled", 0)))
        self.use_slabs_chk.setChecked(bool(s.get("use_tariff_slabs", 0)))

        self.slabs_table.setRowCount(0)
        for slab in s.get("gst_slabs", []):
            self._add_slab_row(
                float(slab.get("min_rate", 0.0)),
                float(slab.get("max_rate", 0.0)),
                float(slab.get("gst_rate", 0.0)),
            )

        self.tiers_table.setRowCount(0)
        for tier in s.get("cancellation_tiers", []):
            self._add_tier_row(
                int(tier.get("min_days", 0)),
                int(tier.get("max_days", 9999)),
                float(tier.get("charge_percent", 0.0)),
                str(tier.get("label", "")),
            )

        self.terms_edit.setPlainText(s.get("terms_policy", ""))
        terms_mode = str(s.get("terms_mode", "auto") or "auto").strip().lower()
        tm_idx = self.terms_mode_combo.findData(terms_mode)
        self.terms_mode_combo.setCurrentIndex(max(0, tm_idx))

        layout_mode = str(s.get("pdf_layout", "classic")).strip().lower()
        idx = self.pdf_layout_combo.findData(layout_mode)
        self.pdf_layout_combo.setCurrentIndex(max(0, idx))
        self.footer_text_edit.setPlainText(s.get("footer_text", "E. & O.E."))
        self.upi_id_edit.setText(s.get("upi_id", ""))
        self.upi_payee_edit.setText(s.get("upi_payee_name", ""))
        self._signature_data = s.get("signature_data")
        self._signature_filename = s.get("signature_filename", "")
        self._refresh_signature_preview()

        self.room_types_table.setRowCount(0)
        for rt in self.db.list_room_types():
            self._add_room_type_row(rt["name"], float(rt["default_rate"]), rt["hsn_code"])

        self.meal_plans_table.setRowCount(0)
        for mp in self.db.list_meal_plans():
            self._add_meal_plan_row(mp["name"])

        self.seasons_table.setRowCount(0)
        for st in self.db.list_seasonal_tariffs():
            self._add_season_row(
                st["season_name"],
                st["room_type"],
                st["start_date"],
                st["end_date"],
                float(st["nightly_rate"]),
            )

        self._refresh_backup_info()

    def _refresh_backup_info(self) -> None:
        s = self.db.get_settings()
        backups = self.db.list_backups()
        latest = backups[0].name if backups else "None yet"
        integ_date = s.get("last_integrity_check") or "Never"
        integ_status = s.get("last_integrity_status") or "Not checked"
        self.db_info_lbl.setText(
            f"Database File: {self.db.db_path}\n"
            f"Auto-Backups Folder: {self.db.backups_dir}  |  Stored Backups: {len(backups)} (Latest: {latest})\n"
            f"Daily Integrity Check: {integ_status.upper()} (Last checked: {integ_date})"
        )

    def _on_browse_secondary_backup(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "Select Secondary Backup Folder",
            self.secondary_backup_edit.text().strip() or str(Path.home()),
        )
        if folder:
            self.secondary_backup_edit.setText(folder)

    def _on_run_integrity_check(self) -> None:
        ok, msg = self.db.run_daily_integrity_check()
        self._refresh_backup_info()
        if ok:
            show_info(self, "Database Integrity Check", f"PRAGMA quick_check passed:\n{msg}")
        else:
            show_error(
                self,
                "Database Integrity Warning",
                f"Database integrity check returned an issue:\n{msg}\n\n"
                "Please export/restore a clean backup immediately.",
            )

    def _on_save(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can modify Settings.")
            return
        hotel_name = self.hotel_name_edit.text().strip()
        new_owner_pin = self.owner_pin_edit.text().strip()
        new_staff_pin = self.staff_pin_edit.text().strip()
        if self.pin_enabled_chk.isChecked() and not (new_owner_pin or self._has_owner_pin):
            show_error(
                self,
                "Owner PIN Required",
                "Please enter an Owner PIN before enabling PIN protection.",
            )
            self.owner_pin_edit.setFocus()
            return
        if new_owner_pin and new_staff_pin and new_owner_pin == new_staff_pin:
            show_error(
                self,
                "PIN Conflict",
                "Owner PIN and Staff PIN must be different so roles remain distinct.",
            )
            self.staff_pin_edit.setFocus()
            return

        slabs_out: list[dict[str, float]] = []
        for r in range(self.slabs_table.rowCount()):
            lo_w = self.slabs_table.cellWidget(r, 0)
            hi_w = self.slabs_table.cellWidget(r, 1)
            pct_w = self.slabs_table.cellWidget(r, 2)
            slabs_out.append(
                {
                    "min_rate": lo_w.value() if isinstance(lo_w, QtWidgets.QDoubleSpinBox) else 0.0,
                    "max_rate": hi_w.value() if isinstance(hi_w, QtWidgets.QDoubleSpinBox) else 0.0,
                    "gst_rate": pct_w.value() if isinstance(pct_w, QtWidgets.QDoubleSpinBox) else 0.0,
                }
            )

        tiers_out: list[dict[str, Any]] = []
        for r in range(self.tiers_table.rowCount()):
            lo_w = self.tiers_table.cellWidget(r, 0)
            hi_w = self.tiers_table.cellWidget(r, 1)
            pct_w = self.tiers_table.cellWidget(r, 2)
            lbl_item = self.tiers_table.item(r, 3)
            tiers_out.append(
                {
                    "min_days": lo_w.value() if isinstance(lo_w, QtWidgets.QSpinBox) else 0,
                    "max_days": hi_w.value() if isinstance(hi_w, QtWidgets.QSpinBox) else 9999,
                    "charge_percent": pct_w.value() if isinstance(pct_w, QtWidgets.QDoubleSpinBox) else 0.0,
                    "label": lbl_item.text().strip() if lbl_item else "",
                }
            )

        settings_payload = {
            "hotel_name": hotel_name,
            "logo_data": self._logo_data,
            "logo_filename": self._logo_filename,
            "address": self.address_edit.toPlainText().strip(),
            "phones": self.phones_edit.text().strip(),
            "email": self.email_edit.text().strip(),
            "website": self.website_edit.text().strip(),
            "gstin": self.gstin_edit.text().strip().upper(),
            "hsn_code": self.hsn_edit.text().strip() or "9963",
            "gst_enabled": self.gst_toggle.isChecked(),
            "cgst_rate": self.cgst_spin.value(),
            "sgst_rate": self.sgst_spin.value(),
            "invoice_prefix": self.prefix_edit.text(),
            "next_invoice_number": self.next_num_spin.value(),
            "invoice_padding": self.padding_spin.value(),
            "default_checkin_time": self.checkin_time_edit.time().toString("hh:mm AP"),
            "default_checkout_time": self.checkout_time_edit.time().toString("hh:mm AP"),
            "terms_policy": self.terms_edit.toPlainText(),
            "terms_mode": self.terms_mode_combo.currentData() or "auto",
            "pdf_layout": self.pdf_layout_combo.currentData() or "classic",
            "footer_text": self.footer_text_edit.toPlainText().strip() or "E. & O.E.",
            "signature_data": self._signature_data,
            "signature_filename": self._signature_filename,
            "upi_id": self.upi_id_edit.text().strip(),
            "upi_payee_name": self.upi_payee_edit.text().strip(),
            "setup_completed": 1,
            "extra_bed_rate": self.extra_bed_rate_spin.value(),
            "extra_bed_per_night": self.extra_bed_mode_combo.currentData(),
            "round_off_enabled": 1 if self.round_off_chk.isChecked() else 0,
            "use_tariff_slabs": 1 if self.use_slabs_chk.isChecked() else 0,
            "gst_slabs": slabs_out,
            "cancellation_tiers": tiers_out,
            "fy_numbering_enabled": 1 if self.fy_numbering_chk.isChecked() else 0,
            "secondary_backup_dir": self.secondary_backup_edit.text().strip(),
            "pin_enabled": 1 if self.pin_enabled_chk.isChecked() else 0,
        }
        if self.fy_numbering_chk.isChecked():
            fy_prefix = get_financial_year_label()
            settings_payload["fy_current_label"] = fy_prefix
            settings_payload["invoice_prefix"] = fy_prefix
        if new_owner_pin:
            settings_payload["owner_pin_hash"] = hash_pin(new_owner_pin)
        if new_staff_pin:
            settings_payload["staff_pin_hash"] = hash_pin(new_staff_pin)

        room_types: list[dict[str, Any]] = []
        for r in range(self.room_types_table.rowCount()):
            name_item = self.room_types_table.item(r, 0)
            rate_spin = self.room_types_table.cellWidget(r, 1)
            hsn_item = self.room_types_table.item(r, 2)
            name = name_item.text().strip() if name_item else ""
            if not name:
                continue
            rate = rate_spin.value() if isinstance(rate_spin, QtWidgets.QDoubleSpinBox) else 0.0
            hsn = hsn_item.text().strip() if hsn_item else (settings_payload["hsn_code"] or "9963")
            room_types.append({"name": name, "default_rate": rate, "hsn_code": hsn or "9963"})

        meal_plans: list[str] = []
        for r in range(self.meal_plans_table.rowCount()):
            item = self.meal_plans_table.item(r, 0)
            if item and item.text().strip():
                meal_plans.append(item.text().strip())

        seasonal_items: list[dict[str, Any]] = []
        for r in range(self.seasons_table.rowCount()):
            sn = self.seasons_table.item(r, 0).text().strip() if self.seasons_table.item(r, 0) else ""
            rt = self.seasons_table.item(r, 1).text().strip() if self.seasons_table.item(r, 1) else ""
            sd = self.seasons_table.item(r, 2).text().strip() if self.seasons_table.item(r, 2) else ""
            ed_t = self.seasons_table.item(r, 3).text().strip() if self.seasons_table.item(r, 3) else ""
            rw = self.seasons_table.cellWidget(r, 4)
            rate_v = rw.value() if isinstance(rw, QtWidgets.QDoubleSpinBox) else 0.0
            if rt and sd and ed_t:
                seasonal_items.append(
                    {
                        "season_name": sn or "Season",
                        "room_type": rt,
                        "start_date": sd,
                        "end_date": ed_t,
                        "nightly_rate": rate_v,
                    }
                )

        self.db.save_settings(settings_payload, actor_role=self._actor_role)
        self.db.replace_room_types(room_types)
        self.db.replace_meal_plans(meal_plans)
        self.db.replace_seasonal_tariffs(seasonal_items)
        self.refresh()
        self.settings_saved.emit()
        show_info(self, "Settings Saved", "Hotel settings, room types, meal plans, and seasonal tariffs have been updated.")

    def _on_backup_now(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = self.db.backups_dir / f"manual_backup_{stamp}.db"
        self.db.export_backup(dest)
        self._refresh_backup_info()
        show_info(self, "Backup Created", f"Backup saved to:\n{dest}")

    def _on_export_backup(self) -> None:
        default_name = f"hotel_billing_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Database Backup",
            default_name,
            "SQLite Backup (*.db)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".db"):
            dest += ".db"
        self.db.export_backup(Path(dest))
        show_info(self, "Backup Exported", f"Database backup exported successfully to:\n{dest}")

    def _on_import_backup(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can import database backups.")
            return
        src, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Import Database Backup",
            str(self.db.backups_dir),
            "SQLite Backup (*.db)",
        )
        if not src:
            return
        ok = confirm_action(
            self,
            "Confirm Import Backup",
            "Importing a backup will replace your current bills, customers, and settings.\n"
            "A safety backup of your current data will be created automatically first.\n\n"
            "Continue?",
        )
        if not ok:
            return
        try:
            self.db.import_backup(Path(src))
        except InvalidBackupError as exc:
            show_error(self, "Invalid Backup File", str(exc))
            return
        except Exception as exc:
            show_error(self, "Import Failed", str(exc))
            return

        self.refresh()
        self.database_restored.emit()
        show_info(self, "Backup Imported", "Database restored successfully.")

    def _on_export_settings_profile(self) -> None:
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Hotel Setup Profile",
            f"hotel_setup_profile_{datetime.now().strftime('%Y%m%d')}.json",
            "JSON Profile (*.json)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".json"):
            dest += ".json"
        self.db.export_settings_profile(Path(dest))
        show_info(self, "Profile Exported", f"Setup profile saved to:\n{dest}")

    def _on_import_settings_profile(self) -> None:
        if self._actor_role != "Owner":
            show_error(self, "Permission Denied", "Only Owner PIN can import setup profiles.")
            return
        src, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Import Hotel Setup Profile",
            "",
            "JSON Profile (*.json)",
        )
        if not src:
            return
        try:
            self.db.import_settings_profile(Path(src), actor_role=self._actor_role)
        except Exception as exc:
            show_error(self, "Profile Import Failed", str(exc))
            return
        self.refresh()
        self.settings_saved.emit()
        show_info(self, "Profile Imported", "Hotel setup profile applied successfully.")

    def _on_export_diagnostics(self) -> None:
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
        show_info(self, "Diagnostics Exported", f"Diagnostics ZIP saved to:\n{dest}")
