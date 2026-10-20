"""Main window: camera selection, live view, status bar. Everything else is a plugin."""
import gc
import time

import numpy as np
from PyQt5.QtCore import Qt, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QMainWindow, QMenu, QMessageBox,
    QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QHeaderView,
)

from .. import __version__
from ..core.acquisition import AcquisitionThread
from ..core.camera import CameraManager
from ..core.imaging import to_qimage
from ..core.settings import config_dir
from ..plugins import AppContext, Events, PluginManager
from .image_view import ImageView


class MainWindow(QMainWindow):
    def __init__(self, settings, plugin_entries, disabled=(), enabled=(), auto_sim=False):
        super().__init__()
        self.setWindowTitle(f"spinview_base {__version__}")
        self.settings = settings
        self.core_settings = settings.section("core")
        self.events = Events()
        self.camera = None
        self.acq = None
        self.docks = {}
        self._toolbars = {}
        self._menus = {}
        self._last_frame = None
        self._disp_n, self._disp_t, self.display_fps = 0, time.time(), 0.0
        self.log_history = []
        self.events.log.connect(self._on_log)

        # --- central view -----------------------------------------------------
        self.view = ImageView()
        self.setCentralWidget(self.view)
        self.view.cursor_moved.connect(self._on_cursor)
        self.view.zoom_changed.connect(lambda z: self.zoom_lbl.setText(f"{z * 100:.0f} %"))

        # --- menus & main toolbar -------------------------------------------------
        self.menu("File").addAction("Quit", self.close, QKeySequence.Quit)
        self.view_menu = self.menu("View")
        self.view_menu.addAction("Fit to window", self.view.fit, QKeySequence("F"))
        self.view_menu.addAction("Zoom 1:1", lambda: self.view.zoom_to(1.0), QKeySequence("1"))
        self.view_menu.addSeparator()
        pm = self.menu("Plugins")
        pm.addAction("Manage plugins…", self._plugin_dialog)
        pm.addAction("Open user plugin folder", self._open_plugin_folder)
        self.menu("Help").addAction("About", self._about)

        tb = self.toolbar("Main")
        self.cam_combo = QComboBox()
        self.cam_combo.setMinimumWidth(240)
        tb.addWidget(self.cam_combo)
        tb.addAction("⟳", self.scan_cameras).setToolTip("Rescan cameras")
        self.act_connect = tb.addAction("Connect", self.toggle_camera)
        self.act_live = tb.addAction("▶ Live", self.toggle_live)
        self.act_live.setShortcut(QKeySequence("F5"))
        self.act_live.setEnabled(False)
        tb.addSeparator()
        tb.addAction("Fit", self.view.fit)
        tb.addAction("1:1", lambda: self.view.zoom_to(1.0))

        # --- status bar -------------------------------------------------------------
        self.px_lbl, self.zoom_lbl, self.fps_lbl = QLabel(), QLabel(), QLabel()
        for w in (self.px_lbl, self.zoom_lbl, self.fps_lbl):
            self.statusBar().addPermanentWidget(w)

        # --- plugins ----------------------------------------------------------------
        self.cameras = CameraManager(log=lambda m: self.events.log.emit(m, "warning"))
        self.plugins = PluginManager(log=lambda m, lvl="info": self.events.log.emit(m, lvl))
        self.ctx = AppContext(self, self.plugins, settings)
        self.plugins.load(self.ctx, plugin_entries, disabled, enabled)
        self.view.overlay_painter = self.plugins.draw_overlay
        self.view.mouse_handler = self.plugins.mouse
        ev = self.events   # signals -> plugin hooks
        ev.camera_opened.connect(lambda c: self.plugins.call("on_camera_opened", c))
        ev.camera_closed.connect(lambda: self.plugins.call("on_camera_closed"))
        ev.acquisition_started.connect(lambda: self.plugins.call("on_acquisition_started"))
        ev.acquisition_stopped.connect(lambda: self.plugins.call("on_acquisition_stopped"))
        ev.recording_started.connect(lambda p: self.plugins.call("on_recording_started", p))
        ev.recording_stopped.connect(lambda p: self.plugins.call("on_recording_stopped", p))

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_display)
        self._timer.start(int(1000 / self.core_settings.get("display_fps", 30)))

        geo = self.core_settings.get("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
            self.restoreState(self.core_settings.get("state"))
        else:
            self.resize(1600, 950)

        self.scan_cameras()
        if auto_sim:
            idx = self.cam_combo.findText("Simulated camera")
            if idx >= 0:
                self.cam_combo.setCurrentIndex(idx)
                self.toggle_camera()
                self.start_live()

    # ------------------------------------------------------------------ UI helpers
    def toolbar(self, name):
        if name not in self._toolbars:
            tb = QToolBar(name)
            tb.setObjectName(f"toolbar:{name}")
            self.addToolBar(tb)
            self._toolbars[name] = tb
        return self._toolbars[name]

    def menu(self, path):
        """Menu by path "A/B" (created on demand, Help stays last)."""
        if path in self._menus:
            return self._menus[path]
        parts = path.split("/")
        if len(parts) == 1:
            m = QMenu(parts[0], self)
            help_menu = self._menus.get("Help")
            if help_menu is not None:   # keep Help last
                self.menuBar().insertMenu(help_menu.menuAction(), m)
            else:
                self.menuBar().addMenu(m)
        else:
            m = self.menu("/".join(parts[:-1])).addMenu(parts[-1])
        self._menus[path] = m
        return m

    def _on_log(self, msg, level):
        line = f"{time.strftime('%H:%M:%S')}  [{level}] {msg}"
        self.log_history.append(line)
        del self.log_history[:-2000]
        self.statusBar().showMessage(msg.splitlines()[0] if msg else "", 6000)
        if level == "error":
            print(line)

    def log(self, msg, level="info"):
        self.events.log.emit(msg, level)

    # ------------------------------------------------------------------ camera
    def scan_cameras(self):
        if self.camera is not None:
            return
        self.cam_combo.clear()
        for info in self.cameras.list_cameras():
            self.cam_combo.addItem(info.label, info)
        if self.cam_combo.count() == 0:
            self.log("No cameras found", "warning")

    def toggle_camera(self):
        if self.camera is None:
            self.open_camera(self.cam_combo.currentData())
        else:
            self.close_camera()

    def open_camera(self, info):
        if info is None:
            return
        try:
            self.camera = self.cameras.open(info)
        except Exception as e:
            self.log(f"Could not open {info.label}: {e}", "error")
            return
        self.log(f"Connected: {self.camera.name}")
        self.act_connect.setText("Disconnect")
        self.act_live.setEnabled(True)
        self.cam_combo.setEnabled(False)
        self.events.camera_opened.emit(self.camera)

    def close_camera(self):
        if self.camera is None:
            return
        self.stop_live()
        self.events.camera_closed.emit()
        name = self.camera.name
        try:
            self.camera.close()
        except Exception as e:
            self.log(f"Error closing camera: {e}", "error")
        self.camera = None
        gc.collect()
        self.log(f"Disconnected: {name}")
        self.act_connect.setText("Connect")
        self.act_live.setEnabled(False)
        self.cam_combo.setEnabled(True)

    # ------------------------------------------------------------------ acquisition
    def toggle_live(self):
        self.stop_live() if self.acq else self.start_live()

    def start_live(self):
        if self.acq is not None or self.camera is None:
            return
        self.acq = AcquisitionThread(self.camera, process=self._process, deliver=self._deliver,
                                     parent=self)
        self.acq.error.connect(lambda m: (self.log(m, "error"), QTimer.singleShot(0, self.stop_live)))
        self.acq.start()
        self.act_live.setText("■ Stop")
        self.events.acquisition_started.emit()

    def stop_live(self):
        if self.acq is None:
            return
        self.events.acquisition_stopped.emit()   # e.g. recorder finishes first
        self.acq.stop()
        self.acq = None
        self.act_live.setText("▶ Live")

    def _process(self, frame):          # acquisition thread
        if self.plugins.has("process_frame"):
            frame = self.plugins.process_frame(frame)
        return frame

    def _deliver(self, frame):          # acquisition thread
        if self.plugins.has("on_frame_acquired"):
            self.plugins.call("on_frame_acquired", frame)

    def _update_display(self):
        if self.acq is None:
            return
        frame = self.acq.take_latest()
        if frame is None:
            return
        self._last_frame = frame
        img = self.plugins.display_filter(frame.data, frame) if self.plugins.has(
            "display_filter") else frame.data
        self.view.set_image(to_qimage(img))
        self.plugins.call("on_frame_displayed", frame)
        self.events.frame_displayed.emit(frame)
        self._disp_n += 1
        now = time.time()
        if now - self._disp_t >= 1:
            self.display_fps = self._disp_n / (now - self._disp_t)
            self._disp_n, self._disp_t = 0, now
            self.fps_lbl.setText(f"{frame.width}×{frame.height} {frame.pixel_format}   "
                                 f"camera {self.acq.fps:.1f} fps   display {self.display_fps:.1f} fps")

    def _on_cursor(self, x, y):
        f = self._last_frame
        if f is None:
            return
        xi, yi = int(np.floor(x)), int(np.floor(y))
        if 0 <= xi < f.width and 0 <= yi < f.height:
            v = f.data[yi, xi]
            self.px_lbl.setText(f"({xi}, {yi}) = {v.tolist() if hasattr(v, 'tolist') else v}")
        else:
            self.px_lbl.setText("")

    # ------------------------------------------------------------------ dialogs
    def _plugin_dialog(self):
        PluginDialog(self).exec_()

    def _open_plugin_folder(self):
        d = config_dir() / "plugins"
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def _about(self):
        from ..plugins import default_plugin_dirs
        QMessageBox.about(self, "About", (
            f"<b>spinview_base {__version__}</b><br>Modular SpinView-like camera app.<br><br>"
            f"Settings: {self.settings.path}<br>Plugin folders:<br>"
            + "<br>".join(str(d) for d in default_plugin_dirs())))

    # ------------------------------------------------------------------ close
    def closeEvent(self, ev):
        self.stop_live()
        self.close_camera()
        self.plugins.teardown()
        self.core_settings.set("geometry", self.saveGeometry())
        self.core_settings.set("state", self.saveState())
        self.settings.sync()
        self.cameras.release()
        super().closeEvent(ev)


class PluginDialog(QDialog):
    """List of discovered plugins with enable checkboxes (applied on restart)."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Plugins")
        self.resize(900, 420)
        self.win = win
        core = win.core_settings
        disabled = set(core.get("disabled_plugins", []))
        enabled = set(core.get("enabled_plugins", []))
        entries = win.plugins.entries
        t = QTableWidget(len(entries), 5)
        t.setHorizontalHeaderLabels(["On", "Name", "Status", "Description", "Source"])
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.boxes = []
        for r, e in enumerate(entries):
            name = e.cls.name
            on = name not in disabled and (e.cls.enabled_by_default or name in enabled)
            box = QCheckBox()
            box.setChecked(on)
            t.setCellWidget(r, 0, box)
            self.boxes.append((e, box))
            status = ("loaded" if name in win.plugins.plugins else
                      "error" if name in win.plugins.failed else "off")
            for c, text in enumerate([name, status, e.cls.description,
                                      ("built-in: " if e.builtin else "") + e.source], 1):
                it = QTableWidgetItem(text)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c == 2 and name in win.plugins.failed:
                    it.setToolTip(win.plugins.failed[name])
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        lay = QVBoxLayout(self)
        lay.addWidget(t)
        lay.addWidget(QLabel("Changes take effect after restarting the application."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _save(self):
        dis = [e.cls.name for e, b in self.boxes if not b.isChecked() and e.cls.enabled_by_default]
        en = [e.cls.name for e, b in self.boxes if b.isChecked() and not e.cls.enabled_by_default]
        self.win.core_settings.set("disabled_plugins", dis)
        self.win.core_settings.set("enabled_plugins", en)
        self.accept()
