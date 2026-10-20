"""Display options (display only – never changes recorded data):
auto contrast, colormap for mono images, saturation highlighting."""
import numpy as np
from PyQt5.QtWidgets import QComboBox

from ..core.imaging import auto_contrast, to_rgb, to_uint8
from ..plugins import Plugin


def _lut(anchors):
    """256x3 uint8 LUT by linear interpolation of (position, (r, g, b)) anchors."""
    x = np.linspace(0, 1, 256)
    pos = [a[0] for a in anchors]
    return np.stack([np.interp(x, pos, [a[1][c] for a in anchors]) for c in range(3)],
                    1).astype(np.uint8)


COLORMAPS = {
    "Gray": None,
    "Hot": _lut([(0, (0, 0, 0)), (0.4, (230, 0, 0)), (0.75, (255, 210, 0)), (1, (255, 255, 255))]),
    "Viridis": _lut([(0, (68, 1, 84)), (0.25, (59, 82, 139)), (0.5, (33, 145, 140)),
                     (0.75, (94, 201, 98)), (1, (253, 231, 37))]),
    "Jet": _lut([(0, (0, 0, 128)), (0.125, (0, 0, 255)), (0.375, (0, 255, 255)),
                 (0.625, (255, 255, 0)), (0.875, (255, 0, 0)), (1, (128, 0, 0))]),
}


class Display(Plugin):
    name = "Display"
    description = "Auto contrast, colormaps and saturation highlighting (display only)"
    order = 20   # early in the display_filter chain

    def setup(self):
        s = self.settings
        self.auto = self.ctx.add_toolbar_action(
            "Auto contrast", None, checkable=True, checked=s.get("auto", False),
            tooltip="Stretch 0.5–99.5 % percentiles (display only)", toolbar="Display")
        self.sat = self.ctx.add_toolbar_action(
            "Saturation", None, checkable=True, checked=s.get("saturation", False),
            tooltip="Show saturated pixels in red", toolbar="Display")
        self.cmap = QComboBox()
        self.cmap.addItems(COLORMAPS)
        self.cmap.setCurrentText(s.get("colormap", "Gray"))
        self.cmap.setToolTip("Colormap for mono images")
        self.ctx.add_toolbar_widget(self.cmap, toolbar="Display")

    def display_filter(self, img, frame):
        raw = frame.data
        img = auto_contrast(img) if self.auto.isChecked() else to_uint8(img)
        lut = COLORMAPS.get(self.cmap.currentText())
        if lut is not None and img.ndim == 2:
            img = lut[img]
        if self.sat.isChecked():
            mask = raw >= frame.full_scale * 0.998
            if mask.ndim == 3:
                mask = mask.any(axis=2)
            if mask.any():
                img = to_rgb(img).copy()
                img[mask] = (255, 0, 0)
        return img

    def teardown(self):
        self.settings.set("auto", self.auto.isChecked())
        self.settings.set("saturation", self.sat.isChecked())
        self.settings.set("colormap", self.cmap.currentText())
