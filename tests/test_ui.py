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
