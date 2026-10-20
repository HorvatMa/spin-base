"""spinview_base – a modular, SpinView-like camera application.

Public API for plugins (import from here, not from submodules):
"""
__version__ = "0.1.0"

from .core.frame import Frame
from .core.features import Feature, FeatureType, Visibility
from .core.camera import Camera, CameraBackend, CameraInfo, register_backend
from .core.recording import FrameWriter, register_writer
from .plugins import Plugin, AppContext, ImageMouseEvent

__all__ = [
    "Frame", "Feature", "FeatureType", "Visibility",
    "Camera", "CameraBackend", "CameraInfo", "register_backend",
    "FrameWriter", "register_writer",
    "Plugin", "AppContext", "ImageMouseEvent",
]
