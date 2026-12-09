"""Dashboard screen showing KPIs, Today's Arrivals/Check-outs, In-house guests, 7-day chart, and Backup status."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.ui.widgets import RevenueBarChartWidget, SectionCard, StatCard
from app.utils import format_display_date, format_inr


class DashboardPage(QtWidgets.QWidget):
    """Overview screen with KPI cards, 7-day revenue chart, arrivals/checkouts, pending dues, and backup health."""

    new_bill_requested = QtCore.Signal()
    edit_bill_requested = QtCore.Signal(int)
    open_bills_requested = QtCore.Signal()

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)

        content = QtWidgets.QWidget(scroll)
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(14)

        # Header
        header = QtWidgets.QHBoxLayout()
        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Dashboard", self)
        title.setProperty("pageTitle", True)
        self.subtitle_lbl = QtWidgets.QLabel("", self)
        self.subtitle_lbl.setProperty("pageSubtitle", True)
        title_box.addWidget(title)
        title_box.addWidget(self.subtitle_lbl)

        header.addLayout(title_box)
        header.addStretch(1)

        view_all_btn = QtWidgets.QPushButton("View All Bills", self)
        view_all_btn.clicked.connect(self.open_bills_requested.emit)
        new_btn = QtWidgets.QPushButton("+ New Bill (Ctrl+N)", self)
        new_btn.setProperty("variant", "primary")
        new_btn.clicked.connect(self.new_bill_requested.emit)

        header.addWidget(view_all_btn)
        header.addWidget(new_btn)
        root.addLayout(header)

        # KPI Cards Grid (3x2)
        kpi_grid = QtWidgets.QGridLayout()
        kpi_grid.setSpacing(12)

        self.arrivals_card = StatCard("Today's Arrivals", "#2563EB", self)
        self.checkouts_card = StatCard("Today's Check-outs", "#0EA5E9", self)
        self.inhouse_card = StatCard("In-House Guests", "#7C3AED", self)
        self.billed_card = StatCard("This Month Billed", "#059669", self)
        self.pending_card = StatCard("Pending Balance", "#DC2626", self)
        self.backup_card = StatCard("Backup & Integrity", "#0F766E", self)

        kpi_grid.addWidget(self.arrivals_card, 0, 0)
        kpi_grid.addWidget(self.checkouts_card, 0, 1)
        kpi_grid.addWidget(self.inhouse_card, 0, 2)
        kpi_grid.addWidget(self.billed_card, 1, 0)
        kpi_grid.addWidget(self.pending_card, 1, 1)
        kpi_grid.addWidget(self.backup_card, 1, 2)
        root.addLayout(kpi_grid)

        # 7-Day Revenue Chart Card
        chart_card = SectionCard("Last 7 Days Revenue", self)
        self.revenue_chart = RevenueBarChartWidget("#2563EB", self)
        self.revenue_chart.setMinimumHeight(175)
        chart_card.main_layout.addWidget(self.revenue_chart)
        root.addWidget(chart_card)

        # Actionable Tables Row 1: Arrivals & Check-outs
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(14)

        arrivals_card = SectionCard("Today's Arrivals", self)
        self.arrivals_table = self._create_table(
            ["Invoice No", "Guest Name", "Rooms", "Persons", "Balance Due"]
        )
        self.arrivals_table.setMinimumHeight(190)
        self.arrivals_table.cellDoubleClicked.connect(
            lambda r, _c: self._emit_table_bill(self.arrivals_table, r)
        )
        arrivals_card.main_layout.addWidget(self.arrivals_table, 1)
        arrivals_hint = QtWidgets.QLabel("Double-click any booking to open and edit.", self)
        arrivals_hint.setProperty("mutedLabel", True)
        arrivals_card.main_layout.addWidget(arrivals_hint)

        checkouts_card = SectionCard("Today's Check-outs", self)
        self.checkouts_table = self._create_table(
            ["Invoice No", "Guest Name", "Rooms", "Status", "Balance Due"]
        )
        self.checkouts_table.setMinimumHeight(190)
        self.checkouts_table.cellDoubleClicked.connect(
            lambda r, _c: self._emit_table_bill(self.checkouts_table, r)
        )
        checkouts_card.main_layout.addWidget(self.checkouts_table, 1)
        co_hint = QtWidgets.QLabel("Departures scheduled today. Double-click to settle.", self)
        co_hint.setProperty("mutedLabel", True)
        checkouts_card.main_layout.addWidget(co_hint)

        row1.addWidget(arrivals_card, 1)
        row1.addWidget(checkouts_card, 1)
        root.addLayout(row1)

        # Pending Balance Table
        pending_card = SectionCard("Pending Balances", self)
        self.pending_table = self._create_table(
            ["Invoice No", "Guest Name", "Arrival", "Grand Total", "Balance Due"]
        )
        self.pending_table.setMinimumHeight(190)
        self.pending_table.cellDoubleClicked.connect(
            lambda r, _c: self._emit_table_bill(self.pending_table, r)
        )
        pending_card.main_layout.addWidget(self.pending_table, 1)
        pending_hint = QtWidgets.QLabel("Double-click a bill to record a payment or view voucher.", self)
        pending_hint.setProperty("mutedLabel", True)
        pending_card.main_layout.addWidget(pending_hint)
        root.addWidget(pending_card)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

    def _create_table(self, headers: list[str]) -> QtWidgets.QTableWidget:
        tbl = QtWidgets.QTableWidget(0, len(headers), self)
        tbl.setHorizontalHeaderLabels(headers)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        if len(headers) > 2 and headers[2] == "Rooms":
            hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        return tbl

    def _emit_table_bill(self, table: QtWidgets.QTableWidget, row: int) -> None:
        item = table.item(row, 0)
        if item:
            bill_id = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if isinstance(bill_id, int):
                self.edit_bill_requested.emit(bill_id)

    def refresh(self) -> None:
        summary = self.db.get_dashboard_summary()
        today_disp = format_display_date(summary["today_date"])
        self.subtitle_lbl.setText(f"Overview for {today_disp}")

        arr_count = summary["todays_arrivals_count"]
        self.arrivals_card.set_data(
            str(arr_count),
            "Check-in scheduled today" if arr_count == 1 else "Check-ins scheduled today",
        )
        co_count = summary["todays_checkouts_count"]
        self.checkouts_card.set_data(
            str(co_count),
            "Departure scheduled today" if co_count == 1 else "Departures scheduled today",
        )
        ih_count = summary["in_house_count"]
        self.inhouse_card.set_data(
            str(ih_count),
            "Active stay(s) today (excl. checked-out/cancelled)",
        )
        self.billed_card.set_data(
            f"₹ {format_inr(summary['this_month_billed'])}",
            f"Collected this mo: ₹ {format_inr(summary['this_month_collected'])} | All-time: ₹ {format_inr(summary['total_billed'])}",
        )
        self.pending_card.set_data(
            f"₹ {format_inr(summary['pending_balance'])}",
            f"{summary['pending_count']} bill(s) with balance due",
        )

        bk_count = summary["backup_count"]
        latest_bk = summary.get("latest_backup") or "None yet"
        integ = summary.get("integrity_status") or "Not checked"
        sec_dir = summary.get("secondary_backup_dir") or ""
        sec_note = " | Mirror ON" if sec_dir else ""
        self.backup_card.set_data(
            f"{bk_count} backup(s)",
            f"Integrity: {integ} | Latest: {latest_bk}{sec_note}",
        )

        chart_bars = [
            (str(lbl), float(val))
            for lbl, val in summary.get("seven_day_revenue", [])
        ]
        self.revenue_chart.set_data(chart_bars)

        self._populate_arrivals(summary["todays_arrivals"])
        self._populate_checkouts(summary["todays_checkouts"])
        self._populate_pending(summary["pending_bills"])

    def _populate_arrivals(self, rows: list[dict]) -> None:
        self.arrivals_table.setRowCount(0)
        if not rows:
            self.arrivals_table.setRowCount(1)
            item = QtWidgets.QTableWidgetItem("No arrivals scheduled for today.")
            item.setForeground(QtGui.QColor("#64748B"))
            item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.arrivals_table.setItem(0, 0, item)
            self.arrivals_table.setSpan(0, 0, 1, 5)
            return

        for r_idx, b in enumerate(rows):
            self.arrivals_table.insertRow(r_idx)
            inv_item = QtWidgets.QTableWidgetItem(b["invoice_no"])
            inv_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(b["id"]))
            inv_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            guest_item = QtWidgets.QTableWidgetItem(b["guest_name"])
            rooms_item = QtWidgets.QTableWidgetItem(b.get("room_summary") or "-")
            pers_item = QtWidgets.QTableWidgetItem(str(b.get("total_persons", 1)))
            pers_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            bal = float(b.get("balance_due", 0.0))
            bal_item = QtWidgets.QTableWidgetItem(f"₹ {format_inr(bal)}")
            bal_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            bal_item.setForeground(QtGui.QColor("#B91C1C" if bal > 0.009 else "#047857"))

            self.arrivals_table.setItem(r_idx, 0, inv_item)
            self.arrivals_table.setItem(r_idx, 1, guest_item)
            self.arrivals_table.setItem(r_idx, 2, rooms_item)
            self.arrivals_table.setItem(r_idx, 3, pers_item)
            self.arrivals_table.setItem(r_idx, 4, bal_item)

    def _populate_checkouts(self, rows: list[dict]) -> None:
        self.checkouts_table.setRowCount(0)
        if not rows:
            self.checkouts_table.setRowCount(1)
            item = QtWidgets.QTableWidgetItem("No check-outs scheduled for today.")
            item.setForeground(QtGui.QColor("#64748B"))
            item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.checkouts_table.setItem(0, 0, item)
            self.checkouts_table.setSpan(0, 0, 1, 5)
            return

        for r_idx, b in enumerate(rows):
            self.checkouts_table.insertRow(r_idx)
            inv_item = QtWidgets.QTableWidgetItem(b["invoice_no"])
            inv_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(b["id"]))
            inv_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            guest_item = QtWidgets.QTableWidgetItem(b["guest_name"])
            rooms_item = QtWidgets.QTableWidgetItem(b.get("room_summary") or "-")
            st_item = QtWidgets.QTableWidgetItem(str(b.get("status", "Confirmed")))
            st_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            bal = float(b.get("balance_due", 0.0))
            bal_item = QtWidgets.QTableWidgetItem(f"₹ {format_inr(bal)}")
            bal_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            bal_item.setForeground(QtGui.QColor("#B91C1C" if bal > 0.009 else "#047857"))

            self.checkouts_table.setItem(r_idx, 0, inv_item)
            self.checkouts_table.setItem(r_idx, 1, guest_item)
            self.checkouts_table.setItem(r_idx, 2, rooms_item)
            self.checkouts_table.setItem(r_idx, 3, st_item)
            self.checkouts_table.setItem(r_idx, 4, bal_item)

    def _populate_pending(self, rows: list[dict]) -> None:
        self.pending_table.setRowCount(0)
        if not rows:
            self.pending_table.setRowCount(1)
            item = QtWidgets.QTableWidgetItem("All bills are fully settled.")
            item.setForeground(QtGui.QColor("#047857"))
            item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.pending_table.setItem(0, 0, item)
            self.pending_table.setSpan(0, 0, 1, 5)
            return

        for r_idx, b in enumerate(rows):
            self.pending_table.insertRow(r_idx)
            inv_item = QtWidgets.QTableWidgetItem(b["invoice_no"])
            inv_item.setData(QtCore.Qt.ItemDataRole.UserRole, int(b["id"]))
            inv_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            guest_item = QtWidgets.QTableWidgetItem(b["guest_name"])
            arr_item = QtWidgets.QTableWidgetItem(format_display_date(b["arrival_date"]))
            arr_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            total_item = QtWidgets.QTableWidgetItem(f"₹ {format_inr(float(b['grand_total']))}")
            total_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)

            bal_item = QtWidgets.QTableWidgetItem(f"₹ {format_inr(float(b['balance_due']))}")
            bal_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            bal_item.setForeground(QtGui.QColor("#B91C1C"))
            bal_item.setFont(QtGui.QFont(self.font().family(), -1, QtGui.QFont.Weight.Bold))

            self.pending_table.setItem(r_idx, 0, inv_item)
            self.pending_table.setItem(r_idx, 1, guest_item)
            self.pending_table.setItem(r_idx, 2, arr_item)
            self.pending_table.setItem(r_idx, 3, total_item)
            self.pending_table.setItem(r_idx, 4, bal_item)
