"""Offscreen PySide6 UI tests for MainWindow, Bill Editor, autofill, and navigation."""

from __future__ import annotations

from pathlib import Path
import tempfile

from PySide6 import QtCore, QtWidgets

from app.db import Database
from app.pdf_generator import generate_booking_voucher_pdf
from app.ui.main_window import MainWindow
from app.ui.pdf_preview import PdfPreviewDialog
from app.ui.theme import apply_app_theme


def _get_app() -> QtWidgets.QApplication:
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
        apply_app_theme(app)
    return app


def test_bill_editor_calculations_autofill_and_duplicate(tmp_path: Path) -> None:
    app = _get_app()
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    db.load_sample_data(include_sample_bills=False)

    # Seed a saved customer for autofill test
    cid = db.save_customer(
        {
            "name": "Suresh Patel",
            "company": "Patel Industries",
            "gstin": "24AAAAA0000A1Z5",
            "contact": "9825012345",
            "email": "suresh@patel.example",
        }
    )

    win = MainWindow(db)
    win.open_new_bill()
    ed = win.bill_editor_page

    # Empty payments shows "No Payment Received..."
    assert not ed.no_payment_lbl.isHidden()

    # Simulate typing in Contact to trigger autofill suggestions
    ed.guest_contact_edit.setFocus()
    ed.guest_contact_edit.setText("98250")
    ed.guest_contact_edit.textEdited.emit("98250")
    completer = ed.guest_contact_edit.completer()
    assert completer is not None
    assert completer.model().rowCount() == 1

    # Simulate selecting the customer suggestion
    ed._apply_autofill_customer(db.get_customer(cid))
    assert ed.guest_name_edit.text() == "Suresh Patel"
    assert ed.guest_company_edit.text() == "Patel Industries"
    assert ed.guest_gstin_edit.text() == "24AAAAA0000A1Z5"
    assert ed.guest_email_edit.text() == "suresh@patel.example"

    # Change room type on row 0 to Deluxe Room (3500) and set 2 days + extra bed 500
    room_combo = ed.room_table.cellWidget(0, 0)
    assert isinstance(room_combo, QtWidgets.QComboBox)
    room_combo.setCurrentText("Deluxe Room")

    ci_edit = ed.room_table.cellWidget(0, 2)
    co_edit = ed.room_table.cellWidget(0, 3)
    assert isinstance(ci_edit, QtWidgets.QDateTimeEdit)
    assert isinstance(co_edit, QtWidgets.QDateTimeEdit)
    ci_edit.setDateTime(QtCore.QDateTime(QtCore.QDate(2026, 12, 9), QtCore.QTime(12, 0)))
    co_edit.setDateTime(QtCore.QDateTime(QtCore.QDate(2026, 12, 11), QtCore.QTime(10, 0)))

    days_spin = ed.room_table.cellWidget(0, 4)
    assert isinstance(days_spin, QtWidgets.QDoubleSpinBox)
    assert days_spin.value() == 2.0

    bed_amt_spin = ed.room_table.cellWidget(0, 8)
    bed_qty_spin = ed.room_table.cellWidget(0, 7)
    assert isinstance(bed_amt_spin, QtWidgets.QDoubleSpinBox)
    assert isinstance(bed_qty_spin, QtWidgets.QSpinBox)
    bed_amt_spin.setValue(500.0)
    assert bed_qty_spin.value() == 1

    # Test quick-add N rooms, duplicate row, and services/discount
    ed.multi_room_spin.setValue(1)
    ed._on_add_multiple_rooms()
    assert ed.room_table.rowCount() == 2
    btn_rm = ed.room_table.cellWidget(1, 15)
    assert isinstance(btn_rm, QtWidgets.QPushButton)
    ed._remove_room_row_by_widget(btn_rm)
    assert ed.room_table.rowCount() == 1

    assert ed.grand_total_lbl.text() == "₹ 7,875.00"
    assert ed.amount_words_lbl.text() == "Rupees Seven Thousand Eight Hundred Seventy Five Only"

    # Add a payment and check balance updates
    ed._add_payment_row()
    assert ed.no_payment_lbl.isHidden()
    amt_spin = ed.payment_table.cellWidget(0, 2)
    assert isinstance(amt_spin, QtWidgets.QDoubleSpinBox)
    amt_spin.setValue(2875.0)
    assert ed.balance_due_lbl.text() == "₹ 5,000.00"

    # Toggle GST off and verify totals recalculate immediately
    ed.gst_enabled_chk.setChecked(False)
    assert ed.grand_total_lbl.text() == "₹ 7,500.00"
    assert ed.balance_due_lbl.text() == "₹ 4,625.00"
    ed.gst_enabled_chk.setChecked(True)

    # Save bill
    saved_id = ed.save_bill()
    assert saved_id is not None
    assert not ed.is_dirty()

    # Load existing bill back into editor (tests line_data QDateTime loading)
    win.open_new_bill()
    win.open_edit_bill(saved_id)
    assert ed.current_bill_id() == saved_id
    assert ed.grand_total_lbl.text() == "₹ 7,875.00"
    assert ed.balance_due_lbl.text() == "₹ 5,000.00"

    # Duplicate bill into new draft with cleared payments and next invoice no
    win.open_duplicate_bill(saved_id)
    assert ed.current_bill_id() is None
    assert ed.invoice_no_edit.text() == "037-00002"
    assert ed.guest_name_edit.text() == "Suresh Patel"
    assert ed.payment_table.rowCount() == 0
    assert not ed.no_payment_lbl.isHidden()
    assert ed.balance_due_lbl.text() == "₹ 7,875.00"

    # Verify Bills List and Dashboard populated cleanly
    win._switch_page(win.PAGE_BILLS_LIST)
    assert win.bills_list_page.table.rowCount() == 1

    # Soft delete and Recycle Bin restore check via UI
    db.soft_delete_bill(saved_id)
    win.bills_list_page.refresh()
    assert win.bills_list_page.table.rowCount() == 0
    win.bills_list_page.recycle_toggle_btn.setChecked(True)
    assert win.bills_list_page.table.rowCount() == 1
    win.bills_list_page.table.selectRow(0)
    win.bills_list_page._on_restore()
    assert win.bills_list_page.table.rowCount() == 0
    win.bills_list_page.recycle_toggle_btn.setChecked(False)
    assert win.bills_list_page.table.rowCount() == 1

    win._switch_page(win.PAGE_DASHBOARD)
    win._switch_page(win.PAGE_CUSTOMERS)
    assert win.customers_page.table.rowCount() == 1
    win._switch_page(win.PAGE_SETTINGS)

    app.processEvents()
    win.close()


