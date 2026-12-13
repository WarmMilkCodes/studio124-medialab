"""Studio 124 Media Lab — main window."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import fields
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox,
    QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import delivery, ff, updater
from .config import (APP_NAME, APP_VERSION, Settings, data_dir, find_ffmpeg, fonts_dir,
                     load_settings, resource_dir, save_settings)
from .jobs import Cancelled, Job, JobRunner
from .photos import PhotoOptions

VIDEO_EXTS = "Video (*.mkv *.mp4 *.mov *.avi *.ts *.m2ts *.mpg *.mpeg *.dv *.flv *.wmv);;All files (*)"
AUDIO_EXTS = "Audio (*.wav *.flac *.mp3 *.m4a *.aac *.aiff *.ogg *.mkv *.mp4);;All files (*)"
IMAGE_EXTS = "Images (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"


def open_path(p: str | Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def stylesheet(s: Settings) -> str:
    bg, tx, ac = s.color_bg, s.color_text, s.color_accent
    return f"""
    * {{ font-family: 'DM Sans'; font-size: 10pt; color: {tx}; }}
    QMainWindow, QWidget#root {{ background: {bg}; }}
    QTabWidget::pane {{ border: none; border-top: 1px solid #3a342e; }}
    QTabBar::tab {{ background: transparent; padding: 10px 22px; color: #b9b0a3; border: none;
                    border-bottom: 2px solid transparent; font-size: 10.5pt; }}
    QTabBar::tab:selected {{ color: {tx}; border-bottom: 2px solid {ac}; }}
    QTabBar::tab:hover {{ color: {tx}; }}
    QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {bg}; }}
    QGroupBox {{ background: #24211e; border: 1px solid #36302a; border-radius: 10px; margin-top: 18px;
                 padding: 16px 12px 12px 12px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {ac};
                        font-family: 'Cardo'; font-size: 13pt; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QListWidget, QTableWidget {{
        background: #2c2824; border: 1px solid #3d3731; border-radius: 6px; padding: 5px 8px;
        selection-background-color: {ac}; selection-color: {bg}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ac}; }}
    QComboBox QAbstractItemView {{ background: #2c2824; border: 1px solid #3d3731; }}
    QPushButton {{ background: #34302b; border: 1px solid #45403a; border-radius: 6px; padding: 7px 16px; }}
    QPushButton:hover {{ border-color: {ac}; }}
    QPushButton:disabled {{ color: #6f675d; border-color: #34302b; }}
    QPushButton#primary {{ background: {ac}; color: {bg}; border: none; font-weight: 600; }}
    QPushButton#primary:hover {{ background: #d8b77f; }}
    QPushButton#danger {{ background: #7a3b30; border: none; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #5a534a;
                            background: #2c2824; }}
    QCheckBox::indicator:checked {{ background: {ac}; border-color: {ac}; }}
    QProgressBar {{ background: #2c2824; border: none; border-radius: 4px; height: 10px; text-align: center;
                    font-size: 8pt; }}
    QProgressBar::chunk {{ background: {ac}; border-radius: 4px; }}
    QHeaderView::section {{ background: #24211e; border: none; border-bottom: 1px solid #3a342e;
                            padding: 6px; color: #b9b0a3; }}
    QTableWidget {{ gridline-color: #34302b; }}
    QLabel#hint {{ color: #a59c8f; font-size: 9pt; }}
    QLabel#big {{ font-family: 'Cardo'; font-size: 22pt; }}
    QSplitter::handle {{ background: {bg}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: #4a443d; border-radius: 4px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {ac}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: #4a443d; border-radius: 4px; min-width: 30px; }}
    """


class Bridge(QObject):
    log = Signal(str)
    job_progress = Signal(str, float)
    job_done = Signal(str, str, str)          # id, status, message
    queue_idle = Signal()
    capture_status = Signal(dict)
    capture_done = Signal(str, str)           # path, error
    copy_progress = Signal(float, str)
    frame = Signal(bytes)
    update_found = Signal(object, bool)       # Release | None, user-initiated
    update_progress = Signal(float)
    update_ready = Signal(object, str)        # staged folder | None, error        # fraction, destination when finished


def hint(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("hint")
    l.setWordWrap(True)
    return l


def path_row(edit: QLineEdit, *buttons: QPushButton) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(edit, 1)
    for b in buttons:
        h.addWidget(b)
    return w


# =============================================================================== window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.s = load_settings()
        self.bridge = Bridge()
        self.jobs: list[Job] = []
        self.runner: JobRunner | None = None
        self.queue_thread: threading.Thread | None = None
        self.capture_proc: subprocess.Popen | None = None
        self.last_capture = ""
        self._cap_job: tuple | None = None
        self._cap_mode = None
        self._cap_kind = ""            # "preview" | "record"
        self._pending_record = False
        self._dialogs = False
        self._dark_since: float | None = None

        self.setWindowTitle(APP_NAME)
        icon = resource_dir() / "assets" / "icon.ico"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.resize(1280, 840)

        root = QWidget(objectName="root")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._header())
        self.tabs = QTabWidget()
        self.tabs.addTab(self._convert_tab(), "Convert")
        self.tabs.addTab(self._capture_tab(), "Capture")
        self.tabs.addTab(self._deliver_tab(), "Deliver")
        self.tabs.addTab(self._settings_tab(), "Settings")
        v.addWidget(self.tabs, 1)
        self.setCentralWidget(root)

        b = self.bridge
        b.log.connect(self._log)
        b.job_progress.connect(self._on_progress)
        b.job_done.connect(self._on_job_done)
        b.queue_idle.connect(self._on_queue_idle)
        b.capture_status.connect(self._on_capture_status)
        b.capture_done.connect(self._on_capture_done)
        b.copy_progress.connect(self._on_copy_progress)
        b.frame.connect(self._on_frame)
        b.update_found.connect(self._on_update_found)
        b.update_progress.connect(lambda p: self.b_update.setText(f"Downloading… {int(p * 100)}%"))
        b.update_ready.connect(self._on_update_ready)
        self.apply_theme()
        QTimer.singleShot(300, self._check_ffmpeg)
        QTimer.singleShot(2000, lambda: self._check_updates(False))

    # ------------------------------------------------------------------ chrome
    def _header(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(28, 18, 28, 14)
        self.logo_label = QLabel()
        h.addWidget(self.logo_label)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.brand_label = QLabel()
        self.brand_label.setStyleSheet("font-family: 'Cardo'; font-size: 24pt; letter-spacing: 4px;")
        self.sub_label = QLabel()
        col.addWidget(self.brand_label)
        col.addWidget(self.sub_label)
        h.addLayout(col)
        h.addStretch(1)
        self.b_update = QPushButton("", objectName="primary")
        self.b_update.hide()
        self.b_update.clicked.connect(self._install_update)
        h.addWidget(self.b_update, alignment=Qt.AlignVCenter)
        h.addSpacing(12)
        ver = hint(f"Media Lab {APP_VERSION}")
        h.addWidget(ver, alignment=Qt.AlignBottom)
        return w

    def apply_theme(self):
        s = self.s
        self.setStyleSheet(stylesheet(s))
        self.brand_label.setText(s.studio_name.upper())
        self.sub_label.setText(f"MEDIA LAB  ·  {s.tagline.upper()}")
        self.sub_label.setStyleSheet(f"color: {s.color_accent}; letter-spacing: 2px; font-size: 9pt;")
        if s.logo_path and Path(s.logo_path).exists():
            self.logo_label.setPixmap(QPixmap(s.logo_path).scaledToHeight(52, Qt.SmoothTransformation))
            self.logo_label.show()
        else:
            self.logo_label.hide()

    def _log(self, text: str):
        self.log_box.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def _check_ffmpeg(self):
        ffm, _ = find_ffmpeg(self.s)
        if not ffm:
            QMessageBox.warning(self, APP_NAME, "ffmpeg wasn't found.\n\nPut the ffmpeg folder next to the app, "
                                "or set its location in Settings.")
            self.tabs.setCurrentIndex(3)
        else:
            self._log(f"Using ffmpeg: {ffm}")

    # ================================================================== CONVERT
    def _convert_tab(self) -> QWidget:
        page = QWidget(objectName="page")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(20, 12, 20, 16)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split)

        # ---- left: new item form
        form_w = QWidget()
        fl = QVBoxLayout(form_w)
        fl.setContentsMargins(0, 0, 10, 0)

        g = QGroupBox("New item")
        f = QFormLayout(g)
        self.c_customer = QComboBox(editable=True)
        self.c_customer.lineEdit().setPlaceholderText("e.g. The Johnson Family")
        self._refresh_customers()
        self.c_label = QLineEdit(placeholderText="e.g. Christmas 1994")
        self.c_sub = QLineEdit(placeholderText="optional · e.g. Tape 3 of 12")
        self.c_preset = QComboBox()
        for p in ff.PRESETS.values():
            self.c_preset.addItem(p.label, p.key)
        self.c_input = QLineEdit(placeholderText="Capture file from OBS or this app")
        b_file = QPushButton("File…")
        b_file.clicked.connect(self._pick_input_file)
        self.b_folder = QPushButton("Folder…")
        self.b_folder.clicked.connect(self._pick_input_folder)
        f.addRow("Customer", self.c_customer)
        f.addRow("Title", self.c_label)
        f.addRow("Subtitle", self.c_sub)
        f.addRow("Media", self.c_preset)
        f.addRow("Source", path_row(self.c_input, b_file, self.b_folder))
        self.c_note = hint("")
        f.addRow("", self.c_note)
        fl.addWidget(g)

        self.c_stack = QStackedWidget()
        self.c_stack.addWidget(self._video_opts())
        self.c_stack.addWidget(self._audio_opts())
        self.c_stack.addWidget(self._photo_opts())
        fl.addWidget(self.c_stack)

        add = QPushButton("Add to queue", objectName="primary")
        add.clicked.connect(self._add_job)
        fl.addWidget(add)
        fl.addStretch(1)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        scroll.setWidget(form_w)
        scroll.setMinimumWidth(430)
        split.addWidget(scroll)

        # ---- right: queue + log
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 0, 0, 0)
        title = QLabel("Queue", objectName="big")
        rl.addWidget(title)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Customer", "Title", "Media", "Status", "Progress"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 150)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._open_job_output)
        rl.addWidget(self.table, 3)
        bar = QHBoxLayout()
        self.b_start = QPushButton("Start queue", objectName="primary")
        self.b_start.clicked.connect(self._start_queue)
        self.b_cancel = QPushButton("Cancel current", objectName="danger", enabled=False)
        self.b_cancel.clicked.connect(self._cancel_queue)
        b_rm = QPushButton("Remove")
        b_rm.clicked.connect(self._remove_jobs)
        b_clr = QPushButton("Clear finished")
        b_clr.clicked.connect(self._clear_done)
        b_out = QPushButton("Open deliveries folder")
        b_out.clicked.connect(lambda: (Path(self.s.output_root).mkdir(parents=True, exist_ok=True),
                                       open_path(self.s.output_root)))
        for b in (self.b_start, self.b_cancel, b_rm, b_clr):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(b_out)
        rl.addLayout(bar)
        rl.addWidget(hint("Double-click a finished item to open it."))
        self.log_box = QPlainTextEdit(readOnly=True)
        self.log_box.setMaximumBlockCount(2000)
        rl.addWidget(self.log_box, 2)
        split.addWidget(right)
        split.setSizes([470, 800])

        self.c_preset.currentIndexChanged.connect(self._preset_changed)
        self._preset_changed()
        return page

    def _video_opts(self) -> QWidget:
        g = QGroupBox("Video options")
        grid = QGridLayout(g)
        self.v_deint = QCheckBox("Deinterlace (remove comb lines)")
        self.v_crop = QCheckBox("Crop tape edge noise")
        self.v_denoise = QComboBox()
        self.v_denoise.addItems(["off", "light", "medium"])
        self.v_norm = QCheckBox("Level audio volume", checked=True)
        self.v_keep_audio = QCheckBox("Keep audio", checked=True)
        self.v_brand = QCheckBox("Studio 124 intro && outro", checked=True)
        self.v_wm = QCheckBox("Small corner watermark")
        self.v_archive = QCheckBox("Also keep original capture (Archive Masters)")
        self.v_trim_a = QLineEdit(placeholderText="0:00")
        self.v_trim_b = QLineEdit(placeholderText="end")
        grid.addWidget(self.v_deint, 0, 0, 1, 2)
        grid.addWidget(self.v_crop, 1, 0, 1, 2)
        grid.addWidget(QLabel("Cleanup (denoise)"), 2, 0)
        grid.addWidget(self.v_denoise, 2, 1)
        grid.addWidget(self.v_keep_audio, 3, 0)
        grid.addWidget(self.v_norm, 3, 1)
        grid.addWidget(self.v_brand, 4, 0)
        grid.addWidget(self.v_wm, 4, 1)
        grid.addWidget(self.v_archive, 5, 0, 1, 2)
        grid.addWidget(QLabel("Trim start"), 6, 0)
        grid.addWidget(self.v_trim_a, 6, 1)
        grid.addWidget(QLabel("Trim end"), 7, 0)
        grid.addWidget(self.v_trim_b, 7, 1)
        grid.addWidget(hint("Trim cuts blue screen / static before and after the footage. Use h:mm:ss."), 8, 0, 1, 2)
        return g

    def _audio_opts(self) -> QWidget:
        g = QGroupBox("Audio options")
        grid = QGridLayout(g)
        self.a_denoise = QComboBox()
        self.a_denoise.addItems(["off", "light", "medium"])
        self.a_denoise.setCurrentText("light")
        self.a_norm = QCheckBox("Level volume", checked=True)
        self.a_flac = QCheckBox("Include lossless FLAC master", checked=True)
        self.a_archive = QCheckBox("Also keep original capture (Archive Masters)")
        self.a_trim_a = QLineEdit(placeholderText="0:00")
        self.a_trim_b = QLineEdit(placeholderText="end")
        grid.addWidget(QLabel("Hiss reduction"), 0, 0)
        grid.addWidget(self.a_denoise, 0, 1)
        grid.addWidget(self.a_norm, 1, 0, 1, 2)
        grid.addWidget(self.a_flac, 2, 0, 1, 2)
        grid.addWidget(self.a_archive, 3, 0, 1, 2)
        grid.addWidget(QLabel("Trim start"), 4, 0)
        grid.addWidget(self.a_trim_a, 4, 1)
        grid.addWidget(QLabel("Trim end"), 5, 0)
        grid.addWidget(self.a_trim_b, 5, 1)
        grid.addWidget(hint("MP3s get Studio 124 cover art and tags, so they show your brand in any music app."),
                       6, 0, 1, 2)
        return g

    def _photo_opts(self) -> QWidget:
        g = QGroupBox("Photo options")
        grid = QGridLayout(g)
        self.p_neg = QCheckBox("These are negatives (invert + remove orange cast)")
        self.p_contrast = QCheckBox("Auto-contrast faded prints/slides")
        self.p_share = QCheckBox("Make share-size copies (2048 px)", checked=True)
        self.p_slides = QCheckBox("Make branded slideshow video", checked=True)
        self.p_secs = QDoubleSpinBox(value=5.0, minimum=1.0, maximum=30.0, singleStep=0.5, suffix=" s per photo")
        grid.addWidget(self.p_neg, 0, 0, 1, 2)
        grid.addWidget(self.p_contrast, 1, 0, 1, 2)
        grid.addWidget(self.p_share, 2, 0, 1, 2)
        grid.addWidget(self.p_slides, 3, 0)
        grid.addWidget(self.p_secs, 3, 1)
        grid.addWidget(hint("Pick a folder of scans. Files are renamed in order, e.g. “Wedding 1965 001.jpg”."),
                       4, 0, 1, 2)
        return g

    def _preset_changed(self):
        p = ff.PRESETS[self.c_preset.currentData()]
        self.c_note.setText(p.notes)
        self.c_stack.setCurrentIndex({"video": 0, "audio": 1, "photos": 2}[p.kind])
        self.b_folder.setVisible(p.kind == "photos")
        if p.kind == "video":
            self.v_deint.setChecked(p.deinterlace)
            self.v_crop.setChecked(bool(p.crop_bottom))
            self.v_crop.setEnabled(p.key in ("vhs", "hi8"))
            self.v_denoise.setCurrentText(p.denoise)
            self.v_keep_audio.setChecked(True)
        self.c_input.setPlaceholderText({"video": "Capture file from OBS or this app",
                                         "audio": "Audio recording (WAV/FLAC/MKV from OBS)",
                                         "photos": "Folder of scans (or image files)"}[p.kind])

    def _pick_input_file(self):
        kind = ff.PRESETS[self.c_preset.currentData()].kind
        start = self.s.effective_capture_dir()
        if kind == "photos":
            files, _ = QFileDialog.getOpenFileNames(self, "Choose scans", start, IMAGE_EXTS)
            if files:
                self.c_input.setText(" | ".join(files))
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose source", start,
                                              VIDEO_EXTS if kind == "video" else AUDIO_EXTS)
        if path:
            self.c_input.setText(path)
            if not self.c_label.text():
                self.c_label.setText(Path(path).stem)

    def _pick_input_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose folder of scans", self.s.effective_capture_dir())
        if d:
            self.c_input.setText(d)
            if not self.c_label.text():
                self.c_label.setText(Path(d).name)

    def _refresh_customers(self):
        cur = self.c_customer.currentText() if hasattr(self, "c_customer") else ""
        self.c_customer.clear()
        root = Path(self.s.output_root)
        if root.exists():
            self.c_customer.addItems(sorted(d.name for d in root.iterdir()
                                            if d.is_dir() and not d.name.startswith("_")))
        self.c_customer.setCurrentText(cur)

    def _add_job(self):
        customer = self.c_customer.currentText().strip()
        label = self.c_label.text().strip()
        src = self.c_input.text().strip()
        key = self.c_preset.currentData()
        kind = ff.PRESETS[key].kind
        if not customer or not label or not src:
            QMessageBox.information(self, APP_NAME, "Please fill in customer, title and source.")
            return
        inputs = [x.strip() for x in src.split("|") if x.strip()]
        missing = [x for x in inputs if not Path(x).exists()]
        if missing:
            QMessageBox.warning(self, APP_NAME, f"Can't find:\n{missing[0]}")
            return
        try:
            if kind == "audio":
                ta, tb = ff.parse_time(self.a_trim_a.text()), ff.parse_time(self.a_trim_b.text())
            else:
                ta, tb = ff.parse_time(self.v_trim_a.text()), ff.parse_time(self.v_trim_b.text())
        except ValueError:
            QMessageBox.warning(self, APP_NAME, "Trim times should look like 0:45 or 1:02:30.")
            return
        p = ff.PRESETS[key]
        crop = self.v_crop.isChecked() and self.v_crop.isEnabled()
        job = Job(
            customer=customer, label=label, preset=key, inputs=inputs, subtitle=self.c_sub.text().strip(),
            video=ff.VideoOptions(
                deinterlace=self.v_deint.isChecked(),
                crop_bottom=p.crop_bottom if crop else 0, crop_sides=p.crop_sides if crop else 0,
                denoise=self.v_denoise.currentText(), normalize_audio=self.v_norm.isChecked(),
                keep_audio=self.v_keep_audio.isChecked(), watermark=self.v_wm.isChecked(),
                branding=self.v_brand.isChecked(), tape_4x3=key in ("vhs", "hi8", "minidv"),
                trim_start=ta, trim_end=tb),
            photo=PhotoOptions(invert_negatives=self.p_neg.isChecked(), auto_contrast=self.p_contrast.isChecked(),
                               share_copies=self.p_share.isChecked(), slideshow=self.p_slides.isChecked(),
                               seconds_per_photo=self.p_secs.value()),
            audio_denoise=self.a_denoise.currentText(), audio_normalize=self.a_norm.isChecked(),
            audio_flac=self.a_flac.isChecked(),
            archive_original=(self.a_archive if kind == "audio" else self.v_archive).isChecked()
            if kind != "photos" else False,
        )
        self.jobs.append(job)
        self._add_row(job)
        self.c_label.clear()
        self.c_sub.clear()
        self.c_input.clear()
        self.v_trim_a.clear(); self.v_trim_b.clear(); self.a_trim_a.clear(); self.a_trim_b.clear()
        self._log(f"Queued: {customer} — {label}")

    def _add_row(self, job: Job):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, text in enumerate([job.customer, job.label, ff.PRESETS[job.preset].label.split(" (")[0], job.status]):
            it = QTableWidgetItem(text)
            it.setData(Qt.UserRole, job.id)
            self.table.setItem(r, c, it)
        bar = QProgressBar(maximum=1000, value=0)
        bar.setFormat("%p%")
        self.table.setCellWidget(r, 4, bar)

    def _row_of(self, job_id: str) -> int:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == job_id:
                return r
        return -1

    def _job(self, job_id: str) -> Job | None:
        return next((j for j in self.jobs if j.id == job_id), None)

    def _start_queue(self):
        if self.queue_thread and self.queue_thread.is_alive():
            return
        if not any(j.status == "Queued" for j in self.jobs):
            QMessageBox.information(self, APP_NAME, "Nothing queued yet.")
            return
        self.b_start.setEnabled(False)
        self.b_cancel.setEnabled(True)
        self.runner = JobRunner(self.s, self.bridge.log.emit, lambda p: None)
        self.queue_thread = threading.Thread(target=self._queue_loop, daemon=True)
        self.queue_thread.start()

    def _queue_loop(self):
        b = self.bridge
        while True:
            job = next((j for j in self.jobs if j.status == "Queued"), None)
            if job is None or self.runner is None:
                break
            job.status = "Working…"
            b.job_done.emit(job.id, job.status, "")
            self.runner.progress = lambda p, jid=job.id: b.job_progress.emit(jid, p)
            b.log.emit(f"▶ {job.customer} — {job.label}")
            try:
                job.outputs = self.runner.run(job)
                job.status = "Done"
                b.job_done.emit(job.id, "Done", "")
                b.log.emit(f"✓ Finished {job.label}")
            except Cancelled:
                job.status = "Cancelled"
                b.job_done.emit(job.id, "Cancelled", "")
                b.log.emit(f"✗ Cancelled {job.label}")
                break
            except Exception as e:  # noqa: BLE001 — report any failure, keep queue going
                job.status = "Failed"
                b.job_done.emit(job.id, "Failed", str(e))
                b.log.emit(f"✗ {job.label} failed: {e}")
        b.queue_idle.emit()

    def _cancel_queue(self):
        if self.runner:
            self.runner.cancel()

    def _on_progress(self, job_id: str, p: float):
        r = self._row_of(job_id)
        if r >= 0:
            self.table.cellWidget(r, 4).setValue(int(p * 1000))

    def _on_job_done(self, job_id: str, status: str, msg: str):
        r = self._row_of(job_id)
        if r < 0:
            return
        self.table.item(r, 3).setText(status)
        if status == "Done":
            self.table.cellWidget(r, 4).setValue(1000)
        if msg:
            self.table.item(r, 3).setToolTip(msg)

    def _on_queue_idle(self):
        self.b_start.setEnabled(True)
        self.b_cancel.setEnabled(False)
        self._refresh_customers()
        self._refresh_deliveries()
        done = sum(1 for j in self.jobs if j.status == "Done")
        self._log(f"Queue finished. {done} item(s) done.")
        QApplication.alert(self)

    def _remove_jobs(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            jid = self.table.item(r, 0).data(Qt.UserRole)
            job = self._job(jid)
            if job and job.status == "Working…":
                continue
            self.jobs = [j for j in self.jobs if j.id != jid]
            self.table.removeRow(r)

    def _clear_done(self):
        for r in range(self.table.rowCount() - 1, -1, -1):
            job = self._job(self.table.item(r, 0).data(Qt.UserRole))
            if job and job.status in ("Done", "Cancelled", "Failed"):
                self.jobs.remove(job)
                self.table.removeRow(r)

    def _open_job_output(self, row: int, _col: int):
        job = self._job(self.table.item(row, 0).data(Qt.UserRole))
        if job and job.outputs:
            open_path(job.outputs[0])
        elif job and job.status == "Failed":
            QMessageBox.warning(self, APP_NAME, self.table.item(row, 3).toolTip() or "Failed.")

    # ================================================================== CAPTURE
    def _capture_tab(self) -> QWidget:
        page = QWidget(objectName="page")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(20, 12, 20, 16)
        col = QVBoxLayout()
        outer.addLayout(col, 3)

        g = QGroupBox("Capture device")
        f = QFormLayout(g)
        self.k_video = QComboBox(editable=True)
        self.k_audio = QComboBox(editable=True)
        b_ref = QPushButton("Find devices")
        b_ref.clicked.connect(self._find_devices)
        self.k_std = QComboBox()
        self.k_std.addItems(["NTSC", "PAL", "Card default"])
        self.k_std.setCurrentText(self.s.region)
        self.k_quality = QComboBox()
        self.k_quality.addItem("High quality (H.264, ~6–9 GB per hour)", "high")
        self.k_quality.addItem("Editing master (ProRes 422 HQ, ~30 GB per hour)", "prores")
        self.k_quality.addItem("Lossless archive (FFV1, ~25–35 GB per hour, not Premiere)", "lossless")
        self.k_quality.setCurrentIndex(max(0, self.k_quality.findData(self.s.capture_quality)))
        self.k_premiere = QCheckBox("Save as .mov for Premiere Pro", checked=self.s.capture_premiere)
        self.k_premiere.setToolTip("Records safely as .mkv, then rewraps to .mov when you stop (takes seconds, "
                                   "no quality loss). Lossless captures stay .mkv.")
        f.addRow("Video", path_row(self.k_video, b_ref))
        f.addRow("Audio", self.k_audio)
        self.k_input = QComboBox()
        self.k_input.addItem("Card's current input", None)
        self.k_input.setToolTip("Which socket the tape player is plugged into")
        b_dlg = QPushButton("Card settings…")
        b_dlg.setToolTip("Opens the capture card's own settings windows (input and video standard)")
        b_dlg.clicked.connect(lambda: self._toggle_preview(dialogs=True))
        f.addRow("Input", path_row(self.k_input, b_dlg))
        f.addRow("Standard", self.k_std)
        f.addRow("Quality", self.k_quality)
        b_prem = QPushButton("Make Premiere copies of existing files…")
        b_prem.clicked.connect(self._premiere_copies)
        f.addRow("", path_row(self.k_premiere, b_prem))
        if self.s.capture_video_device:
            self.k_video.addItem(self.s.capture_video_device)
        if self.s.capture_audio_device:
            self.k_audio.addItem(self.s.capture_audio_device)
        col.addWidget(g)

        g2 = QGroupBox("This tape")
        f2 = QFormLayout(g2)
        self.k_customer = QLineEdit(placeholderText="Customer")
        self.k_title = QLineEdit(placeholderText="Label on the tape, e.g. Christmas 1994")
        self.k_media = QComboBox()
        for p in ff.PRESETS.values():
            if p.kind != "photos":
                self.k_media.addItem(p.label, p.key)
        self.k_minutes = QSpinBox(minimum=0, maximum=600, value=0, suffix=" min", specialValueText="Manual stop")
        quick = QWidget()
        qh = QHBoxLayout(quick)
        qh.setContentsMargins(0, 0, 0, 0)
        for label, mins in (("T-30", 35), ("T-60", 65), ("T-120", 125), ("T-160", 165), ("C-90", 50)):
            b = QPushButton(label)
            b.setToolTip(f"Stop automatically after {mins} minutes")
            b.clicked.connect(lambda _=False, m=mins: self.k_minutes.setValue(m))
            qh.addWidget(b)
        f2.addRow("Customer", self.k_customer)
        f2.addRow("Title", self.k_title)
        f2.addRow("Media", self.k_media)
        f2.addRow("Auto-stop", self.k_minutes)
        f2.addRow("", quick)
        col.addWidget(g2)

        row = QHBoxLayout()
        self.b_prev = QPushButton("▶  Preview")
        self.b_prev.setToolTip("Show the live picture without recording — check tracking and input first")
        self.b_prev.clicked.connect(self._toggle_preview)
        self.b_cap = QPushButton("●  Start recording", objectName="primary")
        self.b_cap.clicked.connect(self._toggle_capture)
        row.addWidget(self.b_prev)
        self.b_send = QPushButton("Send to Convert →", enabled=False)
        self.b_send.clicked.connect(self._send_capture_to_convert)
        row.addWidget(self.b_cap)
        row.addWidget(self.b_send)
        row.addStretch(1)
        col.addLayout(row)
        col.addWidget(hint("Only one program can use the capture card at a time — close OBS before recording "
                           "here. Prefer OBS? Keep using it and pick its recording in Convert instead.\n"
                           "If your card needs a specific input (composite vs S-Video), add ffmpeg dshow options "
                           "in Settings → Capture extras, e.g. -crossbar_video_input_pin_number 1"))
        col.addStretch(1)

        side = QGroupBox("Live picture")
        sv = QVBoxLayout(side)
        self.k_view = QLabel("No signal\n\nClick Preview or Start recording")
        self.k_view.setAlignment(Qt.AlignCenter)
        self.k_view.setFixedSize(480, 360)
        self.k_view.setStyleSheet("background: #000; color: #6f675d; border-radius: 6px;")
        sv.addWidget(self.k_view, alignment=Qt.AlignHCenter)
        self.k_state = QLabel("")
        self.k_state.setStyleSheet(f"color: {self.s.color_accent}; font-weight: 600; letter-spacing: 1px;")
        sv.addWidget(self.k_state)
        self.k_hint = QLabel()
        self.k_hint.setWordWrap(True)
        self.k_hint.setStyleSheet("background: #4a2f22; border-radius: 6px; padding: 8px; color: #f1ebe1;")
        self.k_hint.hide()
        sv.addWidget(self.k_hint)
        self.k_time = QLabel("0:00", objectName="big")
        self.k_time.setStyleSheet("font-size: 30pt;")
        self.k_size = QLabel("—")
        self.k_drop = QLabel("Dropped frames: 0")
        self.k_file = hint("")
        for w in (self.k_time, self.k_size, self.k_drop, self.k_file):
            sv.addWidget(w)
        sv.addWidget(hint("The bar along the bottom of the picture is the sound level — it should move "
                          "while the tape plays. If it doesn't, the recording will be silent."))
        sv.addWidget(hint("A few dropped frames at the very start are normal. A steadily rising count usually "
                          "means the PC or USB port can't keep up — try a different port or the H.264 option."))
        sv.addStretch(1)
        outer.addWidget(side, 2)
        return page

    def _find_devices(self):
        ffm, _ = find_ffmpeg(self.s)
        if not ffm:
            return
        try:
            video, audio = ff.list_dshow_devices(ffm)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if not video and os.name != "nt":
            QMessageBox.information(self, APP_NAME, "Device capture uses DirectShow, which is Windows-only.")
        for combo, items in ((self.k_video, video), (self.k_audio, audio)):
            cur = combo.currentText()
            combo.clear()
            combo.addItems(items)
            if cur in items:
                combo.setCurrentText(cur)
        # audio: use the capture card's own audio device when there is one
        vname = self.k_video.currentText()
        if audio:
            saved = self.s.capture_audio_device
            match = next((a for a in audio if vname and vname.lower() in a.lower()), None) or \
                next((a for a in audio if "usb" in a.lower()), None)
            pick = match or (saved if saved in audio else audio[0])
            self.k_audio.setCurrentText(pick)
        self._log(f"Found {len(video)} video and {len(audio)} audio device(s).")
        self._load_inputs(ffm)

    def _load_inputs(self, ffm: str):
        vdev = self.k_video.currentText().strip()
        if not vdev:
            return
        try:
            pins = ff.list_crossbar_inputs(ffm, vdev)
        except OSError:
            pins = []
        friendly = {"Video Composite": "Composite (yellow RCA plug)", "Video SVideo": "S-Video",
                    "Video Tuner": "TV tuner"}
        self.k_input.clear()
        self.k_input.addItem("Card's current input", None)
        vids = [p for p in pins if p[1].startswith("Video")]
        for pin, name, rel in vids:
            self.k_input.addItem(friendly.get(name, name), (pin, name, rel))
        if not vids:
            for n in range(3):
                self.k_input.addItem(f"Input pin {n}", (n, f"pin {n}", -1))
        idx = next((i for i in range(self.k_input.count())
                    if self.k_input.itemData(i) and self.k_input.itemData(i)[1] == self.s.capture_input), -1)
        if idx < 0:   # first time: default to composite, what most VCR hookups use
            idx = next((i for i in range(self.k_input.count())
                        if self.k_input.itemData(i) and self.k_input.itemData(i)[1] == "Video Composite"), 0)
        self.k_input.setCurrentIndex(idx)
        self._log("Card inputs: " + (", ".join(n for _, n, _ in vids) if vids else "not reported (showing pin numbers)"))

    # ---- capture process management (preview and recording share one process slot)
    def _capture_running(self) -> bool:
        return bool(self.capture_proc and self.capture_proc.poll() is None)

    def _stop_capture_proc(self):
        if self._capture_running():
            try:
                self.capture_proc.stdin.write(b"q\n")
                self.capture_proc.stdin.flush()
            except OSError:
                self.capture_proc.terminate()

    def _device_setup(self):
        ffm, _ = find_ffmpeg(self.s)
        vdev = self.k_video.currentText().strip()
        if not ffm or not vdev:
            QMessageBox.information(self, APP_NAME, "Choose a video device first (click Find devices).")
            return None
        adev = self.k_audio.currentText().strip()
        if self.k_input.count() <= 1:
            self._load_inputs(ffm)
        extra: list[str] = []
        sel = self.k_input.currentData()
        if sel:
            pin, name, rel = sel
            extra += ["-crossbar_video_input_pin_number", str(pin)]
            self._log(f"Input: {self.k_input.currentText()}")
        self.s.capture_input = sel[1] if sel else ""
        self.s.capture_video_device, self.s.capture_audio_device = vdev, adev
        self.s.capture_quality = self.k_quality.currentData()
        self.s.capture_premiere = self.k_premiere.isChecked()
        save_settings(self.s)
        std = self.k_std.currentText()
        mode = None
        if std in ("NTSC", "PAL"):
            try:
                modes = ff.list_dshow_modes(ffm, vdev)
            except OSError:
                modes = []
            mode = ff.pick_mode(modes, std)
            self._log(f"Card mode: {mode}" if mode else
                      f"Card didn't report a {std} mode — using its default settings.")
        return ffm, vdev, adev, mode, extra

    def _toggle_preview(self, dialogs: bool = False):
        if self._capture_running():
            if self._cap_kind == "preview" and not dialogs:
                self._stop_capture_proc()
            elif dialogs:
                QMessageBox.information(self, APP_NAME, "Stop the preview or recording first.")
            return
        setup = self._device_setup()
        if not setup:
            return
        ffm, vdev, adev, mode, extra = setup
        self._cap_job = (ffm, vdev, adev, "", 0, extra)
        self._dialogs = dialogs
        if dialogs:
            self._log("Opening the card's settings windows — they may appear behind this window.")
        self._launch("preview", mode)

    def _toggle_capture(self):
        if self._capture_running() and self._cap_kind == "record":
            self._stop_capture_proc()
            self.b_cap.setEnabled(False)
            self.b_cap.setText("Finishing…")
            return
        setup = self._device_setup()
        if not setup:
            return
        ffm, vdev, adev, mode, extra = setup
        if not adev and QMessageBox.question(
                self, APP_NAME, "No audio device is selected, so this recording will have no sound.\n\n"
                "Record anyway?") != QMessageBox.Yes:
            return
        cust = self.k_customer.text().strip() or "Unsorted"
        title = self.k_title.text().strip() or time.strftime("Capture %Y-%m-%d %H%M")
        folder = Path(self.s.effective_capture_dir()) / ff.safe_name(cust)
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{ff.safe_name(title)}.mkv"
        n = 2
        while out.exists():
            out = folder / f"{ff.safe_name(title)} ({n}).mkv"
            n += 1
        self._cap_job = (ffm, vdev, adev, str(out), self.k_minutes.value(), extra)
        self._cap_mode = mode
        if self._capture_running():          # preview is open: close it, then record
            self._pending_record = True
            self._stop_capture_proc()
            return
        self._launch("record", mode)

    def _launch(self, kind: str, mode):
        ffm, vdev, adev, out, minutes, extra = self._cap_job
        self._cap_kind, self._cap_mode = kind, mode
        self._dark_since = None
        if kind == "record":
            cmd = ff.capture_cmd(ffm, self.s, vdev, adev, out, minutes, mode, extra)
            self._log("Recording: " + Path(out).name)
        else:
            cmd = ff.preview_cmd(ffm, self.s, vdev, adev, mode, extra, dialogs=self._dialogs)
            self._dialogs = False
        self.capture_proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, bufsize=0, creationflags=ff.NO_WINDOW)
        if kind == "record":
            self.k_file.setText(out)
            self.k_state.setText("● RECORDING")
            self.k_state.setStyleSheet("color: #e0604c; font-weight: 600; letter-spacing: 1px;")
            self.b_cap.setEnabled(True)
            self.b_cap.setText("■  Stop recording")
            self.b_cap.setObjectName("danger")
            self.b_cap.setStyle(self.b_cap.style())
            self.b_prev.setEnabled(False)
            self.b_send.setEnabled(False)
        else:
            self.k_state.setText("PREVIEW — not recording")
            self.k_state.setStyleSheet(f"color: {self.s.color_accent}; font-weight: 600; letter-spacing: 1px;")
            self.b_prev.setText("■  Stop preview")
        threading.Thread(target=self._capture_reader, args=(self.capture_proc, out), daemon=True).start()

    def _capture_reader(self, proc: subprocess.Popen, out: str):
        from collections import deque
        tail: deque[str] = deque(maxlen=15)

        def read_err():
            stat: dict = {}
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").strip()
                k, sep, v = line.partition("=")
                if sep and " " not in k:
                    stat[k] = v
                    if k == "progress":
                        self.bridge.capture_status.emit(dict(stat))
                elif line:
                    tail.append(line)
        t = threading.Thread(target=read_err, daemon=True)
        t.start()
        buf = bytearray()
        last = 0.0
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            frames = ff.split_jpegs(buf)
            now = time.monotonic()
            if frames and now - last > 0.05:          # ~15-20 fps to the UI, newest frame only
                self.bridge.frame.emit(frames[-1])
                last = now
        rc = proc.wait()
        t.join(timeout=2)
        if not out:   # preview
            err = "" if rc == 0 or not tail else "\n".join(tail)
            self.bridge.capture_done.emit("", err)
            return
        time.sleep(0.3)
        ok = Path(out).exists() and Path(out).stat().st_size > 100_000
        if ok and self.s.capture_premiere and self.s.capture_quality != "lossless":
            out = self._rewrap_for_premiere(proc.args[0], out) or out
        if ok:
            self.bridge.log.emit("Checking the recording's sound…")
            try:
                self._audio_problem = ff.audio_check(proc.args[0], out)
            except OSError:
                self._audio_problem = ""
        self.bridge.capture_done.emit(out, "" if ok else ("\n".join(tail) or f"ffmpeg exited with code {rc}"))

    def _rewrap_for_premiere(self, ffm: str, src: str, delete_src: bool = True) -> str:
        """Make a .mov next to src. Returns its path, or '' if it failed (src is then kept)."""
        _, ffprobe = find_ffmpeg(self.s)
        dst = str(Path(src).with_suffix(".mov"))
        n = 2
        while Path(dst).exists():
            dst = str(Path(src).with_name(f"{Path(src).stem} ({n}).mov"))
            n += 1
        codec = ff.video_codec(ffprobe, src)
        self.bridge.log.emit(f"Making Premiere Pro file: {Path(dst).name}"
                             + ("" if codec in ff.PREMIERE_OK else " (converting to ProRes — this takes a while)"))
        r = subprocess.run(ff.premiere_cmd(ffm, src, dst, codec), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=ff.NO_WINDOW)
        d_src = ff.duration_of(ff.probe(ffprobe, src))
        d_dst = ff.duration_of(ff.probe(ffprobe, dst)) if Path(dst).exists() else 0
        if r.returncode != 0 or d_dst < d_src - 1.5:
            self.bridge.log.emit("Couldn't make the .mov — keeping the .mkv. " + (r.stderr or "")[-300:])
            Path(dst).unlink(missing_ok=True)
            return ""
        if delete_src:
            try:
                Path(src).unlink()
            except OSError:
                pass
        return dst

    def _premiere_copies(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choose recordings to open in Premiere Pro",
                                                self.s.effective_capture_dir(),
                                                "Recordings (*.mkv *.avi *.ts *.flv *.webm);;All files (*)")
        if not files:
            return
        ffm, _ = find_ffmpeg(self.s)

        def work():
            done = 0
            for f in files:
                if self._rewrap_for_premiere(ffm, f, delete_src=False):
                    done += 1
            self.bridge.log.emit(f"Premiere copies made: {done} of {len(files)} (saved next to the originals).")
        threading.Thread(target=work, daemon=True).start()
        self._log(f"Making Premiere copies of {len(files)} file(s)…")

    def _on_frame(self, data: bytes):
        pm = QPixmap()
        if not pm.loadFromData(data, "JPG"):
            return
        self.k_view.setPixmap(pm.scaled(self.k_view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        # black-picture check: average brightness of a tiny copy
        img = pm.toImage().scaled(16, 12).convertToFormat(QImage.Format_Grayscale8)
        avg = sum(img.pixelColor(x, y).value() for x in range(16) for y in range(12)) / 192
        now = time.monotonic()
        if avg < 14:
            self._dark_since = self._dark_since or now
            if now - self._dark_since > 3:
                self.k_hint.setText("The picture is black. Check that the tape is playing, then try a different "
                                    "Input (Composite or S-Video) or click Card settings… to set the input "
                                    "and video standard (NTSC_M).")
                self.k_hint.show()
        else:
            self._dark_since = None
            self.k_hint.hide()

    def _on_capture_status(self, st: dict):
        if self._cap_kind != "record":
            return
        try:
            secs = int(st.get("out_time_us", "0")) / 1e6
        except ValueError:
            secs = 0
        self.k_time.setText(ff.fmt_dur(secs))
        try:
            self.k_size.setText(f"{int(st.get('total_size', '0')) / 1024 ** 3:.2f} GB written")
        except ValueError:
            pass
        self.k_drop.setText(f"Dropped frames: {st.get('drop_frames', '0')}   ·   Duplicated: {st.get('dup_frames', '0')}")

    def _on_capture_done(self, path: str, err: str):
        kind = self._cap_kind
        if err and self._cap_mode is not None and "Could not set video options" in err:
            self._log("Card refused those settings — retrying with the card's own defaults…")
            self._launch(kind, None)
            return
        # reset controls
        self.b_cap.setEnabled(True)
        self.b_cap.setText("●  Start recording")
        self.b_cap.setObjectName("primary")
        self.b_cap.setStyle(self.b_cap.style())
        self.b_prev.setEnabled(True)
        self.b_prev.setText("▶  Preview")
        self.k_state.setText("")
        self.k_hint.hide()
        self.k_view.clear()
        self.k_view.setText("No signal\n\nClick Preview or Start recording")
        if self._pending_record:                      # preview closed so recording can start
            self._pending_record = False
            self._launch("record", self._cap_mode)
            return
        if err:
            self._log("Capture failed.")
            QMessageBox.warning(self, APP_NAME, "The capture card didn't start:\n\n" + err[-1500:] +
                                "\n\nTips: close OBS (only one app can use the card), unplug and replug the "
                                "card, or set Standard to “Card default”.")
            return
        if kind == "record" and path:
            self.last_capture = path
            self.b_send.setEnabled(True)
            self._log(f"Saved capture: {path}")
            QApplication.alert(self)
            problem = getattr(self, "_audio_problem", "")
            self._audio_problem = ""
            if problem:
                self._log("Sound check: " + problem)
                QMessageBox.warning(self, APP_NAME, problem + "\n\nThings to check:\n"
                    "• Audio is set to the card's device, e.g. “Microphone (AV TO USB2.0)”.\n"
                    "• The VCR's white/red AUDIO OUT is plugged into the card (not just the yellow video).\n"
                    "• Windows Settings → Privacy & security → Microphone: turn on “Let desktop apps access "
                    "your microphone”.\n"
                    "• Windows Sound settings → Input → that device isn't muted or at 0 volume.\n\n"
                    "Use Preview first — the bar under the picture moves when sound is coming in.")
            else:
                self._log("Sound check: OK")

    def _send_capture_to_convert(self):
        if not self.last_capture:
            return
        key = self.k_media.currentData()
        self.c_preset.setCurrentIndex(self.c_preset.findData(key))
        self.c_customer.setCurrentText(self.k_customer.text().strip())
        self.c_label.setText(self.k_title.text().strip() or Path(self.last_capture).stem)
        self.c_input.setText(self.last_capture)
        self.tabs.setCurrentIndex(0)

    # ================================================================== DELIVER
    def _deliver_tab(self) -> QWidget:
        page = QWidget(objectName="page")
        h = QHBoxLayout(page)
        h.setContentsMargins(20, 12, 20, 16)
        left = QVBoxLayout()
        left.addWidget(QLabel("Customers", objectName="big"))
        self.d_list = QListWidget()
        self.d_list.currentTextChanged.connect(self._delivery_selected)
        left.addWidget(self.d_list, 1)
        b_ref = QPushButton("Refresh")
        b_ref.clicked.connect(self._refresh_deliveries)
        left.addWidget(b_ref)
        h.addLayout(left, 2)

        g = QGroupBox("Package for customer")
        v = QVBoxLayout(g)
        self.d_info = QLabel("Select a customer.")
        self.d_info.setWordWrap(True)
        v.addWidget(self.d_info)
        b_build = QPushButton("Build branded welcome page", objectName="primary")
        b_build.clicked.connect(self._build_delivery)
        b_view = QPushButton("Preview welcome page")
        b_view.clicked.connect(lambda: self._with_customer(
            lambda f: open_path(f / delivery.SHEET_NAME) if (f / delivery.SHEET_NAME).exists()
            else QMessageBox.information(self, APP_NAME, "Build it first.")))
        b_open = QPushButton("Open folder")
        b_open.clicked.connect(lambda: self._with_customer(open_path))
        b_usb = QPushButton("Copy to USB drive / folder…")
        b_usb.clicked.connect(self._copy_delivery)
        for b in (b_build, b_view, b_open, b_usb):
            v.addWidget(b)
        self.d_bar = QProgressBar(maximum=1000, value=0)
        self.d_bar.hide()
        v.addWidget(self.d_bar)
        v.addWidget(hint("The welcome page (“Open Me – Your Studio 124 Files”) lists every video, audio file and "
                         "photo set with thumbnails, care tips and your contact details. It opens in any "
                         "browser straight from the USB drive — no internet needed."))
        v.addStretch(1)
        h.addWidget(g, 3)
        self._refresh_deliveries()
        return page

    def _refresh_deliveries(self):
        if not hasattr(self, "d_list"):
            return
        cur = self.d_list.currentItem().text() if self.d_list.currentItem() else ""
        self.d_list.clear()
        root = Path(self.s.output_root)
        if root.exists():
            names = sorted(d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith("_"))
            self.d_list.addItems(names)
            if cur in names:
                self.d_list.setCurrentRow(names.index(cur))

    def _with_customer(self, fn):
        it = self.d_list.currentItem()
        if not it:
            QMessageBox.information(self, APP_NAME, "Select a customer first.")
            return
        fn(Path(self.s.output_root) / it.text())

    def _delivery_selected(self, name: str):
        if not name:
            return
        f = Path(self.s.output_root) / name
        count = lambda sub, exts: len([p for p in (f / sub).rglob("*") if p.suffix.lower() in exts]) \
            if (f / sub).exists() else 0
        size = delivery._size(delivery.folder_size(f))
        built = "✓ Welcome page built" if (f / delivery.SHEET_NAME).exists() else "Welcome page not built yet"
        self.d_info.setText(
            f"<span style='font-family:Cardo;font-size:18pt'>{name}</span><br>"
            f"{count('Videos', {'.mp4'})} videos · {count('Audio', {'.mp3'})} audio · "
            f"{count('Photos', {'.jpg'})} photo files · {size}<br><span style='color:{self.s.color_accent}'>{built}</span>")

    def _build_delivery(self):
        def go(f: Path):
            out = delivery.build_delivery(self.s, f)
            self._log(f"Built welcome page for {f.name}")
            self._delivery_selected(f.name)
            open_path(out)
        self._with_customer(go)

    def _copy_delivery(self):
        def go(f: Path):
            if not (f / delivery.SHEET_NAME).exists():
                delivery.build_delivery(self.s, f)
            dest_root = QFileDialog.getExistingDirectory(self, "Choose USB drive or destination")
            if not dest_root:
                return
            dest = Path(dest_root) / f"{self.s.studio_name} - {f.name}"
            files = [p for p in f.rglob("*") if p.is_file() and "Archive Masters" not in p.parts]
            total = sum(p.stat().st_size for p in files) or 1
            free = shutil.disk_usage(dest_root).free
            if total > free:
                QMessageBox.warning(self, APP_NAME, f"Not enough space: need {delivery._size(total)}, "
                                                    f"drive has {delivery._size(free)}.")
                return
            self.d_bar.show()
            self.d_bar.setValue(0)

            def work():
                done = 0
                for p in files:
                    t = dest / p.relative_to(f)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, t)
                    done += p.stat().st_size
                    self.bridge.copy_progress.emit(done / total, "")
                self.bridge.log.emit(f"Copied {f.name} to {dest}")
                self.bridge.copy_progress.emit(1.0, str(dest))
            threading.Thread(target=work, daemon=True).start()
        self._with_customer(go)

    # ================================================================== SETTINGS
    def _settings_tab(self) -> QWidget:
        page = QWidget(objectName="page")
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        inner = QWidget(objectName="page")
        grid = QGridLayout(inner)
        grid.setContentsMargins(20, 12, 20, 16)
        self.st: dict[str, QWidget] = {}
        s = self.s

        def line(key):
            e = QLineEdit(str(getattr(s, key)))
            self.st[key] = e
            return e

        g1 = QGroupBox("Brand")
        f1 = QFormLayout(g1)
        for key, lab in (("studio_name", "Studio name"), ("tagline", "Tagline"), ("owners", "Owners"),
                         ("address", "Address line"), ("website", "Website"), ("email", "Email")):
            f1.addRow(lab, line(key))
        logo = line("logo_path")
        b_logo = QPushButton("Browse…")
        b_logo.clicked.connect(lambda: self._browse_file(logo, "Logo (*.png *.jpg)"))
        f1.addRow("Logo (PNG)", path_row(logo, b_logo))
        f1.addRow("", hint("A transparent PNG works best. It appears on title cards, the app header and "
                           "the welcome page."))
        for key, lab in (("color_bg", "Background"), ("color_text", "Text"), ("color_accent", "Accent")):
            e = line(key)
            b = QPushButton("Pick")
            b.clicked.connect(lambda _=False, e=e: self._pick_color(e))
            f1.addRow(lab, path_row(e, b))
        grid.addWidget(g1, 0, 0)

        g2 = QGroupBox("Output")
        f2 = QFormLayout(g2)
        out = line("output_root")
        b_out = QPushButton("Browse…")
        b_out.clicked.connect(lambda: self._browse_dir(out))
        f2.addRow("Deliveries folder", path_row(out, b_out))
        cap = line("capture_dir")
        cap.setPlaceholderText("default: Deliveries folder\\_Raw Captures")
        b_cap = QPushButton("Browse…")
        b_cap.clicked.connect(lambda: self._browse_dir(cap))
        f2.addRow("Raw captures folder", path_row(cap, b_cap))
        res = QComboBox()
        res.addItem("720×540 — native tape resolution (smaller files)", "720x540")
        res.addItem("1440×1080 — HD upscale (looks best on big TVs)", "1440x1080")
        res.setCurrentIndex(max(0, res.findData(s.resolution)))
        self.st["resolution"] = res
        f2.addRow("Video size", res)
        reg = QComboBox()
        reg.addItems(["NTSC", "PAL"])
        reg.setCurrentText(s.region)
        self.st["region"] = reg
        f2.addRow("Region", reg)
        fo = QComboBox()
        fo.addItems(["auto", "tff", "bff"])
        fo.setCurrentText(s.field_order)
        self.st["field_order"] = fo
        f2.addRow("Field order", fo)
        f2.addRow("", hint("Leave on auto. If motion looks jittery after conversion, try bff."))
        crf = QSpinBox(minimum=14, maximum=28, value=s.crf)
        self.st["crf"] = crf
        f2.addRow("Quality (CRF)", crf)
        f2.addRow("", hint("Lower = higher quality and bigger files. 18 is visually lossless for tape."))
        for key, lab in (("intro_seconds", "Intro length"), ("outro_seconds", "Outro length")):
            sp = QDoubleSpinBox(minimum=2, maximum=15, value=getattr(s, key), suffix=" s", singleStep=0.5)
            self.st[key] = sp
            f2.addRow(lab, sp)
        grid.addWidget(g2, 0, 1)

        g3 = QGroupBox("Tools && capture")
        f3 = QFormLayout(g3)
        ffp = line("ffmpeg_path")
        ffp.setPlaceholderText("auto — bundled ffmpeg folder or PATH")
        b_ff = QPushButton("Browse…")
        b_ff.clicked.connect(lambda: self._browse_file(ffp, "ffmpeg (ffmpeg.exe ffmpeg)"))
        f3.addRow("ffmpeg", path_row(ffp, b_ff))
        f3.addRow("Capture extras", line("capture_extra"))
        grid.addWidget(g3, 1, 0)

        g4 = QGroupBox("Title card preview")
        v4 = QVBoxLayout(g4)
        self.preview = QLabel("Click Preview to render your intro card.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(240)
        v4.addWidget(self.preview)
        prow = QHBoxLayout()
        for kind in ("intro", "outro"):
            b = QPushButton(f"Preview {kind}")
            b.clicked.connect(lambda _=False, k=kind: self._preview_card(k))
            prow.addWidget(b)
        v4.addLayout(prow)
        grid.addWidget(g4, 1, 1)

        save = QPushButton("Save settings", objectName="primary")
        save.clicked.connect(self._save_settings)
        b_chk = QPushButton(f"Check for updates  (you have {APP_VERSION})")
        b_chk.clicked.connect(lambda: self._check_updates(True))
        grid.addWidget(b_chk, 2, 0, alignment=Qt.AlignLeft)
        grid.addWidget(save, 2, 1, alignment=Qt.AlignRight)
        grid.setRowStretch(3, 1)
        scroll.setWidget(inner)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(scroll)
        return page

    def _browse_file(self, edit: QLineEdit, filt: str):
        p, _ = QFileDialog.getOpenFileName(self, "Choose file", edit.text(), filt)
        if p:
            edit.setText(p)

    def _browse_dir(self, edit: QLineEdit):
        d = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text())
        if d:
            edit.setText(d)

    def _pick_color(self, edit: QLineEdit):
        c = QColorDialog.getColor(QColor(edit.text()), self)
        if c.isValid():
            edit.setText(c.name())

    def _collect_settings(self) -> Settings:
        s = self.s
        for f in fields(Settings):
            w = self.st.get(f.name)
            if w is None:
                continue
            if isinstance(w, QLineEdit):
                setattr(s, f.name, w.text().strip())
            elif isinstance(w, QComboBox):
                setattr(s, f.name, w.currentData() or w.currentText())
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                setattr(s, f.name, w.value())
        return s

    def _save_settings(self):
        self._collect_settings()
        save_settings(self.s)
        self.apply_theme()
        self._refresh_customers()
        self._refresh_deliveries()
        self._log("Settings saved.")

    def _preview_card(self, kind: str):
        s = self._collect_settings()
        ffm, _ = find_ffmpeg(s)
        if not ffm:
            return
        work = data_dir() / "work" / "preview"
        try:
            cmd = ff.card_cmd(ffm, s, work, "card.mp4", kind, "Christmas 1994",
                              "The Johnson Family · Tape 3 of 12")
            subprocess.run(cmd, cwd=work, capture_output=True, check=True, creationflags=ff.NO_WINDOW)
            subprocess.run([ffm, "-y", "-ss", str((s.intro_seconds if kind == "intro" else s.outro_seconds) / 2),
                            "-i", "card.mp4", "-frames:v", "1", "card.png"], cwd=work, capture_output=True,
                           check=True, creationflags=ff.NO_WINDOW)
        except (subprocess.CalledProcessError, OSError) as e:
            QMessageBox.warning(self, APP_NAME, f"Preview failed: {e}")
            return
        pm = QPixmap(str(work / "card.png"))
        self.preview.setPixmap(pm.scaledToWidth(min(520, self.preview.width()), Qt.SmoothTransformation))

    def _on_copy_progress(self, frac: float, dest: str):
        self.d_bar.setValue(int(frac * 1000))
        if dest:
            QMessageBox.information(self, APP_NAME, f"Copied to:\n{dest}\n\nSafe to eject the drive.")
            self.d_bar.hide()

    # ================================================================== UPDATES
    def _check_updates(self, manual: bool):
        self._update_rel = getattr(self, "_update_rel", None)

        def work():
            try:
                rel = updater.check_latest()
            except Exception as e:  # noqa: BLE001 — offline etc.
                if manual:
                    self.bridge.log.emit(f"Update check failed: {e}")
                rel = None
            self.bridge.update_found.emit(rel, manual)
        threading.Thread(target=work, daemon=True).start()

    def _on_update_found(self, rel, manual: bool):
        if rel is None:
            if manual:
                QMessageBox.information(self, APP_NAME, f"You're up to date (version {APP_VERSION}).")
            return
        self._update_rel = rel
        self.b_update.setText(f"Update to {rel.version}")
        self.b_update.show()
        self._log(f"Update available: {rel.version}")
        if manual:
            self._install_update()

    def _install_update(self):
        rel = getattr(self, "_update_rel", None)
        if not rel:
            return
        notes = (rel.notes or "").strip()
        msg = f"Version {rel.version} is ready (you have {APP_VERSION})."
        if notes:
            msg += "\n\nWhat's new:\n" + notes[:1200]
        if not updater.can_self_update():
            QMessageBox.information(self, APP_NAME, msg + "\n\nYou're running from source, so update the "
                                    "files manually (or install the built app once).")
            return
        busy = (self.queue_thread and self.queue_thread.is_alive()) or self._capture_running()
        if busy:
            QMessageBox.information(self, APP_NAME, msg + "\n\nFinish the current recording/queue first.")
            return
        if QMessageBox.question(self, APP_NAME, msg + "\n\nInstall now? The app will restart.") != QMessageBox.Yes:
            return
        self.b_update.setEnabled(False)

        def work():
            try:
                folder = updater.download_and_stage(rel, self.bridge.update_progress.emit)
                self.bridge.update_ready.emit(folder, "")
            except Exception as e:  # noqa: BLE001
                self.bridge.update_ready.emit(None, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _on_update_ready(self, folder, err: str):
        if err or folder is None:
            self.b_update.setEnabled(True)
            self.b_update.setText(f"Update to {self._update_rel.version}")
            QMessageBox.warning(self, APP_NAME, f"Update download failed:\n{err}")
            return
        updater.launch_installer_and_quit(folder)
        self._updating = True
        QApplication.quit()

    def closeEvent(self, e):
        if getattr(self, "_updating", False):
            e.accept()
            return
        busy = (self.queue_thread and self.queue_thread.is_alive()) or \
               (self.capture_proc and self.capture_proc.poll() is None)
        if busy and QMessageBox.question(self, APP_NAME, "Work is still running. Quit anyway?") != QMessageBox.Yes:
            e.ignore()
            return
        if self.runner:
            self.runner.cancel()
        if self.capture_proc and self.capture_proc.poll() is None:
            try:
                self.capture_proc.stdin.write(b"q\n")
                self.capture_proc.stdin.flush()
                self.capture_proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.capture_proc.kill()
        e.accept()


def load_fonts():
    for f in ("Cardo-Regular.ttf", "Cardo-Italic.ttf", "Cardo-Bold.ttf", "DMSans.ttf"):
        QFontDatabase.addApplicationFont(str(fonts_dir() / f))


def run():
    import sys
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    load_fonts()
    app.setFont(QFont("DM Sans", 10))
    w = MainWindow()
    w.show()
    return app.exec()
