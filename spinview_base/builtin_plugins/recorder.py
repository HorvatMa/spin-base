"""Recording & snapshots.

Public API for other plugins (e.g. an experiment plugin that starts a
recording when a motor starts moving):

    rec = self.ctx.plugin("Recorder")
    rec.start_recording(name="sweep")   -> path base or None
    rec.stop_recording()
    rec.is_recording
    rec.snapshot(suffix="_30deg")        -> saved file path or None
    rec.save_view(suffix="")             -> PNG of the view incl. overlays
"""
import os
import time

from PyQt5.QtCore import QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSpinBox, QWidget,
)

from ..core.recording import Recorder as _Recorder, available_writers, save_image
from ..plugins import Plugin


class RecorderPanel(QWidget):
    def __init__(self, s):
        super().__init__()
        f = QFormLayout(self)
        row = QHBoxLayout()
        self.folder = QLineEdit(s.get("folder", os.path.expanduser("~/recordings")))
        browse = QPushButton("…")
        browse.setFixedWidth(30)
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder)
        row.addWidget(browse)
        f.addRow("Folder", row)
        self.name = QLineEdit(s.get("name", "rec"))
        self.name.setToolTip("Files: <name>_YYYY-MM-DD_HH-MM-SS…")
        f.addRow("Name", self.name)
        self.fmt = QComboBox()
        self.fmt.addItems(available_writers() or ["(pip install tifffile)"])
        self.fmt.setCurrentText(s.get("format", self.fmt.currentText()))
        f.addRow("Format", self.fmt)
        self.every = QSpinBox()
        self.every.setRange(1, 1_000_000)
        self.every.setValue(s.get("every", 1))
        self.every.setToolTip("Save every N-th frame (time-lapse)")
        f.addRow("Save every", self.every)
        self.max_frames = QSpinBox()
        self.max_frames.setRange(0, 100_000_000)
        self.max_frames.setSpecialValueText("unlimited")
        self.max_frames.setValue(s.get("max_frames", 0))
        f.addRow("Max frames", self.max_frames)
        self.max_sec = QDoubleSpinBox()
        self.max_sec.setRange(0, 1e7)
        self.max_sec.setSuffix(" s")
        self.max_sec.setSpecialValueText("unlimited")
        self.max_sec.setValue(s.get("max_sec", 0.0))
        f.addRow("Max duration", self.max_sec)
        self.notes = QLineEdit(s.get("notes", ""))
        self.notes.setPlaceholderText("Saved in <recording>_meta.json")
        f.addRow("Notes", self.notes)
        row = QHBoxLayout()
        self.rec_btn = QPushButton("● Record")
        self.rec_btn.setCheckable(True)
        self.rec_btn.setStyleSheet("QPushButton:checked{background:#c62828;color:white}")
        self.snap_btn = QPushButton("Snapshot")
        self.view_btn = QPushButton("Save view")
        self.view_btn.setToolTip("PNG of the displayed image including overlays")
        for b in (self.rec_btn, self.snap_btn, self.view_btn):
            row.addWidget(b)
        f.addRow(row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        f.addRow(self.status)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Recording folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def save(self, s):
        s.set("folder", self.folder.text())
        s.set("name", self.name.text())
        s.set("format", self.fmt.currentText())
        s.set("every", self.every.value())
        s.set("max_frames", self.max_frames.value())
        s.set("max_sec", self.max_sec.value())
        s.set("notes", self.notes.text())


class Recorder(Plugin):
    name = "Recorder"
    description = "Record videos/stacks with per-frame CSV + metadata, snapshots"
    order = 800    # late: frame hooks of other plugins run before recording

    def setup(self):
        self.rec = None
        self.panel = RecorderPanel(self.settings)
        self.panel.rec_btn.clicked.connect(self.toggle)
        self.panel.snap_btn.clicked.connect(lambda: self.snapshot())
        self.panel.view_btn.clicked.connect(lambda: self.save_view())
        self.ctx.add_dock(self.panel, "Recording", "left")
        self.act = self.ctx.add_toolbar_action("● Rec", self.toggle, shortcut=QKeySequence("Ctrl+R"),
                                               tooltip="Start/stop recording (Ctrl+R)", toolbar="Main")
        self.ctx.add_toolbar_action("Snapshot", lambda: self.snapshot(),
                                    shortcut=QKeySequence("Ctrl+S"), toolbar="Main")
        self.timer = QTimer()
        self.timer.timeout.connect(self._status)
        self.timer.start(250)

    # --- public API -------------------------------------------------------------
    @property
    def is_recording(self):
        return self.rec is not None

    def path_base(self, name=None, suffix=""):
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        return os.path.join(os.path.expanduser(self.panel.folder.text()),
                            f"{name or self.panel.name.text()}_{stamp}{suffix}")

    def start_recording(self, name=None):
        p = self.panel
        if self.rec is not None:
            return self.rec.path_base
        if not self.ctx.acquiring:
            self.ctx.log("Start live view before recording", "warning")
            return self._sync(None)
        if not available_writers():
            self.ctx.log("No recording format available – pip install tifffile", "error")
            return self._sync(None)
        cam = self.ctx.camera
        meta = {"camera": cam.settings_summary() if cam else {},
                "plugins": self.ctx.manager.recording_metadata(),
                "notes": p.notes.text()}
        acq = self.ctx.window.acq
        try:
            rec = _Recorder(self.path_base(name), p.fmt.currentText(), p.every.value(),
                            p.max_frames.value(), p.max_sec.value(), metadata=meta,
                            frame_meta=self.ctx.manager.frame_metadata,
                            fps_hint=acq.fps or 30.0)
            rec.start()
        except Exception as e:
            self.ctx.log(f"Could not start recording: {e}", "error")
            return self._sync(None)
        self.rec = rec
        self._sync(rec)
        self.ctx.log(f"Recording → {rec.path_base}")
        self.ctx.events.recording_started.emit(rec.path_base)
        return rec.path_base

    def stop_recording(self):
        rec, self.rec = self.rec, None
        if rec is None:
            return self._sync(None)
        err = rec.stop()
        self._sync(None)
        msg = f"Recording stopped: {rec.saved} frames saved, {rec.dropped} dropped"
        self.ctx.log(msg + (f" – ERROR: {err}" if err else ""), "error" if err else "info")
        self.panel.status.setText(f"Last: {os.path.basename(rec.path_base)} ({rec.saved} frames)")
        self.ctx.events.recording_stopped.emit(rec.path_base)

    def toggle(self, *_):
        self.stop_recording() if self.rec else self.start_recording()

    def snapshot(self, suffix=""):
        f = self.ctx.latest_frame()
        if f is None:
            self.ctx.log("No frame – start live view first", "warning")
            return None
        try:
            path = save_image(self.path_base(suffix=suffix), f)
        except Exception as e:
            self.ctx.log(f"Snapshot failed: {e}", "error")
            return None
        self.ctx.log(f"Snapshot: {path}")
        return path

    def save_view(self, suffix=""):
        path = self.path_base(suffix=suffix + "_view") + ".png"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.ctx.view.viewport().grab().save(path)
        self.ctx.log(f"View saved: {path}")
        return path

    # --- hooks ----------------------------------------------------------------------
    def on_frame_acquired(self, frame):
        rec = self.rec
        if rec is not None:
            rec.push(frame)

    def on_acquisition_stopped(self):
        self.stop_recording()

    def teardown(self):
        self.stop_recording()
        self.panel.save(self.settings)

    # --- internals ------------------------------------------------------------------
    def _sync(self, rec):
        on = rec is not None
        self.panel.rec_btn.setChecked(on)
        self.panel.rec_btn.setText("■ Stop recording" if on else "● Record")
        self.act.setText("■ Stop rec" if on else "● Rec")
        return None

    def _status(self):
        r = self.rec
        if r is None:
            return
        if r.finished:
            self.stop_recording()
            return
        self.panel.status.setText(f"<b>Recording</b> {r.elapsed:.1f} s – saved {r.saved}, "
                                  f"queued {r.queued}, dropped {r.dropped}")
