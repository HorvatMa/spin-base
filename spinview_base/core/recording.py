"""Recording frames to disk: pluggable writers + background recorder.

A recording `<base>` produces
    <base>.<ext>          image data (written by a FrameWriter)
    <base>_frames.csv     one row per saved frame (camera id/timestamp, PC time,
                          scalar values of frame.meta, plugin frame metadata)
    <base>_meta.json      camera settings, plugin metadata, notes

New file formats: subclass FrameWriter and decorate with @register_writer.
"""
import csv
import importlib.util
import json
import os
import queue
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from .imaging import to_uint8

WRITERS = {}


def register_writer(cls):
    """Class decorator: make a FrameWriter selectable in the recorder."""
    WRITERS[cls.name] = cls
    return cls


def available_writers():
    return {n: c for n, c in WRITERS.items() if c.is_available()}


class FrameWriter(ABC):
    name = ""            # shown in the format list
    extension = ""       # e.g. ".tif"; "" for a folder of files
    lossless = True

    @classmethod
    def is_available(cls):
        return True

    def __init__(self, path_base, fps_hint=30.0):
        self.path_base = path_base
        self.fps_hint = fps_hint

    @abstractmethod
    def write(self, frame):
        """Write one Frame."""

    @abstractmethod
    def close(self):
        pass


@register_writer
class TiffStackWriter(FrameWriter):
    name = "TIFF stack (lossless)"
    extension = ".tif"

    @classmethod
    def is_available(cls):
        return importlib.util.find_spec("tifffile") is not None

    def __init__(self, path_base, fps_hint=30.0):
        super().__init__(path_base, fps_hint)
        import tifffile
        self._tw = tifffile.TiffWriter(path_base + self.extension, bigtiff=True)

    def write(self, frame):
        self._tw.write(frame.data, contiguous=True,
                       photometric="rgb" if frame.is_color else "minisblack")

    def close(self):
        self._tw.close()


@register_writer
class TiffSequenceWriter(FrameWriter):
    name = "TIFF files (one per frame)"
    extension = ""

    @classmethod
    def is_available(cls):
        return importlib.util.find_spec("tifffile") is not None

    def __init__(self, path_base, fps_hint=30.0):
        super().__init__(path_base, fps_hint)
        import tifffile
        self._tifffile = tifffile
        os.makedirs(path_base, exist_ok=True)
        self._n = 0

    def write(self, frame):
        self._tifffile.imwrite(os.path.join(self.path_base, f"{self._n:06d}.tif"), frame.data)
        self._n += 1

    def close(self):
        pass


def import_cv2():
    """Import OpenCV without letting the pip 'opencv-python' wheel redirect Qt's
    plugin path (that crashes PyQt5 with 'could not load the Qt platform plugin xcb')."""
    saved = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH")
    import cv2
    if saved is None:
        os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    else:
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = saved
    return cv2


@register_writer
class AviWriter(FrameWriter):
    name = "AVI MJPG (8-bit, compressed)"
    extension = ".avi"
    lossless = False

    @classmethod
    def is_available(cls):
        return importlib.util.find_spec("cv2") is not None

    def __init__(self, path_base, fps_hint=30.0):
        super().__init__(path_base, fps_hint)
        self._cv2 = import_cv2()
        self._vw = None

    def write(self, frame):
        data = to_uint8(frame.data)
        if self._vw is None:
            h, w = data.shape[:2]
            self._vw = self._cv2.VideoWriter(
                self.path_base + self.extension, self._cv2.VideoWriter_fourcc(*"MJPG"),
                max(1.0, self.fps_hint), (w, h), isColor=data.ndim == 3)
        if data.ndim == 3:
            data = data[:, :, ::-1]  # RGB -> BGR
        self._vw.write(np.ascontiguousarray(data))

    def close(self):
        if self._vw is not None:
            self._vw.release()


