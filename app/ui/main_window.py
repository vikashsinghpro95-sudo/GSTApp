"""Main application window with sidebar navigation and global shortcuts."""

from __future__ import annotations

import logging
import sys

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.ui.audit_page import AuditLogPage
from app.ui.bill_editor_page import BillEditorPage
from app.ui.bills_list_page import BillsListPage
from app.ui.customers_page import CustomersPage
from app.ui.dashboard_page import DashboardPage
from app.ui.reports_page import ReportsPage
from app.ui.settings_page import SettingsPage
from app.ui.widgets import AboutDialog, PinLoginDialog, confirm_action


class MainWindow(QtWidgets.QMainWindow):
    """Primary desktop window hosting Dashboard, Bill Editor, Bills List, Customers, Reports, Audit Log, and Settings."""

    PAGE_DASHBOARD = 0
    PAGE_BILL_EDITOR = 1
    PAGE_BILLS_LIST = 2
    PAGE_CUSTOMERS = 3
    PAGE_REPORTS = 4
    PAGE_AUDIT = 5
    PAGE_SETTINGS = 6

    def __init__(
        self,
        db: Database,
        actor_role: str = "Owner",
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.actor_role = actor_role or "Owner"
        self.setWindowTitle("Hotel Billing Software")
        self.resize(1340, 840)
        self.setMinimumSize(1040, 680)

        self._nav_buttons: dict[int, QtWidgets.QPushButton] = {}
        self._build_ui()
        self._bind_shortcuts()
        self._refresh_branding()
        self.set_actor_role(self.actor_role)
        self._switch_page(self.PAGE_DASHBOARD)

    def _build_ui(self) -> None:
        central = QtWidgets.QWidget(self)
        central.setObjectName("MainContent")
        self.setCentralWidget(central)

        root = QtWidgets.QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar
        sidebar = QtWidgets.QWidget(central)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        sb_layout = QtWidgets.QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 14)
        sb_layout.setSpacing(6)

        self.brand_title = QtWidgets.QLabel("HotelBilling", sidebar)
        self.brand_title.setObjectName("BrandTitle")
        self.brand_title.setWordWrap(True)
        self.brand_sub = QtWidgets.QLabel("Booking & GST Billing", sidebar)
        self.brand_sub.setObjectName("BrandSubtitle")

        sb_layout.addWidget(self.brand_title)
        sb_layout.addWidget(self.brand_sub)
        sb_layout.addSpacing(14)

        nav_items = [
            (self.PAGE_DASHBOARD, "Dashboard"),
            (self.PAGE_BILL_EDITOR, "Bill Creation / Edit"),
            (self.PAGE_BILLS_LIST, "Bills History"),
            (self.PAGE_CUSTOMERS, "Customers"),
            (self.PAGE_REPORTS, "Reports & GST"),
            (self.PAGE_AUDIT, "Audit Log"),
            (self.PAGE_SETTINGS, "Settings"),
        ]
        for idx, label in nav_items:
            btn = QtWidgets.QPushButton(label, sidebar)
            btn.setProperty("navButton", True)
            btn.setProperty("active", False)
            btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, target=idx: self._on_nav_clicked(target))
            sb_layout.addWidget(btn)
            self._nav_buttons[idx] = btn

        sb_layout.addStretch(1)

        self.role_lbl = QtWidgets.QLabel("Active Role: Owner", sidebar)
        self.role_lbl.setStyleSheet(
            "color: #E2E8F0; font-size: 11px; font-weight: 600; background: #1E293B; "
            "border-radius: 6px; padding: 6px 10px;"
        )
        sb_layout.addWidget(self.role_lbl)

        self.switch_user_btn = QtWidgets.QPushButton("Switch User / Lock", sidebar)
        self.switch_user_btn.clicked.connect(self._on_switch_user)
        sb_layout.addWidget(self.switch_user_btn)

        about_btn = QtWidgets.QPushButton("About & Diagnostics", sidebar)
        about_btn.clicked.connect(self._on_about)
        sb_layout.addWidget(about_btn)

        shortcut_hint = QtWidgets.QLabel(
            "Shortcuts:\nCtrl+N  New Bill\nCtrl+S  Save Bill\nCtrl+P  Print Bill", sidebar
        )
        shortcut_hint.setStyleSheet(
            "color: #94A3B8; font-size: 11px; background: #1E293B; border-radius: 6px; padding: 8px 10px;"
        )
        sb_layout.addWidget(shortcut_hint)
        root.addWidget(sidebar)

        # Stacked pages
        self.stack = QtWidgets.QStackedWidget(central)
        self.dashboard_page = DashboardPage(self.db, self.stack)
        self.bill_editor_page = BillEditorPage(self.db, self.stack)
        self.bills_list_page = BillsListPage(self.db, self.stack)
        self.customers_page = CustomersPage(self.db, self.stack)
        self.reports_page = ReportsPage(self.db, self.stack)
        self.audit_page = AuditLogPage(self.db, self.stack)
        self.settings_page = SettingsPage(self.db, self.stack)

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.bill_editor_page)
        self.stack.addWidget(self.bills_list_page)
        self.stack.addWidget(self.customers_page)
        self.stack.addWidget(self.reports_page)
        self.stack.addWidget(self.audit_page)
        self.stack.addWidget(self.settings_page)
        root.addWidget(self.stack, 1)

        # Wire cross-page signals
        self.dashboard_page.new_bill_requested.connect(self.open_new_bill)
        self.dashboard_page.edit_bill_requested.connect(self.open_edit_bill)
        self.dashboard_page.open_bills_requested.connect(lambda: self._switch_page(self.PAGE_BILLS_LIST))

        self.bill_editor_page.bill_saved.connect(self._on_bill_saved)

        self.bills_list_page.new_bill_requested.connect(self.open_new_bill)
        self.bills_list_page.edit_bill_requested.connect(self.open_edit_bill)
        self.bills_list_page.duplicate_bill_requested.connect(self.open_duplicate_bill)
        self.bills_list_page.bills_changed.connect(self._on_bills_changed)

        self.customers_page.data_changed.connect(self.dashboard_page.refresh)

        self.settings_page.settings_saved.connect(self._on_settings_saved)
        self.settings_page.database_restored.connect(self._on_database_restored)

        self.statusBar().showMessage(f"Ready  |  Database: {self.db.db_path}")

    def _bind_shortcuts(self) -> None:
        # Qt maps "Ctrl+..." to Command on macOS; also bind Meta+... on macOS so physical Control works too.
        new_seqs = ["Ctrl+N"]
        save_seqs = ["Ctrl+S"]
        print_seqs = ["Ctrl+P"]
        if sys.platform == "darwin":
            new_seqs.append("Meta+N")
            save_seqs.append("Meta+S")
            print_seqs.append("Meta+P")

        for seq in new_seqs:
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            sc.setContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(self.open_new_bill)

        for seq in save_seqs:
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            sc.setContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(self._trigger_save_shortcut)

        for seq in print_seqs:
            sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
            sc.setContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(self._trigger_print_shortcut)

    def _trigger_save_shortcut(self) -> None:
        current = self.stack.currentIndex()
        if current == self.PAGE_BILL_EDITOR:
            self.bill_editor_page.save_bill()
        elif current == self.PAGE_SETTINGS:
            self.settings_page._on_save()
        else:
            self.statusBar().showMessage("Open a bill to save with Ctrl+S, or press Ctrl+N to create a new bill.", 4000)

    def _trigger_print_shortcut(self) -> None:
        if self.stack.currentIndex() == self.PAGE_BILL_EDITOR:
            self.bill_editor_page.print_bill()
        else:
            self.statusBar().showMessage("Open a bill to print with Ctrl+P.", 3500)

    def _confirm_discard_if_needed(self) -> bool:
        if self.stack.currentIndex() == self.PAGE_BILL_EDITOR and self.bill_editor_page.is_dirty():
            return confirm_action(
                self,
                "Unsaved Bill Changes",
                "You have unsaved changes in the current bill. Leave without saving?",
            )
        return True

    def _on_nav_clicked(self, target_idx: int) -> None:
        if target_idx == self.stack.currentIndex():
            return
        if not self._confirm_discard_if_needed():
            return
        self._switch_page(target_idx)

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for p_idx, btn in self._nav_buttons.items():
            btn.setProperty("active", p_idx == idx)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if idx == self.PAGE_DASHBOARD:
            self.dashboard_page.refresh()
        elif idx == self.PAGE_BILLS_LIST:
            self.bills_list_page.refresh()
        elif idx == self.PAGE_CUSTOMERS:
            self.customers_page.refresh()
        elif idx == self.PAGE_REPORTS:
            self.reports_page.refresh()
        elif idx == self.PAGE_AUDIT:
            self.audit_page.refresh()
        elif idx == self.PAGE_SETTINGS:
            self.settings_page.refresh()

    def set_actor_role(self, role: str) -> None:
        self.actor_role = role or "Owner"
        self.bill_editor_page.set_actor_role(self.actor_role)
        self.bills_list_page.set_actor_role(self.actor_role)
        self.customers_page.set_actor_role(self.actor_role)
        self.settings_page.set_actor_role(self.actor_role)
        self.role_lbl.setText(f"Active Role: {self.actor_role}")
        s = self.db.get_settings()
        pin_ready = bool(str(s.get("owner_pin_hash", "") or "").strip())
        self.switch_user_btn.setVisible(bool(s.get("pin_enabled")) and pin_ready)

    def _on_switch_user(self) -> None:
        dlg = PinLoginDialog(self.db, title="Switch User / Unlock", parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted and dlg.authenticated_role:
            self.set_actor_role(dlg.authenticated_role)
            self.statusBar().showMessage(f"Switched active role to {self.actor_role}.", 4000)

    def _on_about(self) -> None:
        AboutDialog(self.db, parent=self).exec()

    def open_new_bill(self) -> None:
        if not self._confirm_discard_if_needed():
            return
        self.bill_editor_page.load_new_bill()
        self._switch_page(self.PAGE_BILL_EDITOR)
        self.bill_editor_page.guest_name_edit.setFocus()

    def open_edit_bill(self, bill_id: int) -> None:
        if not self._confirm_discard_if_needed():
            return
        self.bill_editor_page.load_bill(bill_id)
        self._switch_page(self.PAGE_BILL_EDITOR)

    def open_duplicate_bill(self, bill_id: int) -> None:
        if not self._confirm_discard_if_needed():
            return
        self.bill_editor_page.load_duplicate_from_bill(bill_id)
        self._switch_page(self.PAGE_BILL_EDITOR)
        self.statusBar().showMessage("Duplicated bill as a new draft. Review Invoice No and press Ctrl+S to save.", 5000)

    def _on_bill_saved(self, _bill_id: int, invoice_no: str) -> None:
        self.dashboard_page.refresh()
        self.bills_list_page.refresh()
        self.customers_page.refresh()
        self.statusBar().showMessage(f"Bill '{invoice_no}' saved successfully.", 5000)

    def _on_bills_changed(self) -> None:
        self.dashboard_page.refresh()
        self.customers_page.refresh()

    def _refresh_branding(self) -> None:
        s = self.db.get_settings()
        hotel = s.get("hotel_name", "").strip() or "HotelBilling"
        self.brand_title.setText(hotel)
        self.setWindowTitle(f"{hotel} — Billing Software")

    def _on_settings_saved(self) -> None:
        self._refresh_branding()
        self.bill_editor_page.refresh_masters()
        self.set_actor_role(self.actor_role)
        self.statusBar().showMessage("Settings saved.", 4000)

    def _on_database_restored(self) -> None:
        self._refresh_branding()
        self.bill_editor_page.load_new_bill()
        self.dashboard_page.refresh()
        self.bills_list_page.refresh()
        self.customers_page.refresh()
        self.reports_page.refresh()
        self.audit_page.refresh()
        self.set_actor_role(self.actor_role)
        self.statusBar().showMessage("Database backup imported and reloaded.", 5000)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._confirm_discard_if_needed():
            event.ignore()
            return
        try:
            self.db.perform_close_backup(keep_last=10)
        except Exception as exc:
            logging.getLogger("HotelBilling").warning("Backup on close failed: %s", exc)
        event.accept()
