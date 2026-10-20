"""ROI intensity monitor – example plugin using most hooks.

* Shift + drag on the image draws a rectangular ROI       (on_image_mouse)
* the ROI is drawn on top of the image                    (draw_overlay)
* mean intensity in the ROI is computed for every frame   (process_frame -> frame.meta)
  -> automatically saved as CSV column "roi_mean" when recording
* a dock shows the value over time                        (on_frame_displayed)
* the ROI is stored in the recording metadata             (recording_metadata)
"""
import collections
import time

import numpy as np
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from spinview_base import Plugin


class TracePlot(QWidget):
    """Minimal time-trace plot (no extra dependencies)."""

    def __init__(self, seconds=60):
        super().__init__()
        self.setMinimumHeight(120)
        self.seconds = seconds
        self.data = collections.deque()

    def add(self, t, v):
        self.data.append((t, v))
        while self.data and self.data[0][0] < t - self.seconds:
            self.data.popleft()
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(25, 25, 25))
        if len(self.data) < 2:
            return
        t = np.array([d[0] for d in self.data])
        v = np.array([d[1] for d in self.data])
        lo, hi = v.min(), v.max()
        hi = hi if hi > lo else lo + 1
        w, h = self.width(), self.height()
        x = (t - (t[-1] - self.seconds)) / self.seconds * w
        y = h - 6 - (v - lo) / (hi - lo) * (h - 24)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(80, 200, 255), 1.5))
        for i in range(1, len(x)):
            p.drawLine(QPointF(x[i - 1], y[i - 1]), QPointF(x[i], y[i]))
        p.setPen(QColor(200, 200, 200))
        p.drawText(4, 14, f"{v[-1]:.2f}   (range {lo:.1f} – {hi:.1f}, last {self.seconds} s)")


class RoiIntensity(Plugin):
    name = "ROI intensity"
    description = "Shift+drag to draw an ROI; plots and records its mean intensity"
    order = 200

    def setup(self):
        self.roi = self.settings.get("roi", [])     # [x0, y0, x1, y1] or []
        self.roi = [float(v) for v in self.roi] if len(self.roi) == 4 else None
        self._drag = None
        w = QWidget()
        lay = QVBoxLayout(w)
        self.plot = TracePlot()
        row = QHBoxLayout()
        self.info = QLabel("Shift + drag on the image to set the ROI")
        clear = QPushButton("Clear ROI")
        clear.clicked.connect(self.clear)
        row.addWidget(self.info, 1)
        row.addWidget(clear)
        lay.addWidget(self.plot)
        lay.addLayout(row)
        self.ctx.add_dock(w, "ROI intensity", "bottom", tabify_with="Histogram")

    def clear(self):
        self.roi = None
        self.plot.data.clear()
        self.ctx.request_repaint()

    def _slices(self, frame):
        x0, y0, x1, y1 = (int(round(v)) for v in self.roi)
        x0, x1 = sorted((max(0, min(frame.width, x0)), max(0, min(frame.width, x1))))
        y0, y1 = sorted((max(0, min(frame.height, y0)), max(0, min(frame.height, y1))))
        return (slice(y0, y1), slice(x0, x1)) if x1 > x0 and y1 > y0 else None

    # acquisition thread: compute once per frame, store in frame.meta
    def process_frame(self, frame):
        if self.roi is not None:
            s = self._slices(frame)
            if s is not None:
                frame.meta["roi_mean"] = float(frame.data[s].mean())
        return frame

    def on_frame_displayed(self, frame):
        v = frame.meta.get("roi_mean")
        if v is not None:
            self.plot.add(time.time(), v)

    def on_image_mouse(self, ev):
        if ev.kind == "press" and ev.button == Qt.LeftButton and ev.modifiers & Qt.ShiftModifier:
            self._drag = (ev.x, ev.y)
            self.roi = [ev.x, ev.y, ev.x, ev.y]
            return True
        if self._drag and ev.kind == "move":
            self.roi = [*self._drag, ev.x, ev.y]
            self.ctx.request_repaint()
            return True
        if self._drag and ev.kind == "release":
            self._drag = None
            self.plot.data.clear()
            x0, y0, x1, y1 = self.roi
            self.info.setText(f"ROI {abs(x1 - x0):.0f} × {abs(y1 - y0):.0f} px")
            return True
        return False

    def draw_overlay(self, painter, view):
        if self.roi is None:
            return
        x0, y0, x1, y1 = self.roi
        pen = QPen(QColor(255, 200, 0))
        pen.setCosmetic(True)
        pen.setWidth(2)
        painter.setPen(pen)
        painter.drawRect(QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized())

    def recording_metadata(self):
        return {"roi_xyxy": self.roi}

    def teardown(self):
        self.settings.set("roi", self.roi or [])
