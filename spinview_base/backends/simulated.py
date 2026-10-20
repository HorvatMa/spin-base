"""Simulated camera: lets you develop and test plugins without hardware.

It has a small feature tree (exposure, gain, frame rate, ROI, pixel format,
test pattern, ...) that behaves like a real camera: ExposureTime is locked
while ExposureAuto != Off, Width/Height/PixelFormat are locked while streaming.
"""
import time

import numpy as np

from ..core.camera import Camera, CameraBackend, CameraInfo, register_backend
from ..core.features import FeatureType as T, SimpleFeature as F, Visibility, category
from ..core.frame import Frame


class SimulatedCamera(Camera):
    name = "Simulated camera"

    def __init__(self, serial="SIM-0001"):
        self.streaming = False
        self._id = 0
        self._t0 = time.time()
        self._next = 0.0
        self._rng = np.random.default_rng()
        self._grid = None
        idle = lambda: not self.streaming                         # noqa: E731
        manual_exp = lambda: self.get("ExposureAuto") == "Off"    # noqa: E731
        manual_gain = lambda: self.get("GainAuto") == "Off"       # noqa: E731
        fr_on = lambda: bool(self.get("AcquisitionFrameRateEnable"))  # noqa: E731

        main = category("Root", [
            category("Device Control", [
                F("DeviceVendorName", T.STRING, "spinview_base", read_only=True),
                F("DeviceModelName", T.STRING, "Simulated camera", read_only=True),
                F("DeviceSerialNumber", T.STRING, serial, read_only=True),
                F("DeviceUserID", T.STRING, "", tooltip="User-defined name"),
                F("DeviceTemperature", T.FLOAT, lambda: 40 + 2 * np.sin(time.time() / 60),
                  unit="C", read_only=True),
                F("TimestampReset", T.COMMAND, command=self._reset_time,
                  visibility=Visibility.EXPERT),
            ]),
            category("Acquisition Control", [
                F("AcquisitionMode", T.ENUM, "Continuous", entries=["Continuous", "SingleFrame"]),
                F("ExposureAuto", T.ENUM, "Off", entries=["Off", "Once", "Continuous"]),
                F("ExposureTime", T.FLOAT, 10000.0, unit="us", limits=(10.0, 1e6, None),
                  is_writable=manual_exp, tooltip="Exposure time in microseconds"),
                F("AcquisitionFrameRateEnable", T.BOOL, True),
                F("AcquisitionFrameRate", T.FLOAT, 30.0, unit="Hz", limits=(1.0, 200.0, None),
                  is_writable=fr_on),
                F("AcquisitionResultingFrameRate", T.FLOAT, lambda: self._fps(), unit="Hz",
                  read_only=True, visibility=Visibility.EXPERT),
            ]),
            category("Analog Control", [
                F("GainAuto", T.ENUM, "Off", entries=["Off", "Once", "Continuous"]),
                F("Gain", T.FLOAT, 0.0, unit="dB", limits=(0.0, 24.0, None), is_writable=manual_gain),
                F("BlackLevel", T.FLOAT, 2.0, unit="%", limits=(0.0, 10.0, None)),
                F("GammaEnable", T.BOOL, False, visibility=Visibility.EXPERT),
                F("Gamma", T.FLOAT, 1.0, limits=(0.25, 4.0, None), visibility=Visibility.EXPERT,
                  is_writable=lambda: bool(self.get("GammaEnable"))),
            ]),
            category("Image Format Control", [
                F("PixelFormat", T.ENUM, "Mono8", entries=["Mono8", "Mono16", "RGB8"],
                  is_writable=idle),
                F("Width", T.INTEGER, 1024, limits=(64, 2048, 16), is_writable=idle),
                F("Height", T.INTEGER, 768, limits=(64, 1536, 2), is_writable=idle),
                F("TestPattern", T.ENUM, "RotatingLine",
                  entries=[("RotatingLine", "Rotating line"), ("Gradient", "Gradient"),
                           ("Noise", "Noise only")]),
                F("NoiseLevel", T.FLOAT, 4.0, unit="DN", limits=(0.0, 50.0, None),
                  visibility=Visibility.GURU),
            ]),
        ])
        self._trees = {"Camera": main}

    # ------------------------------------------------------------- features
    def feature_trees(self):
        return self._trees

    def _reset_time(self):
        self._t0 = time.time()

    def _fps(self):
        if self.get("AcquisitionFrameRateEnable"):
            return min(self.get("AcquisitionFrameRate"), 1e6 / self.get("ExposureTime"))
        return min(200.0, 1e6 / self.get("ExposureTime"))

    # ---------------------------------------------------------- acquisition
    def start(self):
        self.streaming = True
        self._next = time.time()

    def stop(self):
        self.streaming = False

    def grab(self, timeout_ms=1000):
        delay = self._next - time.time()
        if delay > timeout_ms / 1000:
            time.sleep(timeout_ms / 1000)
            return None
        if delay > 0:
            time.sleep(delay)
        self._next = max(self._next + 1 / self._fps(), time.time())
        img = self._render(time.time() - self._t0)
        self._id += 1
        return Frame(img, self._id, int((time.time() - self._t0) * 1e9), time.time(),
                     self.get("PixelFormat"))

    def _render(self, t):
        w, h = self.get("Width"), self.get("Height")
        if self._grid is None or self._grid[0].shape != (h, w):
            y, x = np.mgrid[0:h, 0:w]
            self._grid = ((x - w / 2).astype(np.float32), (y - h / 2).astype(np.float32))
        x, y = self._grid
        pattern = self.get("TestPattern")
        if pattern == "RotatingLine":
            phi = 0.2 * t
            dist = np.abs(x * np.sin(phi) - y * np.cos(phi))
            img = 1 - 0.8 * np.exp(-(dist / 6) ** 2)
        elif pattern == "Gradient":
            img = (x / w + 0.5) * np.ones_like(y)
        else:
            img = np.full((h, w), 0.5, np.float32)
        brightness = self.get("ExposureTime") / 20000 * 10 ** (self.get("Gain") / 20)
        if self.get("ExposureAuto") != "Off":
            brightness = 0.5
        img = img * brightness
        if self.get("GammaEnable"):
            img = np.clip(img, 0, None) ** (1 / self.get("Gamma"))
        img = 255 * (img + self.get("BlackLevel") / 100)
        img = img + self._rng.normal(0, self.get("NoiseLevel"), img.shape)
        fmt = self.get("PixelFormat")
        if fmt == "Mono16":
            return np.clip(img * 256, 0, 65535).astype(np.uint16)
        img = np.clip(img, 0, 255).astype(np.uint8)
        if fmt == "RGB8":
            return np.stack([img, (img * 0.9).astype(np.uint8), (img * 0.7).astype(np.uint8)], 2)
        return img

    def close(self):
        self.streaming = False


@register_backend
class SimulatedBackend(CameraBackend):
    name = "Simulated"

    def list_cameras(self):
        return [CameraInfo(self.name, 0, "Simulated camera")]

    def open(self, info):
        return SimulatedCamera()