def save_image(path_base, frame):
    """Save a single frame losslessly (TIFF, or PNG if tifffile is missing)."""
    Path(path_base).parent.mkdir(parents=True, exist_ok=True)
    if importlib.util.find_spec("tifffile") is not None:
        import tifffile
        path = path_base + ".tif"
        tifffile.imwrite(path, frame.data)
    else:
        from .imaging import to_qimage
        path = path_base + ".png"
        to_qimage(frame.data).save(path)
    return path


_BASE_COLUMNS = ["index", "camera_frame_id", "camera_timestamp_ns", "pc_time_s", "t_rel_s"]


class Recorder:
    """Writes frames in a background thread.

    push(frame) is called from the acquisition thread for every frame;
    `frame_meta(frame) -> dict` (optional) adds per-frame CSV columns.
    """

    def __init__(self, path_base, writer_name, every_n=1, max_frames=0, max_seconds=0.0,
                 metadata=None, frame_meta=None, fps_hint=30.0, queue_size=200):
        self.path_base = path_base
        self.writer_cls = WRITERS[writer_name]
        self.every_n = max(1, int(every_n))
        self.max_frames = int(max_frames)
        self.max_seconds = float(max_seconds)
        self.metadata = metadata or {}
        self.frame_meta = frame_meta or (lambda f: {})
        self.fps_hint = fps_hint
        self.received = self.saved = self.dropped = 0
        self.finished = False
        self.error = None
        self.t0 = None
        self._q = queue.Queue(maxsize=queue_size)
        self._thread = None
        self._columns = None

    @property
    def elapsed(self):
        return time.time() - self.t0 if self.t0 else 0.0

    @property
    def queued(self):
        return self._q.qsize()

    def start(self):
        Path(self.path_base).parent.mkdir(parents=True, exist_ok=True)
        meta = dict(self.metadata, started=time.strftime("%Y-%m-%d %H:%M:%S"),
                    format=self.writer_cls.name, every_n=self.every_n)
        with open(self.path_base + "_meta.json", "w") as f:
            json.dump(meta, f, indent=2, default=str)
        self._writer = self.writer_cls(self.path_base, self.fps_hint / self.every_n)
        self._csv_file = open(self.path_base + "_frames.csv", "w", newline="")
        self._csv = csv.writer(self._csv_file)
        self.t0 = time.time()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def push(self, frame):
        if self.finished:
            return
        n = self.received
        self.received += 1
        if n % self.every_n:
            return
        if self.max_seconds and self.elapsed >= self.max_seconds:
            self.finished = True
            return
        extra = {k: v for k, v in frame.meta.items()
                 if isinstance(v, (int, float, str, bool, np.number))}
        try:
            extra.update(self.frame_meta(frame))
        except Exception as e:
            extra["frame_meta_error"] = str(e)
        try:
            self._q.put_nowait((frame, extra))
        except queue.Full:
            self.dropped += 1
            return
        if self.max_frames and self.saved + self._q.qsize() >= self.max_frames:
            self.finished = True

    def _run(self):
        try:
            while True:
                item = self._q.get()
                if item is None:
                    break
                frame, extra = item
                if self._columns is None:  # header from the first frame
                    self._columns = list(extra)
                    self._csv.writerow(_BASE_COLUMNS + self._columns)
                self._writer.write(frame)
                self._csv.writerow(
                    [self.saved, frame.frame_id, frame.timestamp_ns, f"{frame.pc_time:.6f}",
                     f"{frame.pc_time - self.t0:.6f}"] + [extra.get(c, "") for c in self._columns])
                self.saved += 1
        except Exception as e:
            self.error = str(e)
            self.finished = True
        finally:
            try:
                self._writer.close()
            finally:
                self._csv_file.close()

    def stop(self):
        """Finish writing; returns an error message or None."""
        self.finished = True
        if self._thread is not None:
            while self._thread.is_alive():  # writer may have died on an error
                try:
                    self._q.put(None, timeout=0.2)
                    break
                except queue.Full:
                    pass
            self._thread.join()
            self._thread = None
        return self.error
