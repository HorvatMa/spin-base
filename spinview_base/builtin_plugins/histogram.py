"""Histogram dock (log scale) with min/mean/max and saturated fraction."""
import numpy as np
from PyQt5.QtCore import QPointF
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QWidget

from ..plugins import Plugin


class HistogramWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(100)
        self.counts, self.stats = None, ""

    def update_frame(self, frame):
        sub = frame.data[::2, ::2]
        fs = frame.full_scale
        chans = [sub[..., c] for c in range(3)] if sub.ndim == 3 else [sub]
        self.counts = [np.histogram(c, bins=256, range=(0, fs + 1))[0] for c in chans]
        sat = (sub >= fs * 0.998).mean() * 100
        self.stats = (f"min {sub.min()}   mean {sub.mean():.1f}   max {sub.max()}   / {fs}"
                      f"     saturated {sat:.2f} %")
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(25, 25, 25))
        if self.counts is None:
            return
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height() - 18
        cols = [QColor(220, 220, 220)] if len(self.counts) == 1 else \
            [QColor(255, 80, 80), QColor(80, 230, 80), QColor(100, 140, 255)]
        top = max(np.log10(c.max() + 1) for c in self.counts) or 1
        for counts, col in zip(self.counts, cols):
            path = QPainterPath(QPointF(0, h))
            for i, c in enumerate(counts):
                path.lineTo(QPointF(i * w / 255, h - np.log10(c + 1) / top * (h - 4)))
            path.lineTo(QPointF(w, h))
            fill = QColor(col)
            fill.setAlpha(80)
            p.setPen(QPen(col, 1))
            p.setBrush(fill)
            p.drawPath(path)
        p.setPen(QColor(200, 200, 200))
        p.drawText(4, self.height() - 4, self.stats)


class Histogram(Plugin):
    name = "Histogram"
    description = "Intensity histogram of the displayed frame"
    order = 50

    def setup(self):
        self.widget = HistogramWidget()
        self.dock = self.ctx.add_dock(self.widget, "Histogram", "bottom")
        self.n = 0

    def on_frame_displayed(self, frame):
        self.n += 1
        if self.n % 5 == 0 and self.dock.isVisible() and not self.dock.visibleRegion().isEmpty():
            self.widget.update_frame(frame)
