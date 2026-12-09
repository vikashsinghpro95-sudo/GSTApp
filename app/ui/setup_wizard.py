"""First-run Setup Wizard, Cancellation Charge Calculator, and Merge Duplicate Customers dialogs."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import DEFAULT_MEAL_PLANS, DEFAULT_ROOM_TYPES, DEFAULT_TERMS_POLICY, Database
from app.ui.widgets import NoWheelDoubleSpinBox, NoWheelSpinBox, show_error, show_info
from app.utils import calculate_cancellation_charge, format_inr, parse_time_12h


class SetupWizard(QtWidgets.QWizard):
    """3-step first-run hotel configuration wizard."""

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._logo_data: bytes | None = None
        self._logo_filename: str = ""
        self.setWindowTitle("HotelBilling — First-Run Setup Wizard")
        self.setWizardStyle(QtWidgets.QWizard.WizardStyle.ModernStyle)
        self.resize(740, 560)

        self.addPage(self._build_page_hotel())
        self.addPage(self._build_page_tax_invoice())
        self.addPage(self._build_page_masters_terms())
        self._load_existing()

    def _build_page_hotel(self) -> QtWidgets.QWizardPage:
        page = QtWidgets.QWizardPage(self)
        page.setTitle("1. Hotel Profile & Branding")
        page.setSubTitle("Enter your hotel details for Booking Vouchers, or load sample data to explore.")

        layout = QtWidgets.QVBoxLayout(page)
        top_bar = QtWidgets.QHBoxLayout()
        sample_btn = QtWidgets.QPushButton("Load Sample Data", page)
        sample_btn.clicked.connect(self._on_load_sample_into_wizard)
        top_bar.addStretch(1)
        top_bar.addWidget(sample_btn)
        layout.addLayout(top_bar)

        form = QtWidgets.QFormLayout()
        form.setSpacing(10)
        self.hotel_name_edit = QtWidgets.QLineEdit(page)
        self.hotel_name_edit.setPlaceholderText("Your Hotel Name (can be updated anytime in Settings)")
        self.address_edit = QtWidgets.QPlainTextEdit(page)
        self.address_edit.setMaximumHeight(64)
        self.phones_edit = QtWidgets.QLineEdit(page)
        self.email_edit = QtWidgets.QLineEdit(page)
        self.website_edit = QtWidgets.QLineEdit(page)
        self.gstin_edit = QtWidgets.QLineEdit(page)

        logo_row = QtWidgets.QHBoxLayout()
        self.logo_status_lbl = QtWidgets.QLabel("No logo selected", page)
        upload_btn = QtWidgets.QPushButton("Upload Logo...", page)
        upload_btn.clicked.connect(self._on_upload_logo)
        logo_row.addWidget(self.logo_status_lbl, 1)
        logo_row.addWidget(upload_btn)

        form.addRow("Hotel Name", self.hotel_name_edit)
        form.addRow("Address", self.address_edit)
        form.addRow("Phone Numbers", self.phones_edit)
        form.addRow("Email", self.email_edit)
        form.addRow("Website", self.website_edit)
        form.addRow("Hotel GSTIN", self.gstin_edit)
        form.addRow("Hotel Logo", logo_row)
        layout.addLayout(form)
        return page

    def _build_page_tax_invoice(self) -> QtWidgets.QWizardPage:
        page = QtWidgets.QWizardPage(self)
        page.setTitle("2. Tax, Invoice Numbering & Timings")
        page.setSubTitle("Configure GST rates, invoice numbering, and standard check-in/out times.")

        form = QtWidgets.QFormLayout(page)
        form.setSpacing(10)

        self.prefix_edit = QtWidgets.QLineEdit(page)
        self.next_num_spin = NoWheelSpinBox(page)
        self.next_num_spin.setRange(1, 9_999_999)
        self.padding_spin = NoWheelSpinBox(page)
        self.padding_spin.setRange(1, 10)

        self.gst_chk = QtWidgets.QCheckBox("Enable GST Calculation", page)
        self.cgst_spin = NoWheelDoubleSpinBox(page)
        self.cgst_spin.setRange(0.0, 50.0)
        self.cgst_spin.setSuffix(" %")
        self.sgst_spin = NoWheelDoubleSpinBox(page)
        self.sgst_spin.setRange(0.0, 50.0)
        self.sgst_spin.setSuffix(" %")
        self.hsn_edit = QtWidgets.QLineEdit(page)
        self.extra_bed_spin = NoWheelDoubleSpinBox(page)
        self.extra_bed_spin.setRange(0.0, 99999.0)
        self.extra_bed_spin.setDecimals(2)

        self.ci_time = QtWidgets.QTimeEdit(page)
        self.ci_time.setDisplayFormat("hh:mm AP")
        self.co_time = QtWidgets.QTimeEdit(page)
        self.co_time.setDisplayFormat("hh:mm AP")

        form.addRow("Invoice Prefix", self.prefix_edit)
        form.addRow("Start Invoice Number", self.next_num_spin)
        form.addRow("Number Padding Digits", self.padding_spin)
        form.addRow("", self.gst_chk)
        form.addRow("Default HSN/SAC", self.hsn_edit)
        form.addRow("CGST Rate", self.cgst_spin)
        form.addRow("SGST Rate", self.sgst_spin)
        form.addRow("Extra Bed Rate / Night (₹)", self.extra_bed_spin)
        form.addRow("Default Check-In Time", self.ci_time)
        form.addRow("Default Check-Out Time", self.co_time)
        return page

    def _build_page_masters_terms(self) -> QtWidgets.QWizardPage:
        page = QtWidgets.QWizardPage(self)
        page.setTitle("3. Room Types, Meal Plans & Terms")
        page.setSubTitle("Enter one item per line (Room Types format: Name, Rate) or customize later in Settings.")

        layout = QtWidgets.QVBoxLayout(page)
        split = QtWidgets.QHBoxLayout()

        rt_box = QtWidgets.QVBoxLayout()
        rt_box.addWidget(QtWidgets.QLabel("Room Types (Name, Default Rate):", page))
        self.room_types_edit = QtWidgets.QPlainTextEdit(page)
        self.room_types_edit.setPlaceholderText("Standard Room, 2500\nDeluxe Room, 3500")
        rt_box.addWidget(self.room_types_edit)

        mp_box = QtWidgets.QVBoxLayout()
        mp_box.addWidget(QtWidgets.QLabel("Meal Plans (one per line):", page))
        self.meal_plans_edit = QtWidgets.QPlainTextEdit(page)
        self.meal_plans_edit.setPlaceholderText("EP (Room Only)\nCP (Room + Breakfast)")
        mp_box.addWidget(self.meal_plans_edit)

        split.addLayout(rt_box, 1)
        split.addLayout(mp_box, 1)
        layout.addLayout(split)

        layout.addWidget(QtWidgets.QLabel("Terms & Policy (Printed as Page 2+):", page))
        self.terms_edit = QtWidgets.QPlainTextEdit(page)
        self.terms_edit.setMinimumHeight(130)
        layout.addWidget(self.terms_edit)
        return page

    def _on_upload_logo(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Hotel Logo", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if not path:
            return
        p = Path(path)
        data = p.read_bytes()
        pix = QtGui.QPixmap()
        if not pix.loadFromData(data):
            show_error(self, "Invalid Image", "Selected file is not a valid image.")
            return
        self._logo_data = data
        self._logo_filename = p.name
        self.logo_status_lbl.setText(p.name)

    def _on_load_sample_into_wizard(self) -> None:
        if not self.hotel_name_edit.text().strip():
            self.hotel_name_edit.setText("Grand Heritage Hotel")
            self.address_edit.setPlainText("Station Road, City Center")
            self.phones_edit.setText("+91 98765 43210")
            self.email_edit.setText("reservations@grandheritage.example")
        self.extra_bed_spin.setValue(500.0)
        if not self.room_types_edit.toPlainText().strip():
            self.room_types_edit.setPlainText(
                "\n".join(f"{n}, {int(r)}" for n, r, _h in DEFAULT_ROOM_TYPES)
            )
        if not self.meal_plans_edit.toPlainText().strip():
            self.meal_plans_edit.setPlainText("\n".join(DEFAULT_MEAL_PLANS))
        if not self.terms_edit.toPlainText().strip():
            self.terms_edit.setPlainText(DEFAULT_TERMS_POLICY)

    def _load_existing(self) -> None:
        s = self.db.get_settings()
        self.hotel_name_edit.setText(s.get("hotel_name", ""))
        self.address_edit.setPlainText(s.get("address", ""))
        self.phones_edit.setText(s.get("phones", ""))
        self.email_edit.setText(s.get("email", ""))
        self.website_edit.setText(s.get("website", ""))
        self.gstin_edit.setText(s.get("gstin", ""))
        self._logo_data = s.get("logo_data")
        self._logo_filename = s.get("logo_filename", "")
        if self._logo_filename:
            self.logo_status_lbl.setText(self._logo_filename)

        self.prefix_edit.setText(s.get("invoice_prefix", "037-"))
        self.next_num_spin.setValue(int(s.get("next_invoice_number", 1)))
        self.padding_spin.setValue(int(s.get("invoice_padding", 5)))
        self.gst_chk.setChecked(bool(s.get("gst_enabled", 1)))
        self.hsn_edit.setText(s.get("hsn_code", "9963"))
        self.cgst_spin.setValue(float(s.get("cgst_rate", 2.5)))
        self.sgst_spin.setValue(float(s.get("sgst_rate", 2.5)))
        self.extra_bed_spin.setValue(float(s.get("extra_bed_rate", 0.0)))

        ci_h, ci_m = parse_time_12h(s.get("default_checkin_time", "12:00 PM"))
        co_h, co_m = parse_time_12h(s.get("default_checkout_time", "10:00 AM"))
        self.ci_time.setTime(QtCore.QTime(ci_h, ci_m))
        self.co_time.setTime(QtCore.QTime(co_h, co_m))

        rts = self.db.list_room_types()
        if rts:
            self.room_types_edit.setPlainText(
                "\n".join(f"{r['name']}, {r['default_rate']:g}" for r in rts)
            )
        mps = self.db.list_meal_plans()
        if mps:
            self.meal_plans_edit.setPlainText("\n".join(m["name"] for m in mps))
        self.terms_edit.setPlainText(s.get("terms_policy", ""))

    def accept(self) -> None:
        s = self.db.get_settings()
        hsn = self.hsn_edit.text().strip() or "9963"
        s.update(
            {
                "hotel_name": self.hotel_name_edit.text().strip(),
                "address": self.address_edit.toPlainText().strip(),
                "phones": self.phones_edit.text().strip(),
                "email": self.email_edit.text().strip(),
                "website": self.website_edit.text().strip(),
                "gstin": self.gstin_edit.text().strip().upper(),
                "logo_data": self._logo_data,
                "logo_filename": self._logo_filename,
                "invoice_prefix": self.prefix_edit.text(),
                "next_invoice_number": self.next_num_spin.value(),
                "invoice_padding": self.padding_spin.value(),
                "gst_enabled": self.gst_chk.isChecked(),
                "hsn_code": hsn,
                "cgst_rate": self.cgst_spin.value(),
                "sgst_rate": self.sgst_spin.value(),
                "extra_bed_rate": self.extra_bed_spin.value(),
                "default_checkin_time": self.ci_time.time().toString("hh:mm AP"),
                "default_checkout_time": self.co_time.time().toString("hh:mm AP"),
                "terms_policy": self.terms_edit.toPlainText(),
                "setup_completed": 1,
            }
        )
        self.db.save_settings(s)

        rt_items: list[dict[str, Any]] = []
        for raw_line in self.room_types_edit.toPlainText().splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if "," in line:
                name_part, rate_part = line.rsplit(",", 1)
                try:
                    rate_val = float(rate_part.strip())
                except ValueError:
                    rate_val = 0.0
                rt_items.append({"name": name_part.strip(), "default_rate": rate_val, "hsn_code": hsn})
            else:
                rt_items.append({"name": line, "default_rate": 0.0, "hsn_code": hsn})
        self.db.replace_room_types(rt_items)

        mp_items = [ln.strip() for ln in self.meal_plans_edit.toPlainText().splitlines() if ln.strip()]
        self.db.replace_meal_plans(mp_items)
        super().accept()


class CancellationDialog(QtWidgets.QDialog):
    """Calculates cancellation fee from configurable policy tiers."""

    def __init__(
        self,
        base_amount: float,
        arrival_date_iso: str,
        tiers: list[dict[str, Any]],
        current_charge: float = 0.0,
        current_note: str = "",
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cancellation Charge Calculator")
        self.setMinimumWidth(440)
        self._base_amount = base_amount
        self._arrival_iso = arrival_date_iso
        self._tiers = tiers

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)

        form = QtWidgets.QFormLayout()
        self.cancel_date_edit = QtWidgets.QDateEdit(self)
        self.cancel_date_edit.setCalendarPopup(True)
        self.cancel_date_edit.setDisplayFormat("dd-MM-yyyy")
        self.cancel_date_edit.setDate(QtCore.QDate.currentDate())
        self.cancel_date_edit.dateChanged.connect(self._recompute)

        self.tier_info_lbl = QtWidgets.QLabel("", self)
        self.tier_info_lbl.setWordWrap(True)
        self.tier_info_lbl.setStyleSheet("color: #1E3A5F; font-weight: 600;")

        self.charge_spin = NoWheelDoubleSpinBox(self)
        self.charge_spin.setRange(0.0, 99_999_999.99)
        self.charge_spin.setDecimals(2)
        self.charge_spin.setPrefix("₹ ")

        self.note_edit = QtWidgets.QLineEdit(self)
        self.note_edit.setPlaceholderText("Reason / cancellation remarks")
        self.note_edit.setText(current_note)

        form.addRow("Booking Total:", QtWidgets.QLabel(f"₹ {format_inr(base_amount)}", self))
        form.addRow("Cancellation Date:", self.cancel_date_edit)
        form.addRow("Matched Policy Tier:", self.tier_info_lbl)
        form.addRow("Cancellation Charge:", self.charge_spin)
        form.addRow("Note:", self.note_edit)
        layout.addLayout(form)

        self._recompute()
        if current_charge > 0:
            self.charge_spin.setValue(current_charge)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("Close", self)
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QtWidgets.QPushButton("Apply Cancellation Charge", self)
        apply_btn.setProperty("variant", "primary")
        apply_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(apply_btn)
        layout.addLayout(btns)

    def _recompute(self) -> None:
        res = calculate_cancellation_charge(
            self._base_amount,
            self._arrival_iso,
            self.cancel_date_edit.date().toString("yyyy-MM-dd"),
            self._tiers,
        )
        self.tier_info_lbl.setText(
            f"{res['days_before']} day(s) before arrival — {res['tier_label']}"
        )
        self.charge_spin.setValue(float(res["charge_amount"]))

    def get_result(self) -> tuple[float, str]:
        return (self.charge_spin.value(), self.note_edit.text().strip())


class MergeCustomersDialog(QtWidgets.QDialog):
    """Find and merge duplicate customer records."""

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Merge Duplicate Customers")
        self.resize(620, 420)
        self.merged_any = False

        layout = QtWidgets.QVBoxLayout(self)
        info = QtWidgets.QLabel(
            "Customers sharing the same phone number or name are grouped below. "
            "Select which master record to keep and click Merge All Groups.",
            self,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.groups_list = QtWidgets.QListWidget(self)
        layout.addWidget(self.groups_list, 1)

        self._groups = self.db.find_duplicate_customers()
        self._group_choices: list[tuple[int, list[int]]] = []
        for grp in self._groups:
            keep = grp[0]
            others = [c["id"] for c in grp[1:]]
            self._group_choices.append((int(keep["id"]), [int(x) for x in others]))
            summary = "  |  ".join(
                f"#{c['id']} {c['name']} ({c.get('contact') or 'no phone'}, {c.get('bill_count', 0)} bills)"
                for c in grp
            )
            self.groups_list.addItem(f"Keep #{keep['id']} '{keep['name']}':  {summary}")

        if not self._groups:
            self.groups_list.addItem("No duplicate customers detected.")

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        close_btn = QtWidgets.QPushButton("Close", self)
        close_btn.clicked.connect(self.reject)
        self.merge_btn = QtWidgets.QPushButton("Merge Duplicate Groups", self)
        self.merge_btn.setProperty("variant", "primary")
        self.merge_btn.setEnabled(bool(self._groups))
        self.merge_btn.clicked.connect(self._on_merge)
        btns.addWidget(close_btn)
        btns.addWidget(self.merge_btn)
        layout.addLayout(btns)

    def _on_merge(self) -> None:
        for keep_id, other_ids in self._group_choices:
            self.db.merge_customers(keep_id, other_ids)
        self.merged_any = True
        show_info(self, "Merge Complete", f"Merged {len(self._group_choices)} duplicate group(s).")
        self.accept()
