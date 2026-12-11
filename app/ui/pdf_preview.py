"""Built-in PDF Preview Dialog and cross-platform OS Print handler."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6 import QtCore, QtGui, QtPrintSupport, QtWidgets

try:
    from PySide6 import QtPdf
    HAS_QT_PDF = True
except Exception:
    QtPdf = None  # type: ignore[assignment]
    HAS_QT_PDF = False


def _cleanup_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def print_pdf_file(
    parent: QtWidgets.QWidget,
    pdf_path: Path,
    job_title: str = "Hotel Booking Voucher",
    delete_after: bool = False,
) -> bool:
    """Print a generated PDF using the native OS print dialog and release file handles."""
    pdf_path = Path(pdf_path)
    if not HAS_QT_PDF:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(pdf_path)))
        return True

    doc = QtPdf.QPdfDocument(parent)
    buf = QtCore.QBuffer(parent)
    try:
        buf.setData(QtCore.QByteArray(pdf_path.read_bytes()))
        buf.open(QtCore.QIODevice.OpenModeFlag.ReadOnly)
        doc.load(buf)
        if doc.error() != QtPdf.QPdfDocument.Error.None_ or doc.pageCount() <= 0:
            doc.close()
            buf.close()
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(pdf_path)))
            return True

        printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
        printer.setDocName(job_title)
        printer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A4))

        dlg = QtPrintSupport.QPrintDialog(printer, parent)
        dlg.setWindowTitle(f"Print - {job_title}")
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return False

        painter = QtGui.QPainter()
        if not painter.begin(printer):
            QtWidgets.QMessageBox.warning(
                parent, "Print Error", "Could not start printing on the selected printer."
            )
            return False

        try:
            page_rect = printer.pageRect(QtPrintSupport.QPrinter.Unit.DevicePixel)
            target_w = max(1, int(page_rect.width()))
            target_h = max(1, int(page_rect.height()))

            for idx in range(doc.pageCount()):
                if idx > 0:
                    printer.newPage()
                img = doc.render(idx, QtCore.QSize(target_w, target_h))
                if not img.isNull():
                    scaled = img.scaled(
                        target_w,
                        target_h,
                        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                        QtCore.Qt.TransformationMode.SmoothTransformation,
                    )
                    x = (target_w - scaled.width()) // 2
                    y = (target_h - scaled.height()) // 2
                    painter.drawImage(x, y, scaled)
        finally:
            painter.end()
        return True
    finally:
        try:
            doc.close()
        except Exception:
            pass
        try:
            buf.close()
        except Exception:
            pass
        if delete_after:
            _cleanup_file(pdf_path)


class PdfPreviewDialog(QtWidgets.QDialog):
    """Scrollable multi-page PDF preview dialog with zoom, Save PDF, and Print actions."""

    def __init__(
        self,
        pdf_path: Path,
        suggested_filename: str,
        parent: QtWidgets.QWidget | None = None,
        cleanup_temp: bool = False,
    ) -> None:
        super().__init__(parent)
        self.pdf_path = Path(pdf_path)
        self.suggested_filename = suggested_filename
        self._cleanup_temp = cleanup_temp
        self._cleaned = False
        self._zoom = 1.25
        self._doc = QtPdf.QPdfDocument(self) if HAS_QT_PDF else None
        self._pdf_buffer: QtCore.QBuffer | None = None

        self.setWindowTitle(f"Preview — {suggested_filename}")
        self.resize(860, 760)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Toolbar
        bar = QtWidgets.QHBoxLayout()
        self.page_info_lbl = QtWidgets.QLabel("Loading PDF...", self)
        self.page_info_lbl.setStyleSheet("font-weight: 600; color: #334155;")

        zoom_out_btn = QtWidgets.QPushButton("Zoom -", self)
        zoom_out_btn.clicked.connect(lambda: self._set_zoom(self._zoom - 0.2))
        zoom_in_btn = QtWidgets.QPushButton("Zoom +", self)
        zoom_in_btn.clicked.connect(lambda: self._set_zoom(self._zoom + 0.2))
        fit_btn = QtWidgets.QPushButton("Reset Zoom", self)
        fit_btn.clicked.connect(lambda: self._set_zoom(1.25))

        save_btn = QtWidgets.QPushButton("Save as PDF...", self)
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(self._on_save_pdf)

        print_btn = QtWidgets.QPushButton("Print...", self)
        print_btn.setProperty("variant", "success")
        print_btn.clicked.connect(self._on_print)

        close_btn = QtWidgets.QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)

        bar.addWidget(self.page_info_lbl)
        bar.addStretch(1)
        bar.addWidget(zoom_out_btn)
        bar.addWidget(fit_btn)
        bar.addWidget(zoom_in_btn)
        bar.addSpacing(10)
        bar.addWidget(save_btn)
        bar.addWidget(print_btn)
        bar.addWidget(close_btn)
        root.addLayout(bar)

        # Scroll area for rendered pages
        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("background-color: #CBD5E1; border-radius: 8px;")

        self.pages_container = QtWidgets.QWidget()
        self.pages_container.setStyleSheet("background-color: #CBD5E1;")
        self.pages_layout = QtWidgets.QVBoxLayout(self.pages_container)
        self.pages_layout.setContentsMargins(20, 20, 20, 20)
        self.pages_layout.setSpacing(18)
        self.pages_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)

        self.scroll.setWidget(self.pages_container)
        root.addWidget(self.scroll, 1)

        self._load_and_render()

    def _release_resources(self) -> None:
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
        if self._pdf_buffer is not None:
            try:
                self._pdf_buffer.close()
            except Exception:
                pass
            self._pdf_buffer = None
        if self._cleanup_temp and not self._cleaned:
            self._cleaned = True
            _cleanup_file(self.pdf_path)

    def done(self, result: int) -> None:
        self._release_resources()
        super().done(result)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._release_resources()
        super().closeEvent(event)

    def _set_zoom(self, new_zoom: float) -> None:
        self._zoom = max(0.6, min(2.5, new_zoom))
        self._render_pages()

    def _load_and_render(self) -> None:
        if not self._doc:
            self.page_info_lbl.setText("Preview unavailable; use Save PDF or Print.")
            return
        try:
            pdf_bytes = self.pdf_path.read_bytes()
        except OSError:
            self.page_info_lbl.setText("Could not load PDF preview.")
            return
        self._pdf_buffer = QtCore.QBuffer(self)
        self._pdf_buffer.setData(QtCore.QByteArray(pdf_bytes))
        self._pdf_buffer.open(QtCore.QIODevice.OpenModeFlag.ReadOnly)
        self._doc.load(self._pdf_buffer)
        if self._doc.error() != QtPdf.QPdfDocument.Error.None_:
            self.page_info_lbl.setText("Could not load PDF preview.")
            return
        self._render_pages()

    def _render_pages(self) -> None:
        while self.pages_layout.count():
            item = self.pages_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self._doc or self._doc.pageCount() <= 0:
            return

        count = self._doc.pageCount()
        self.page_info_lbl.setText(f"{count} Page(s)  |  Zoom {int(round(self._zoom * 100))}%")

        dpr = self.devicePixelRatioF() or 1.0
        for idx in range(count):
            pt_size = self._doc.pagePointSize(idx)
            disp_w = max(200, int(pt_size.width() * self._zoom))
            disp_h = max(200, int(pt_size.height() * self._zoom))
            img = self._doc.render(idx, QtCore.QSize(int(disp_w * dpr), int(disp_h * dpr)))

            pix = QtGui.QPixmap.fromImage(img)
            pix.setDevicePixelRatio(dpr)

            lbl = QtWidgets.QLabel(self.pages_container)
            lbl.setPixmap(pix)
            lbl.setFixedSize(disp_w, disp_h)
            lbl.setStyleSheet("background: #FFFFFF; border: 1px solid #94A3B8;")
            self.pages_layout.addWidget(lbl)

    def _on_save_pdf(self) -> None:
        dest, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Save Booking Voucher PDF",
            self.suggested_filename,
            "PDF Files (*.pdf)",
        )
        if dest:
            if not dest.lower().endswith(".pdf"):
                dest += ".pdf"
            shutil.copy2(self.pdf_path, dest)
            QtWidgets.QMessageBox.information(self, "PDF Saved", f"Saved PDF to:\n{dest}")

    def _on_print(self) -> None:
        print_pdf_file(self, self.pdf_path, self.suggested_filename, delete_after=False)
