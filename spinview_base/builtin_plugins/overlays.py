"""Overlays: crosshair, grid and a calibrated scale bar.

Also provides the length calibration (µm per pixel) to other plugins:
    ctx.plugin("Overlays").um_per_px
"""
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QPen
from PyQt5.QtWidgets import QInputDialog

from ..plugins import Plugin


def nice_length(target):
    """Largest 1/2/5×10^n not larger than target."""
    import math
    if target <= 0:
        return 0
    e = 10 ** math.floor(math.log10(target))
    for m in (5, 2, 1):
        if m * e <= target:
            return m * e
    return e


class Overlays(Plugin):
    name = "Overlays"
    description = "Crosshair, grid and scale bar; µm/px calibration"
    order = 30

    def setup(self):
        s = self.settings
        self.um_per_px = s.get("um_per_px", 0.0)   # 0 = not calibrated
        add = self.ctx.add_menu_action
        self.cross = add("Overlays", "Crosshair", self._repaint, checkable=True,
                         checked=s.get("crosshair", False), shortcut="C")
        self.grid = add("Overlays", "Grid (4×4)", self._repaint, checkable=True,
                        checked=s.get("grid", False), shortcut="G")
        self.bar = add("Overlays", "Scale bar", self._repaint, checkable=True,
                       checked=s.get("scalebar", False), shortcut="B")
        add("Overlays", "Set calibration (µm / pixel)…", self.calibrate)

    def _repaint(self, *_):
        self.ctx.request_repaint()

    def calibrate(self):
        v, ok = QInputDialog.getDouble(self.ctx.window, "Calibration",
                                       "µm per pixel (0 = not calibrated):",
                                       self.um_per_px, 0, 1e6, 5)
        if ok:
            self.um_per_px = v
            self.settings.set("um_per_px", v)
            self._repaint()

    def recording_metadata(self):
        return {"um_per_px": self.um_per_px}

    def draw_overlay(self, painter, view):
        w, h = view.image_size
        pen = QPen(QColor(0, 255, 0, 190))
        pen.setCosmetic(True)       # 1 screen pixel wide at any zoom
        painter.setPen(pen)
        if self.cross.isChecked():
            painter.drawLine(QPointF(w / 2, 0), QPointF(w / 2, h))
            painter.drawLine(QPointF(0, h / 2), QPointF(w, h / 2))
            r = min(w, h) / 20
            painter.drawEllipse(QPointF(w / 2, h / 2), r, r)
        if self.grid.isChecked():
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            for i in range(1, 4):
                painter.drawLine(QPointF(w * i / 4, 0), QPointF(w * i / 4, h))
                painter.drawLine(QPointF(0, h * i / 4), QPointF(w, h * i / 4))
        if self.bar.isChecked():
            self._scale_bar(painter, view)

    def _scale_bar(self, painter, view):
        # draw in screen coordinates so size/text don't scale with zoom
        zoom = view.zoom
        um_px = self.um_per_px or 1.0
        unit = "µm" if self.um_per_px else "px"
        length = nice_length(150 / zoom * um_px)        # ~150 screen px
        px_screen = length / um_px * zoom
        painter.resetTransform()
        vp = view.viewport().rect()
        x1, y = vp.right() - 20, vp.bottom() - 25
        x0 = x1 - px_screen
        painter.fillRect(QRectF(x0 - 8, y - 22, px_screen + 16, 34), QColor(0, 0, 0, 140))
        painter.setPen(QPen(QColor(255, 255, 255), 4))
        painter.drawLine(QPointF(x0, y), QPointF(x1, y))
        f = QFont()
        f.setPointSize(10)
        painter.setFont(f)
        painter.drawText(QRectF(x0, y - 22, px_screen, 18), Qt.AlignCenter, f"{length:g} {unit}")

    def teardown(self):
        self.settings.set("crosshair", self.cross.isChecked())
        self.settings.set("grid", self.grid.isChecked())
        self.settings.set("scalebar", self.bar.isChecked())
