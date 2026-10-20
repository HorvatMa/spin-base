"""Exposure sweep – example of automating an experiment.

Steps the camera exposure through a list of values and takes a snapshot at
each one (uses the camera feature API and the Recorder plugin's public API).
Off by default: enable in Plugins → Manage plugins or with --enable "Exposure sweep".
"""
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QFormLayout, QLineEdit, QPushButton, QSpinBox, QWidget

from spinview_base import Plugin


class ExposureSweep(Plugin):
    name = "Exposure sweep"
    description = "Snapshot at a list of exposure times (automation example)"
    requires = ("Recorder",)
    enabled_by_default = False

    def setup(self):
        w = QWidget()
        f = QFormLayout(w)
        self.values = QLineEdit(self.settings.get("values", "1000, 2000, 5000, 10000, 20000"))
        self.wait = QSpinBox()
        self.wait.setRange(50, 60000)
        self.wait.setSuffix(" ms")
        self.wait.setValue(self.settings.get("wait_ms", 500))
        self.wait.setToolTip("Settling time after changing the exposure")
        self.btn = QPushButton("Run sweep")
        self.btn.clicked.connect(self.run)
        f.addRow("Exposures (µs)", self.values)
        f.addRow("Wait", self.wait)
        f.addRow(self.btn)
        self.ctx.add_dock(w, "Exposure sweep", "left", tabify_with="Recording")
        self.queue = []

    def run(self):
        cam = self.ctx.camera
        if cam is None or not self.ctx.acquiring:
            self.ctx.log("Exposure sweep: connect a camera and start live view", "warning")
            return
        try:
            self.queue = [float(v) for v in self.values.text().replace(";", ",").split(",") if v.strip()]
        except ValueError:
            self.ctx.log("Exposure sweep: invalid list", "error")
            return
        try:
            cam.set("ExposureAuto", "Off")
        except Exception:
            pass
        self.btn.setEnabled(False)
        self._next()

    def _next(self):
        if not self.queue:
            self.btn.setEnabled(True)
            self.ctx.log("Exposure sweep finished")
            return
        exp = self.queue.pop(0)
        try:
            self.ctx.camera.set("ExposureTime", exp)
        except Exception as e:
            self.ctx.log(f"Exposure sweep: {e}", "error")
            self.queue.clear()
            return self._next()
        QTimer.singleShot(self.wait.value(), lambda: self._shoot(exp))

    def _shoot(self, exp):
        self.ctx.plugin("Recorder").snapshot(suffix=f"_exp{exp:g}us")
        self._next()

    def teardown(self):
        self.settings.set("values", self.values.text())
        self.settings.set("wait_ms", self.wait.value())
