"""SpinView-like feature browser (Quick tab + full feature trees)."""
from PyQt5.QtCore import QTimer

from ..gui.feature_editors import FeaturesPanel
from ..plugins import Plugin

DEFAULT_QUICK = [
    "ExposureAuto", "ExposureTime", "GainAuto", "Gain", "GammaEnable", "Gamma",
    "BlackLevel", "BalanceWhiteAuto",
    "AcquisitionFrameRateEnable|AcquisitionFrameRateEnabled", "AcquisitionFrameRate",
    "AcquisitionResultingFrameRate", "PixelFormat", "AdcBitDepth",
    "BinningHorizontal", "BinningVertical", "Width", "Height", "OffsetX", "OffsetY",
    "ReverseX", "ReverseY", "TriggerMode", "TriggerSource", "TestPattern",
    "DeviceTemperature",
]


class CameraFeatures(Plugin):
    name = "Camera features"
    description = "Feature tree and quick settings, like SpinView's Features pane"
    order = 10

    def setup(self):
        # the Quick list can be customised in settings.ini: [plugin.Camera%20features] quick=...
        self.panel = FeaturesPanel(self.settings.get("quick", DEFAULT_QUICK))
        self.panel.message.connect(self.ctx.log)
        self.ctx.add_dock(self.panel, "Camera features", "right")

    def on_camera_opened(self, camera):
        self.panel.set_camera(camera)

    def on_camera_closed(self):
        self.panel.set_camera(None)

    # some features lock/unlock while streaming
    def on_acquisition_started(self):
        QTimer.singleShot(300, self.panel.refresh)

    def on_acquisition_stopped(self):
        QTimer.singleShot(300, self.panel.refresh)
