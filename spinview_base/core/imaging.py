"""Array helpers for display."""
import numpy as np
from PyQt5.QtGui import QImage


def full_scale(arr):
    return 255 if arr.dtype == np.uint8 else 65535


def to_uint8(arr):
    """uint16 -> uint8 by dropping the low byte; uint8 unchanged; float -> clipped."""
    if arr.dtype == np.uint8:
        return arr
    if arr.dtype == np.uint16:
        return (arr >> 8).astype(np.uint8)
    return np.clip(arr, 0, 255).astype(np.uint8)


def auto_contrast(arr, low_pct=0.5, high_pct=99.5):
    """Stretch percentiles to 0..255 (uint8)."""
    lo, hi = np.percentile(arr[::4, ::4], (low_pct, high_pct))
    hi = max(hi, lo + 1)
    return np.clip((arr.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)


def to_rgb(arr8):
    return arr8 if arr8.ndim == 3 else np.repeat(arr8[:, :, None], 3, axis=2)


def to_qimage(arr):
    """uint8 (h,w) or (h,w,3) array -> QImage (copied)."""
    arr = np.ascontiguousarray(to_uint8(arr))
    h, w = arr.shape[:2]
    fmt = QImage.Format_Grayscale8 if arr.ndim == 2 else QImage.Format_RGB888
    return QImage(arr.data, w, h, arr.strides[0], fmt).copy()
