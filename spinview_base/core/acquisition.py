"""Acquisition thread: camera -> processors -> (latest frame, sinks)."""
import threading
import time

from PyQt5.QtCore import QThread, pyqtSignal


class AcquisitionThread(QThread):
    """Pulls frames from the camera as fast as they arrive.

    process(frame) -> frame | None   chain of processing hooks (None = drop)
    deliver(frame)                   called for every processed frame (recording, ...)
    The GUI polls `take_latest()` at display rate.
    """
    error = pyqtSignal(str)

    def __init__(self, camera, process=None, deliver=None, timeout_ms=1000, parent=None):
        super().__init__(parent)
        self.camera = camera
        self.process = process or (lambda f: f)
        self.deliver = deliver or (lambda f: None)
        self.timeout_ms = timeout_ms
        self._running = False
        self._lock = threading.Lock()
        self._latest = None
        self._new = False
        self.fps = 0.0
        self.frames = 0

    def run(self):
        self._running = True
        try:
            self.camera.start()
        except Exception as e:
            self.error.emit(f"Could not start acquisition: {e}")
            return
        t0, n = time.time(), 0
        try:
            while self._running:
                frame = self.camera.grab(self.timeout_ms)
                if frame is None:
                    continue
                frame = self.process(frame)
                if frame is None:
                    continue
                with self._lock:
                    self._latest, self._new = frame, True
                self.frames += 1
                n += 1
                now = time.time()
                if now - t0 >= 1.0:
                    self.fps, t0, n = n / (now - t0), now, 0
                self.deliver(frame)
        except Exception as e:
            self.error.emit(f"Acquisition error: {e}")
        finally:
            try:
                self.camera.stop()
            except Exception as e:
                self.error.emit(f"Could not stop acquisition: {e}")

    def stop(self):
        self._running = False
        self.wait(max(5000, 3 * self.timeout_ms))

    def take_latest(self):
        """Newest frame if one arrived since the last call, else None."""
        with self._lock:
            if not self._new:
                return None
            self._new = False
            return self._latest

    def latest(self):
        with self._lock:
            return self._latest