def test_bill_editor_preserves_bill_date_and_preview_cleans_temp_file(tmp_path: Path) -> None:
    app = _get_app()
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    bid = db.save_bill(
        {
            "invoice_no": "037-00501",
            "bill_date": "2025-04-15",
            "guest_name": "Old Invoice Guest",
            "arrival_date": "2025-04-15",
            "departure_date": "2025-04-16",
            "room_lines": [],
            "payments": [],
        }
    )

    win = MainWindow(db)
    win.open_edit_bill(bid)
    payload = win.bill_editor_page.build_bill_payload()
    assert payload["bill_date"] == "2025-04-15"

    # Preview dialog closes QPdfDocument and deletes temp file on close
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tmp_pdf = Path(tf.name)
    generate_booking_voucher_pdf(db.get_bill(bid), db.get_settings(), tmp_pdf)
    assert tmp_pdf.exists()
    dlg = PdfPreviewDialog(tmp_pdf, "test.pdf", parent=win, cleanup_temp=True)
    dlg.accept()
    app.processEvents()
    assert not tmp_pdf.exists()

    win.close()


def test_setup_wizard_and_gstin_state_autofill_extra_bed_rate(tmp_path: Path) -> None:
    from app.ui.setup_wizard import SetupWizard

    app = _get_app()
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    wiz = SetupWizard(db)
    wiz.hotel_name_edit.setText("Wizard Palace")
    wiz.extra_bed_spin.setValue(500.0)
    wiz.room_types_edit.setPlainText("Royal Suite, 6000")
    wiz.meal_plans_edit.setPlainText("CP (Room + Breakfast)")
    wiz.accept()

    s = db.get_settings()
    assert s["setup_completed"] == 1
    assert s["hotel_name"] == "Wizard Palace"
    assert s["extra_bed_rate"] == 500.0

    win = MainWindow(db)
    win.open_new_bill()
    ed = win.bill_editor_page

    # Extra bed qty * days * extra_bed_rate (1 * 1 * 500 = 500)
    bed_qty_spin = ed.room_table.cellWidget(0, 7)
    bed_amt_spin = ed.room_table.cellWidget(0, 8)
    assert isinstance(bed_qty_spin, QtWidgets.QSpinBox)
    assert isinstance(bed_amt_spin, QtWidgets.QDoubleSpinBox)
    bed_qty_spin.setValue(2)
    assert bed_amt_spin.value() == 1000.0

    # Valid GSTIN auto-fills state
    ed.guest_gstin_edit.setText("27AAPFU0939F1ZV")
    assert ed.guest_state_edit.text() == "Maharashtra"
    assert ed.guest_warn_lbl.isHidden()

    # Invalid GSTIN warns without blocking save
    ed.guest_gstin_edit.setText("27AAPFU0939F1ZA")
    assert not ed.guest_warn_lbl.isHidden()
    ed.guest_name_edit.setText("Warn Guest")
    assert ed.save_bill() is not None

    app.processEvents()
    win.close()


