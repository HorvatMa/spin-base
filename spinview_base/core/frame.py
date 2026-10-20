"""The Frame object passed through the whole application."""
import dataclasses
import time
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Frame:
    """One image from the camera.

    data          (h, w) mono or (h, w, 3) RGB array, uint8 or uint16
    frame_id      camera frame counter
    timestamp_ns  camera timestamp (ns)
    pc_time       time.time() when the frame arrived on the PC
    pixel_format  camera pixel format name (e.g. "Mono8", "BayerRG8")
    meta          free dict; processors may add values here. Scalar values
                  (int/float/str/bool) are written to the recording CSV.
    """
    data: np.ndarray
    frame_id: int = 0
    timestamp_ns: int = 0
    pc_time: float = field(default_factory=time.time)
    pixel_format: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def height(self):
        return self.data.shape[0]

    @property
    def width(self):
        return self.data.shape[1]

    @property
    def is_color(self):
        return self.data.ndim == 3

    @property
    def full_scale(self):
        """Maximum value of the data type (255 or 65535)."""
        return 255 if self.data.dtype == np.uint8 else 65535

    def replace(self, **changes):
        """Copy with some fields changed, e.g. frame.replace(data=new_array)."""
        return dataclasses.replace(self, **changes)
