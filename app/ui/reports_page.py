"""Reports & Analytics screen covering Revenue, GST B2B/B2C & Slabs, Payment Modes, and Exports."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from app.db import Database
from app.exporter import export_report_section_to_csv, export_reports_to_excel
from app.ui.widgets import (
    NoWheelComboBox,
    NoWheelDateEdit,
    RevenueBarChartWidget,
    SectionCard,
    StatCard,
    show_error,
    show_info,
)
from app.utils import format_display_date, format_inr, get_financial_year_range


class ReportsPage(QtWidgets.QWidget):
    """Comprehensive financial, GST, collections, and outstanding reports."""

    def __init__(self, db: Database, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self._last_data: dict[str, Any] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QtWidgets.QHBoxLayout()
        title_box = QtWidgets.QVBoxLayout()
        title_box.setSpacing(2)
        title = QtWidgets.QLabel("Reports & GST Analytics", self)
        title.setProperty("pageTitle", True)
        sub = QtWidgets.QLabel(
            "Analyze revenue, B2B/B2C GST slabs, payment collections, and customer balances.",
            self,
        )
        sub.setProperty("pageSubtitle", True)
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch(1)

        export_csv_btn = QtWidgets.QPushButton("Export Active Tab CSV", self)
        export_csv_btn.clicked.connect(self._on_export_csv)
        export_xlsx_btn = QtWidgets.QPushButton("Export All Reports (.xlsx)", self)
        export_xlsx_btn.setProperty("variant", "primary")
        export_xlsx_btn.clicked.connect(self._on_export_excel)

        header.addWidget(export_csv_btn)
        header.addWidget(export_xlsx_btn)
        root.addLayout(header)

        # Filters card
        filter_bar = QtWidgets.QHBoxLayout()
        filter_bar.setSpacing(10)

        self.preset_combo = NoWheelComboBox(self)
        self.preset_combo.addItem("This Financial Year (Apr-Mar)", "this_fy")
        self.preset_combo.addItem("Last Financial Year", "last_fy")
        self.preset_combo.addItem("This Month", "this_month")
        self.preset_combo.addItem("Last Month", "last_month")
        self.preset_combo.addItem("All Time", "all")
        self.preset_combo.addItem("Custom Date Range", "custom")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        self.from_edit = NoWheelDateEdit(self)
        self.from_edit.setCalendarPopup(True)
        self.from_edit.setDisplayFormat("dd-MM-yyyy")
        self.from_edit.dateChanged.connect(self._on_custom_date_changed)

        self.to_edit = NoWheelDateEdit(self)
        self.to_edit.setCalendarPopup(True)
        self.to_edit.setDisplayFormat("dd-MM-yyyy")
        self.to_edit.dateChanged.connect(self._on_custom_date_changed)

        refresh_btn = QtWidgets.QPushButton("Apply / Refresh", self)
        refresh_btn.clicked.connect(self.refresh)

        filter_bar.addWidget(QtWidgets.QLabel("Period:", self))
        filter_bar.addWidget(self.preset_combo)
        filter_bar.addWidget(QtWidgets.QLabel("From:", self))
        filter_bar.addWidget(self.from_edit)
        filter_bar.addWidget(QtWidgets.QLabel("To:", self))
        filter_bar.addWidget(self.to_edit)
        filter_bar.addWidget(refresh_btn)
        filter_bar.addStretch(1)
        root.addLayout(filter_bar)

        # KPI Row
        kpi_row = QtWidgets.QHBoxLayout()
        kpi_row.setSpacing(12)
        self.billed_card = StatCard("Total Billed", "#2563EB", self)
        self.collected_card = StatCard("Collected", "#059669", self)
        self.due_card = StatCard("Outstanding Due", "#DC2626", self)
        self.gst_card = StatCard("Total GST (CGST + SGST)", "#7C3AED", self)
        kpi_row.addWidget(self.billed_card, 1)
        kpi_row.addWidget(self.collected_card, 1)
        kpi_row.addWidget(self.due_card, 1)
        kpi_row.addWidget(self.gst_card, 1)
        root.addLayout(kpi_row)

        # Chart card
        chart_card = SectionCard("Revenue Chart", self)
        chart_ctrl = QtWidgets.QHBoxLayout()
        self.chart_mode_combo = NoWheelComboBox(self)
        self.chart_mode_combo.addItem("Daily Revenue (Recent 14 Active Days)", "daily")
        self.chart_mode_combo.addItem("Monthly Revenue", "monthly")
        self.chart_mode_combo.currentIndexChanged.connect(self._refresh_chart)
        chart_ctrl.addWidget(QtWidgets.QLabel("View:", self))
        chart_ctrl.addWidget(self.chart_mode_combo)
        chart_ctrl.addStretch(1)
        chart_card.main_layout.addLayout(chart_ctrl)

        self.chart_widget = RevenueBarChartWidget("#2563EB", self)
        chart_card.main_layout.addWidget(self.chart_widget)
        root.addWidget(chart_card)

        # Breakdown Tabs
        self.tabs = QtWidgets.QTabWidget(self)

        # Tab 1: GST Summary
        gst_tab = QtWidgets.QWidget(self)
        gst_lay = QtWidgets.QVBoxLayout(gst_tab)
        gst_lay.setSpacing(10)
        b2b_lbl = QtWidgets.QLabel("B2B vs B2C Summary", gst_tab)
        b2b_lbl.setProperty("sectionTitle", True)
        self.b2b_table = self._make_table(
            ["Segment", "Bills", "Taxable Amt", "CGST", "SGST", "Total GST", "Grand Total"]
        )
        self.b2b_table.setMaximumHeight(120)
        slab_lbl = QtWidgets.QLabel("GST Breakdown by Rate Slab", gst_tab)
        slab_lbl.setProperty("sectionTitle", True)
        self.gst_rate_table = self._make_table(
            ["Total GST %", "Line Items", "Taxable Amt", "CGST", "SGST", "Total Tax"]
        )
        gst_lay.addWidget(b2b_lbl)
        gst_lay.addWidget(self.b2b_table)
        gst_lay.addWidget(slab_lbl)
        gst_lay.addWidget(self.gst_rate_table, 1)
        self.tabs.addTab(gst_tab, "GST Summary")

        # Tab 2: Collections by Mode
        modes_tab = QtWidgets.QWidget(self)
        modes_lay = QtWidgets.QVBoxLayout(modes_tab)
        self.modes_table = self._make_table(["Payment Mode", "Transactions", "Amount Collected"])
        modes_lay.addWidget(self.modes_table, 1)
        self.tabs.addTab(modes_tab, "Collections by Mode")

        # Tab 3: Outstanding by Customer
        out_tab = QtWidgets.QWidget(self)
        out_lay = QtWidgets.QVBoxLayout(out_tab)
        self.outstanding_table = self._make_table(
            ["Guest Name", "Contact", "Bills", "Total Billed", "Total Paid", "Balance Due"]
        )
        out_lay.addWidget(self.outstanding_table, 1)
        self.tabs.addTab(out_tab, "Outstanding by Customer")

        # Tab 4: Daily & Monthly Breakdown
        trend_tab = QtWidgets.QWidget(self)
        trend_lay = QtWidgets.QVBoxLayout(trend_tab)
        self.trend_table = self._make_table(["Granularity", "Period", "Grand Total"])
        trend_lay.addWidget(self.trend_table, 1)
        self.tabs.addTab(trend_tab, "Daily / Monthly Summary")

        root.addWidget(self.tabs, 1)

        # Initialize dates from default preset
        self._apply_preset_dates("this_fy")

    def _make_table(self, headers: list[str]) -> QtWidgets.QTableWidget:
        tbl = QtWidgets.QTableWidget(0, len(headers), self)
        tbl.setHorizontalHeaderLabels(headers)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        return tbl

    def _apply_preset_dates(self, preset: str) -> None:
        today = date.today()
        d_from = ""
        d_to = ""
        if preset == "this_fy":
            d_from, d_to = get_financial_year_range(today)
        elif preset == "last_fy":
            prev_ref = date(today.year - 1, today.month, min(today.day, 28))
            d_from, d_to = get_financial_year_range(prev_ref)
        elif preset == "this_month":
            d_from = today.replace(day=1).isoformat()
            d_to = today.isoformat()
        elif preset == "last_month":
            first_this = today.replace(day=1)
            last_prev = first_this - timedelta(days=1)
            d_from = last_prev.replace(day=1).isoformat()
            d_to = last_prev.isoformat()
        elif preset == "all":
            self.from_edit.setEnabled(False)
            self.to_edit.setEnabled(False)
            return

        self.from_edit.setEnabled(True)
        self.to_edit.setEnabled(True)
        if d_from and d_to:
            self.from_edit.blockSignals(True)
            self.to_edit.blockSignals(True)
            self.from_edit.setDate(QtCore.QDate.fromString(d_from, "yyyy-MM-dd"))
            self.to_edit.setDate(QtCore.QDate.fromString(d_to, "yyyy-MM-dd"))
            self.from_edit.blockSignals(False)
            self.to_edit.blockSignals(False)

    def _on_preset_changed(self) -> None:
        preset = self.preset_combo.currentData() or "this_fy"
        self._apply_preset_dates(preset)
        self.refresh()

    def _on_custom_date_changed(self) -> None:
        if self.preset_combo.currentData() != "custom":
            idx = self.preset_combo.findData("custom")
            if idx >= 0:
                self.preset_combo.blockSignals(True)
                self.preset_combo.setCurrentIndex(idx)
                self.preset_combo.blockSignals(False)
        self.refresh()

    def _current_date_range(self) -> tuple[str, str]:
        if (self.preset_combo.currentData() or "") == "all":
            return "", ""
        return (
            self.from_edit.date().toString("yyyy-MM-dd"),
            self.to_edit.date().toString("yyyy-MM-dd"),
        )

    def refresh(self) -> None:
        d_from, d_to = self._current_date_range()
        data = self.db.get_reports_data(date_from=d_from, date_to=d_to)
        self._last_data = data

        rev = data["revenue_summary"]
        self.billed_card.set_data(
            f"₹ {format_inr(rev['grand_total'])}",
            f"{rev['bill_count']} active bill(s)",
        )
        self.collected_card.set_data(
            f"₹ {format_inr(rev['total_collected'])}",
            f"Before Tax: ₹ {format_inr(rev['before_tax'])}",
        )
        self.due_card.set_data(
            f"₹ {format_inr(rev['outstanding_balance'])}",
            f"{len(data['outstanding_by_customer'])} customer(s) with dues",
        )
        self.gst_card.set_data(
            f"₹ {format_inr(rev['total_gst'])}",
            f"CGST ₹ {format_inr(rev['total_cgst'])} | SGST ₹ {format_inr(rev['total_sgst'])}",
        )

        self._refresh_chart()
        self._fill_b2b(data["b2b_b2c"])
        self._fill_gst_rates(data["gst_by_rate"])
        self._fill_modes(data["collections_by_mode"])
        self._fill_outstanding(data["outstanding_by_customer"])
        self._fill_trends(data["daily_series"], data["monthly_series"])

    def _refresh_chart(self) -> None:
        if not self._last_data:
            self.chart_widget.set_data([])
            return
        mode = self.chart_mode_combo.currentData() or "daily"
        if mode == "monthly":
            series = [
                (str(per), float(tot))
                for per, tot in self._last_data.get("monthly_series", [])
            ]
        else:
            daily = self._last_data.get("daily_series", [])[-14:]
            series = [(format_display_date(str(per))[:5], float(tot)) for per, tot in daily]
        self.chart_widget.set_data(series)

    @staticmethod
    def _num_item(value: float, align_right: bool = True) -> QtWidgets.QTableWidgetItem:
        it = QtWidgets.QTableWidgetItem(f"₹ {format_inr(value)}")
        if align_right:
            it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        return it

    def _fill_b2b(self, rows: list[dict[str, Any]]) -> None:
        self.b2b_table.setRowCount(0)
        for idx, r in enumerate(rows):
            self.b2b_table.insertRow(idx)
            self.b2b_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(r["segment"]))
            cnt_it = QtWidgets.QTableWidgetItem(str(r["bills_count"]))
            cnt_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.b2b_table.setItem(idx, 1, cnt_it)
            self.b2b_table.setItem(idx, 2, self._num_item(r["taxable_amount"]))
            self.b2b_table.setItem(idx, 3, self._num_item(r["cgst_amount"]))
            self.b2b_table.setItem(idx, 4, self._num_item(r["sgst_amount"]))
            self.b2b_table.setItem(idx, 5, self._num_item(r["gst_amount"]))
            self.b2b_table.setItem(idx, 6, self._num_item(r["grand_total"]))

    def _fill_gst_rates(self, rows: list[dict[str, Any]]) -> None:
        self.gst_rate_table.setRowCount(0)
        for idx, r in enumerate(rows):
            self.gst_rate_table.insertRow(idx)
            pct_it = QtWidgets.QTableWidgetItem(f"{float(r['gst_pct']):.2f}%")
            pct_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.gst_rate_table.setItem(idx, 0, pct_it)
            cnt_it = QtWidgets.QTableWidgetItem(str(r["line_count"]))
            cnt_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.gst_rate_table.setItem(idx, 1, cnt_it)
            self.gst_rate_table.setItem(idx, 2, self._num_item(r["taxable_amount"]))
            self.gst_rate_table.setItem(idx, 3, self._num_item(r["cgst_amount"]))
            self.gst_rate_table.setItem(idx, 4, self._num_item(r["sgst_amount"]))
            self.gst_rate_table.setItem(idx, 5, self._num_item(r["total_gst"]))

    def _fill_modes(self, rows: list[dict[str, Any]]) -> None:
        self.modes_table.setRowCount(0)
        for idx, r in enumerate(rows):
            self.modes_table.insertRow(idx)
            self.modes_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(r["payment_type"]))
            tx_it = QtWidgets.QTableWidgetItem(str(r["payment_count"]))
            tx_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.modes_table.setItem(idx, 1, tx_it)
            self.modes_table.setItem(idx, 2, self._num_item(r["total_amount"]))

    def _fill_outstanding(self, rows: list[dict[str, Any]]) -> None:
        self.outstanding_table.setRowCount(0)
        for idx, r in enumerate(rows):
            self.outstanding_table.insertRow(idx)
            self.outstanding_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(r["guest_name"]))
            self.outstanding_table.setItem(idx, 1, QtWidgets.QTableWidgetItem(r.get("guest_contact", "")))
            c_it = QtWidgets.QTableWidgetItem(str(r["bill_count"]))
            c_it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.outstanding_table.setItem(idx, 2, c_it)
            self.outstanding_table.setItem(idx, 3, self._num_item(r["total_billed"]))
            self.outstanding_table.setItem(idx, 4, self._num_item(r["total_paid"]))
            due_it = self._num_item(r["balance_due"])
            due_it.setForeground(QtGui.QColor("#B91C1C"))
            self.outstanding_table.setItem(idx, 5, due_it)

    def _fill_trends(self, daily: list[tuple[str, float]], monthly: list[tuple[str, float]]) -> None:
        self.trend_table.setRowCount(0)
        combined = [("Daily", per, tot) for per, tot in daily] + [
            ("Monthly", per, tot) for per, tot in monthly
        ]
        for idx, (gran, per, tot) in enumerate(combined):
            self.trend_table.insertRow(idx)
            self.trend_table.setItem(idx, 0, QtWidgets.QTableWidgetItem(gran))
            disp_per = format_display_date(per) if gran == "Daily" else per
            self.trend_table.setItem(idx, 1, QtWidgets.QTableWidgetItem(disp_per))
            self.trend_table.setItem(idx, 2, self._num_item(tot))

    def _on_export_excel(self) -> None:
        if not self._last_data:
            self.refresh()
        d_from, d_to = self._current_date_range()
        period_lbl = f"{d_from} to {d_to}" if d_from and d_to else "All Time"
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Reports to Excel",
            f"hotel_reports_{datetime.now().strftime('%Y%m%d')}.xlsx",
            "Excel Workbook (*.xlsx)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".xlsx"):
            dest += ".xlsx"
        export_reports_to_excel(self._last_data, Path(dest), period_label=period_lbl)
        show_info(self, "Report Exported", f"Analytics report saved to:\n{dest}")

    def _on_export_csv(self) -> None:
        tab_idx = self.tabs.currentIndex()
        tbl_map = {
            0: ("gst_by_rate", self.gst_rate_table),
            1: ("collections_by_mode", self.modes_table),
            2: ("outstanding_customers", self.outstanding_table),
            3: ("revenue_trend", self.trend_table),
        }
        slug, tbl = tbl_map.get(tab_idx, ("report", self.gst_rate_table))
        if tbl.rowCount() == 0:
            show_error(self, "Nothing to Export", "No rows available in this report tab.")
            return
        headers = [tbl.horizontalHeaderItem(c).text() for c in range(tbl.columnCount())]
        rows = [
            [
                tbl.item(r, c).text() if tbl.item(r, c) else ""
                for c in range(tbl.columnCount())
            ]
            for r in range(tbl.rowCount())
        ]
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Report Table to CSV",
            f"{slug}_{datetime.now().strftime('%Y%m%d')}.csv",
            "CSV File (*.csv)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".csv"):
            dest += ".csv"
        export_report_section_to_csv(headers, rows, Path(dest))
        show_info(self, "CSV Exported", f"Exported {len(rows)} row(s) to:\n{dest}")