def test_phase4_reports_audit_dashboard_bills_sorting_quick_pay_and_staff_role(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("app.ui.settings_page.show_info", lambda *args, **kwargs: None)
    app = _get_app()
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    bid = db.save_bill(
        {
            "invoice_no": "037-00101",
            "guest_name": "Phase Four Guest",
            "arrival_date": QtCore.QDate.currentDate().toString("yyyy-MM-dd"),
            "departure_date": QtCore.QDate.currentDate().toString("yyyy-MM-dd"),
            "room_lines": [
                {
                    "room_type": "Deluxe",
                    "hsn_code": "9963",
                    "checkin_datetime": "2026-12-09 12:00",
                    "checkout_datetime": "2026-12-10 10:00",
                    "days": 1,
                    "rate": 2000.0,
                    "cgst_rate": 2.5,
                    "sgst_rate": 2.5,
                }
            ],
            "payments": [],
        }
    )

    win = MainWindow(db, actor_role="Owner")

    # Dashboard & 7-day chart refresh
    win._switch_page(win.PAGE_DASHBOARD)
    assert win.dashboard_page.checkouts_card.value_label.text() == "1"

    # Bills List sorting & Quick Payment via DB
    win._switch_page(win.PAGE_BILLS_LIST)
    assert win.bills_list_page.table.isSortingEnabled()
    assert win.bills_list_page.table.rowCount() == 1
    db.add_payment_to_bill(
        bid, QtCore.QDate.currentDate().toString("yyyy-MM-dd"), "UPI", 1000.0, actor_role="Owner"
    )
    win.bills_list_page.refresh()
    assert "Paid: ₹ 1,000.00" in win.bills_list_page.summary_lbl.text()

    # Reports & Audit Log pages populate cleanly
    win._switch_page(win.PAGE_REPORTS)
    assert win.reports_page.b2b_table.rowCount() == 1
    assert win.reports_page.modes_table.rowCount() == 1

    win._switch_page(win.PAGE_AUDIT)
    assert win.audit_page.table.rowCount() >= 2

    # Switch to Staff role and verify restricted controls
    win.set_actor_role("Staff")
    assert win.role_lbl.text() == "Active Role: Staff"
    win._switch_page(win.PAGE_BILLS_LIST)
    win.bills_list_page.table.selectRow(0)
    assert not win.bills_list_page.delete_btn.isEnabled()

    win._switch_page(win.PAGE_SETTINGS)
    assert not win.settings_page.save_btn.isEnabled()
    assert not win.settings_page.import_btn.isEnabled()
    assert win.settings_page.terms_mode_combo.currentData() == "auto"

    # Owner updates terms_mode through SettingsPage
    win.set_actor_role("Owner")
    idx_sep = win.settings_page.terms_mode_combo.findData("separate")
    assert idx_sep >= 0
    win.settings_page.terms_mode_combo.setCurrentIndex(idx_sep)
    win.settings_page._on_save()
    assert db.get_settings()["terms_mode"] == "separate"
    win.settings_page.refresh()
    assert win.settings_page.terms_mode_combo.currentData() == "separate"

    # QuickPaymentDialog & PinLoginDialog & AuditLogPage filter
    from app.db import hash_pin
    from app.ui.bills_list_page import QuickPaymentDialog
    from app.ui.widgets import PinLoginDialog

    pay_dlg = QuickPaymentDialog(db.get_bill(bid), parent=win)
    pay_dlg.amount_spin.setValue(250.0)
    p_date, p_mode, p_amt = pay_dlg.get_payment()
    assert p_amt == 250.0 and p_mode == "Cash" and len(p_date) == 10

    s = db.get_settings()
    s["pin_enabled"] = 1
    s["owner_pin_hash"] = hash_pin("8888")
    s["staff_pin_hash"] = hash_pin("2222")
    db.save_settings(s, actor_role="Owner")

    pin_dlg = PinLoginDialog(db, parent=win)
    pin_dlg.pin_edit.setText("0000")
    pin_dlg._on_submit()
    assert pin_dlg.authenticated_role is None
    assert not pin_dlg.err_lbl.isHidden()
    pin_dlg.pin_edit.setText("2222")
    pin_dlg._on_submit()
    assert pin_dlg.authenticated_role == "Staff"

    win._switch_page(win.PAGE_AUDIT)
    idx_add = win.audit_page.action_combo.findData("add_payment")
    assert idx_add >= 0
    win.audit_page.action_combo.setCurrentIndex(idx_add)
    assert win.audit_page.table.rowCount() >= 1

    app.processEvents()
    win.close()


def test_desert_camp_workflow_advance_extrabed_basis_seasons_and_about(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("app.ui.settings_page.show_info", lambda *args, **kwargs: None)
    app = _get_app()
    db = Database(db_path=tmp_path / "data.db", backups_dir=tmp_path / "backups")
    db.replace_room_types([{"name": "Luxury Tent", "default_rate": 5000.0, "hsn_code": "9963"}])
    db.replace_meal_plans(["MAP"])

    win = MainWindow(db)
    win._switch_page(win.PAGE_SETTINGS)
    sp = win.settings_page
    sp.extra_bed_rate_spin.setValue(600.0)
    idx_stay = sp.extra_bed_mode_combo.findData(0)  # Per Stay
    assert idx_stay >= 0
    sp.extra_bed_mode_combo.setCurrentIndex(idx_stay)
    sp._add_season_row("Winter Peak", "Luxury Tent", "2026-12-20", "2026-12-31", 8000.0)
    sp._on_save()

    assert db.get_settings()["extra_bed_per_night"] == 0
    assert len(db.list_seasonal_tariffs()) == 1

    # Open New Bill spanning Dec 18 -> Dec 22 (splits into 2 nights @ 5000 + 2 nights @ 8000)
    win.open_new_bill()
    ed = win.bill_editor_page
    ed.guest_company_edit.setText("Oasis Travels")
    ed.guest_gstin_edit.setText("08AAPFU0939F1ZV")
    assert ed.guest_state_edit.text() == "Rajasthan"
    ed.booker_contact_edit.setText("9820011223")
    ed.booker_email_edit.setText("book@oasis.in")
    ed.guest_name_edit.setText("Karan Singh")
    ed.guest_contact_edit.setText("9811122334")

    ed.arrival_date_edit.setDate(QtCore.QDate(2026, 12, 18))
    ed.departure_date_edit.setDate(QtCore.QDate(2026, 12, 22))
    assert ed.room_table.rowCount() == 2
    r0_rate = ed.room_table.cellWidget(0, 5)
    r1_rate = ed.room_table.cellWidget(1, 5)
    assert isinstance(r0_rate, QtWidgets.QDoubleSpinBox) and r0_rate.value() == 5000.0
    assert isinstance(r1_rate, QtWidgets.QDoubleSpinBox) and r1_rate.value() == 8000.0

    # Per-stay extra bed on row 0: qty=2 * 600 = 1200 (not * 2 nights)
    bed_qty0 = ed.room_table.cellWidget(0, 7)
    bed_amt0 = ed.room_table.cellWidget(0, 8)
    assert isinstance(bed_qty0, QtWidgets.QSpinBox)
    assert isinstance(bed_amt0, QtWidgets.QDoubleSpinBox)
    bed_qty0.setValue(2)
    assert bed_amt0.value() == 1200.0

    # Advance card creates a dated is_advance payment row automatically
    ed.advance_mode_combo.setCurrentText("UPI")
    ed.advance_ref_edit.setText("UTR12345")
    ed.advance_amount_spin.setValue(5000.0)
    assert ed.payment_table.rowCount() == 1
    assert ed.no_payment_lbl.isHidden()

    bid = ed.save_bill()
    assert bid is not None
    saved = db.get_bill(bid)
    assert saved is not None
    assert saved["booker_contact"] == "9820011223"
    assert saved["payments"][0]["reference"] == "UTR12345"
    assert saved["payments"][0]["is_advance"] == 1

    # Reload bill populates Advance fields back
    win.open_edit_bill(bid)
    assert ed.advance_amount_spin.value() == 5000.0
    assert ed.advance_ref_edit.text() == "UTR12345"

    # AboutDialog opens cleanly
    from app.ui.widgets import AboutDialog

    about = AboutDialog(db, parent=win)
    assert "HotelBilling v" in about.windowTitle() or about.layout() is not None
    about.accept()

    app.processEvents()
    win.close()
