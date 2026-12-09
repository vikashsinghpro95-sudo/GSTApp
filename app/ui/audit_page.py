"""Audit log viewer screen showing who/when/what for sensitive and billing operations."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from app.db import Database
from app.ui.widgets import NoWheelComboBox, SectionCard


class AuditLogPage(QtWidgets.QWidget):
    """Chronological audit trail of bill edits, cancellations, deletes, settings, and backups."""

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
        title = QtWidgets.QLabel("Audit Log", self)
        title.setProperty("pageTitle", True)
        sub = QtWidgets.QLabel(
            "Track creations, edits, cancellations, deletions, restorations, settings changes, and backup imports.",
            self,
        )
        sub.setProperty("pageSubtitle", True)
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch(1)
        root.addLayout(header)

        card = SectionCard("", self)
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(QtWidgets.QLabel("Filter Action:", self))

        self.action_combo = NoWheelComboBox(self)
        actions = [
            ("All Actions", "all"),
            ("Create Bill", "create_bill"),
            ("Edit Bill", "edit_bill"),
            ("Cancel Bill", "cancel_bill"),
            ("Add Payment", "add_payment"),
            ("Move Bill to Recycle Bin", "delete_bill"),
            ("Restore Bill", "restore_bill"),
            ("Permanent Delete Bill", "permanent_delete_bill"),
            ("Settings Change", "settings_change"),
            ("Import Backup", "import_backup"),
            ("Delete Customer", "delete_customer"),
            ("Merge Customers", "merge_customers"),
        ]
        for label, key in actions:
            self.action_combo.addItem(label, key)
        self.action_combo.currentIndexChanged.connect(self.refresh)

        refresh_btn = QtWidgets.QPushButton("Refresh", self)
        refresh_btn.clicked.connect(self.refresh)

        toolbar.addWidget(self.action_combo)
        toolbar.addWidget(refresh_btn)
        toolbar.addStretch(1)
        card.main_layout.addLayout(toolbar)

        self.table = QtWidgets.QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(
            ["Timestamp", "Role", "Action", "Entity", "ID", "Details"]
        )
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QtWidgets.QHeaderView.ResizeMode.Stretch)
        card.main_layout.addWidget(self.table, 1)

        self.count_lbl = QtWidgets.QLabel("0 audit event(s)", self)
        self.count_lbl.setProperty("mutedLabel", True)
        card.main_layout.addWidget(self.count_lbl)

        root.addWidget(card, 1)

    def refresh(self) -> None:
        action_key = self.action_combo.currentData() or "all"
        logs = self.db.list_audit_logs(limit=400, action_filter=action_key)
        self.table.setRowCount(0)
        for idx, row in enumerate(logs):
            self.table.insertRow(idx)
            ts = str(row.get("created_at", "")).replace("T", " ")[:19]
            self.table.setItem(idx, 0, QtWidgets.QTableWidgetItem(ts))
            self.table.setItem(idx, 1, QtWidgets.QTableWidgetItem(row.get("actor_role", "Owner")))
            self.table.setItem(idx, 2, QtWidgets.QTableWidgetItem(row.get("action", "")))
            self.table.setItem(idx, 3, QtWidgets.QTableWidgetItem(row.get("entity_type", "")))
            id_it = QtWidgets.QTableWidgetItem(row.get("entity_id", ""))
            id_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(idx, 4, id_it)
            self.table.setItem(idx, 5, QtWidgets.QTableWidgetItem(row.get("summary", "")))
        self.count_lbl.setText(f"{len(logs)} audit event(s)")
