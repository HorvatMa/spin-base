"""Camera and backend interfaces + backend registry.

To support a new kind of camera, subclass `CameraBackend` and `Camera` and
decorate the backend with `@register_backend` (from a plugin or a module in
`spinview_base/backends/`).
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .features import FeatureType, iter_features

# Features written to the recording metadata (missing ones are skipped)
SUMMARY_FEATURES = [
    "DeviceVendorName", "DeviceModelName", "DeviceSerialNumber", "DeviceFirmwareVersion",
    "PixelFormat", "AdcBitDepth", "Width", "Height", "OffsetX", "OffsetY",
    "BinningHorizontal", "BinningVertical", "ExposureAuto", "ExposureTime",
    "GainAuto", "Gain", "GammaEnable", "Gamma", "BlackLevel", "BalanceWhiteAuto",
    "AcquisitionFrameRateEnable", "AcquisitionFrameRate", "AcquisitionResultingFrameRate",
    "TriggerMode", "TriggerSource", "DeviceTemperature",
]


@dataclass
class CameraInfo:
    backend: str     # backend name
    id: object       # backend specific identifier (index, serial, ...)
    label: str       # shown in the camera list


class Camera(ABC):
    """An opened camera."""
    name = "Camera"

    # --- features -------------------------------------------------------
    @abstractmethod
    def feature_trees(self):
        """{tab title: root CATEGORY Feature}. The first one is the main tree."""

    def feature(self, name):
        """Find a feature by name in all trees (None if missing)."""
        if not hasattr(self, "_feature_index"):
            self._feature_index = {}
            for root in self.feature_trees().values():
                for f in iter_features(root):
                    self._feature_index.setdefault(f.name, f)
        return self._feature_index.get(name)

    def get(self, name, default=None):
        """Value of a feature, or `default` if missing/unreadable."""
        f = self.feature(name)
        try:
            return f.get() if f is not None and f.readable() else default
        except Exception:
            return default

    def set(self, name, value):
        """Write a feature (raises if missing / not writable / invalid)."""
        f = self.feature(name)
        if f is None:
            raise KeyError(f"Camera has no feature {name!r}")
        if f.type == FeatureType.COMMAND:
            f.execute()
        else:
            f.set(value)

    def settings_summary(self):
        """Dict of the most important settings (stored with recordings)."""
        out = {}
        for name in SUMMARY_FEATURES:
            f = self.feature(name)
            if f is not None:
                try:
                    if f.readable():
                        out[name] = f.to_string()
                except Exception:
                    pass
        return out

    # --- acquisition ----------------------------------------------------
    @abstractmethod
    def start(self):
        """Begin streaming."""

    @abstractmethod
    def stop(self):
        """End streaming."""

    @abstractmethod
    def grab(self, timeout_ms=1000):
        """Next Frame, or None on timeout/incomplete frame. May raise on fatal errors."""

    @abstractmethod
    def close(self):
        """Release the camera."""


class CameraBackend(ABC):
    """Enumerates and opens cameras of one kind."""
    name = ""

    @classmethod
    def is_available(cls):
        """(ok, reason) – e.g. (False, 'PySpin not installed')."""
        return True, ""

    @abstractmethod
    def list_cameras(self):
        """List of CameraInfo."""

    @abstractmethod
    def open(self, info):
        """Open the camera described by `info`, return a Camera."""

    def release(self):
        """Called at shutdown (after all cameras are closed)."""


BACKENDS = {}


def register_backend(cls):
    """Class decorator: make a CameraBackend available in the camera list."""
    BACKENDS[cls.name] = cls
    return cls


class CameraManager:
    """Keeps backend instances and lists cameras of all available backends."""

    def __init__(self, log=print):
        self.log = log
        self._backends = {}

    def backend(self, name):
        if name not in self._backends:
            self._backends[name] = BACKENDS[name]()
        return self._backends[name]

    def list_cameras(self):
        infos = []
        for name, cls in BACKENDS.items():
            ok, reason = cls.is_available()
            if not ok:
                self.log(f"Backend '{name}' unavailable: {reason}")
                continue
            try:
                infos.extend(self.backend(name).list_cameras())
            except Exception as e:
                self.log(f"Backend '{name}': camera scan failed: {e}")
        return infos

    def open(self, info):
        return self.backend(info.backend).open(info)

    def release(self):
        for name, b in self._backends.items():
            try:
                b.release()
            except Exception as e:
                self.log(f"Backend '{name}' release: {e}")
        self._backends.clear()
