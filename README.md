# spinview_base

A modular, SpinView-like camera application in Python (PyQt5) for FLIR / Teledyne
cameras (Spinnaker SDK / PySpin), built to run on Fedora Linux.

The core is deliberately small: camera selection, live view and the plugin
system. **Everything else is a plugin**, including the feature browser, recording,
histogram, display options and overlays. Experiment-specific features (motors,
stages, analysis, automation) are added as new plugins without touching the core.

---

## Contents
1. [Quick start](#1-quick-start)
2. [Using the application](#2-using-the-application)
3. [Architecture](#3-architecture)
4. [Writing plugins](#4-writing-plugins) – tutorial, hooks, context API, threading
5. [Other extension points](#5-other-extension-points) – camera backends, file formats, feature editors
6. [Recording output format](#6-recording-output-format)
7. [Installing Spinnaker / PySpin on Fedora](#7-installing-spinnaker--pyspin-on-fedora)
8. [Troubleshooting](#8-troubleshooting)

---

## 1. Quick start

```bash
cd ~/Work/spin_base
pip install -r requirements.txt          # PyQt5, numpy, tifffile
python run.py --sim                      # simulated camera, no hardware needed
python run.py                            # real cameras (needs PySpin, see §7)
```

Optional: `pip install -e .` installs the `spinview-base` command and makes
`import spinview_base` work from anywhere (e.g. from Jupyter).

Command line options:

| option | meaning |
|---|---|
| `--sim` | connect the simulated camera and start live view |
| `--plugins DIR` | load plugins from an extra folder (repeatable) |
| `--no-user-plugins` | load only built-in plugins (+ `--plugins` folders) |
| `--enable NAME` / `--disable NAME` | override which plugins load |
| `--list-plugins` | print all discovered plugins and exit |
| `--settings FILE` | use a different settings file (e.g. one per experiment) |

---

## 2. Using the application

| Where | What |
|---|---|
| **Toolbar** | camera list → *Connect* → *▶ Live* (F5). *Fit* (F), *1:1* (1). Mouse wheel zooms, left-drag pans. |
| **Camera features** dock | *Quick* tab with the most used settings, plus the full feature trees (*Camera*, *Device (TL)*, *Stream*), like SpinView. Beginner/Expert/Guru visibility and search. Greyed or read-only means not writable right now (e.g. `ExposureTime` while `ExposureAuto` ≠ Off, or `PixelFormat`/`Width` while streaming: stop live view first). Values refresh every second. The mouse wheel only changes a value after you click into the field. |
| **Display** toolbar | *Auto contrast*, *Saturation* (saturated pixels in red), colormap. These are **display only**: recorded data is never changed. |
| **Overlays** menu | crosshair (C), grid (G), scale bar (B), *Set calibration (µm/pixel)* |
| **Recording** dock | folder, name, format, save every N-th frame, limits, notes; *Record* (Ctrl+R), *Snapshot* (Ctrl+S), *Save view* (PNG including overlays) |
| **Histogram / Log** docks | log-scale histogram with saturated fraction; all messages and plugin errors |
| **Status bar** | pixel value under the cursor, zoom, resolution/pixel format, camera and display fps |
| **Plugins** menu | *Manage plugins…* (enable/disable, see load errors), *Open user plugin folder* |

Settings (dock layout, plugin settings, enabled plugins) are stored in
`~/.config/spinview_base/settings.ini`.

---

## 3. Architecture

```
spin_base/
├── run.py                       start without installing
├── plugins/                     ← YOUR plugins (loaded automatically)
│   ├── _template.py             copy this to start a new plugin
│   ├── roi_intensity.py         example: mouse, overlay, per-frame analysis, CSV column
│   └── exposure_sweep.py        example: automation via camera + Recorder API
└── spinview_base/
    ├── __init__.py              public API (import everything from here)
    ├── app.py                   command line, startup
    ├── plugins.py               Plugin base class, AppContext, discovery, PluginManager
    ├── core/                    no GUI code except Qt threads/settings
    │   ├── frame.py             Frame dataclass
    │   ├── features.py          backend-independent Feature model (+ SimpleFeature)
    │   ├── camera.py            Camera / CameraBackend interfaces, backend registry
    │   ├── acquisition.py       acquisition thread
    │   ├── recording.py         FrameWriter registry, Recorder (writer thread)
    │   ├── imaging.py           display conversions
    │   └── settings.py          INI settings, per-plugin sections
    ├── backends/
    │   ├── spinnaker.py         PySpin → Camera/Feature adapter
    │   └── simulated.py         simulated camera with a realistic feature tree
    ├── gui/
    │   ├── main_window.py       window, toolbar, display loop, plugin dialog
    │   ├── image_view.py        zoom/pan view; overlays & mouse → plugins
    │   └── feature_editors.py   SpinView-like editors for Feature objects
    └── builtin_plugins/         camera_features, display, overlays, histogram,
                                 recorder, log_panel
```

### Data flow

```
                    acquisition thread                                │ GUI thread (~30 Hz)
camera.grab() ─► process_frame (chain) ─► latest frame ─────────────────► display_filter (chain)
                                         └► on_frame_acquired (all)    │   ─► view ─► draw_overlay
                                              └ Recorder ─► writer thread    on_frame_displayed
                                                 (+ frame_metadata)    │
```

* **Camera backends** produce `Frame`s and expose settings as a tree of `Feature`s.
  Nothing outside `backends/` knows about PySpin.
* **Plugins** override *hook* methods and add UI through the `AppContext`.
* The **PluginManager** discovers plugins, loads them in dependency/`order` order,
  calls only the hooks a plugin actually overrides, and isolates errors (a hook
  that raises is logged; a frame hook that fails 10× is disabled, the app keeps running).

---

## 4. Writing plugins

### 4.1 Minimal plugin

Create `spin_base/plugins/hello.py`:

```python
from PyQt5.QtWidgets import QLabel
from spinview_base import Plugin

class Hello(Plugin):
    name = "Hello"
    description = "Shows the mean intensity"

    def setup(self):
        self.label = QLabel("–")
        self.ctx.add_dock(self.label, "Hello", "left")

    def on_frame_displayed(self, frame):
        self.label.setText(f"mean = {frame.data.mean():.1f}")
```

Restart the app. The plugin appears as a dock and in *Plugins → Manage plugins*.
That's all: no registration and no changes to the core.

**Where plugins are found** (each `.py` file or package folder; names starting
with `_` or `.` are skipped):
1. `spin_base/plugins/` (project plugins)
2. `~/.config/spinview_base/plugins/` (personal plugins)
3. folders in `$SPINVIEW_PLUGIN_PATH` (`:`-separated)
4. `--plugins DIR` on the command line

A module may contain several `Plugin` subclasses. A bigger plugin can be a
package (`plugins/my_setup/__init__.py` + other modules); import the
submodules relatively inside it.

### 4.2 Plugin class attributes

| attribute | default | meaning |
|---|---|---|
| `name` | class name | unique; used for settings, `ctx.plugin(name)`, enabling |
| `description` | `""` | shown in the plugin dialog / `--list-plugins` |
| `order` | `100` | load order and call order of hooks (lower first). Built-ins: features 10, display 20, overlays 30, histogram 50, recorder 800, log 900 |
| `requires` | `()` | names of plugins that must be loaded (loaded first; otherwise this plugin is skipped) |
| `enabled_by_default` | `True` | `False` = opt-in via dialog or `--enable` |

Instance attributes: `self.ctx` (AppContext) and `self.settings` (persistent
per-plugin settings, see 4.6).

### 4.3 Hooks

Override only what you need. Hooks you don't override are never called.

| hook | thread | when / purpose |
|---|---|---|
| `setup()` | GUI | build widgets, docks, actions |
| `teardown()` | GUI | app closing: save settings, release hardware |
| `on_camera_opened(camera)` | GUI | camera connected |
| `on_camera_closed()` | GUI | before the camera is closed |
| `on_acquisition_started()` / `on_acquisition_stopped()` | GUI | live view started / about to stop |
| `process_frame(frame) -> frame \| None` | **acq** | modify every frame before display **and** recording (background subtraction, flat field, cropping). Chained in `order`; return `None` to drop the frame |
| `on_frame_acquired(frame)` | **acq** | every frame, read-only (fast analysis, triggers, the Recorder) |
| `frame_metadata(frame) -> dict` | **acq** | extra CSV columns for each recorded frame (e.g. motor angle) |
| `on_frame_displayed(frame)` | GUI | ~30 Hz, frame just shown (update plots/labels) |
| `display_filter(img, frame) -> img` | GUI | display-only transform; `img` starts as `frame.data`, chained in `order` |
| `draw_overlay(painter, view)` | GUI | draw on the image; painter is in **image pixel coordinates**. `painter.resetTransform()` switches to screen pixels. Use `pen.setCosmetic(True)` for constant line width |
| `on_image_mouse(event) -> bool` | GUI | `ImageMouseEvent(kind, x, y, button, buttons, modifiers, in_image)`, `kind` ∈ press/move/release/double. Return `True` to consume (prevents panning for that drag) |
| `on_recording_started(path_base)` / `on_recording_stopped(path_base)` | GUI | recording began / ended |
| `recording_metadata() -> dict` | GUI | stored in `<recording>_meta.json` under the plugin name |

**Two ways to get a value into the recording CSV:**
* put a scalar into `frame.meta[...]` in `process_frame` (computed from the image), or
* return it from `frame_metadata(frame)` (state from outside the image, e.g. a motor angle).

### 4.4 The context: `self.ctx`

```python
# state
ctx.camera              # current Camera or None
ctx.acquiring           # live view running?
ctx.latest_frame()      # last processed Frame or None
ctx.view                # ImageView (QGraphicsView): .zoom, .image_size, .fit(), .zoom_to(f)
ctx.plugin("Recorder")  # another plugin instance (None if not loaded)
ctx.events              # Qt signals: log, camera_opened, camera_closed, acquisition_started/stopped,
                        #   frame_displayed, recording_started/stopped (connect widgets directly)
# actions
ctx.log("text", level="info"|"warning"|"error")   # any thread
ctx.run_in_gui(fn)                                 # call fn() in the GUI thread (from acq-thread hooks)
ctx.request_repaint()                              # redraw overlays
ctx.start_acquisition(); ctx.stop_acquisition()
# UI
ctx.add_dock(widget, "Title", area="left|right|top|bottom", tabify_with="Other title")
ctx.add_toolbar_action("Text", callback, checkable=False, shortcut="Ctrl+K", toolbar="Plugins")
ctx.add_toolbar_widget(widget, toolbar="Plugins")
ctx.add_menu_action("Tools/Submenu", "Text", callback, checkable=False, shortcut=None)
ctx.add_status_widget(widget)
# extension registries
ctx.register_camera_backend(cls)
ctx.register_writer(cls)
```

### 4.5 Controlling the camera from a plugin

Features are addressed by their GenICam name. Enum values are their symbolic names:

```python
cam = self.ctx.camera
cam.get("ExposureTime")            # value or None (missing/unreadable)
cam.set("ExposureAuto", "Off")     # raises on invalid value / not writable
cam.set("ExposureTime", 5000.0)    # µs
cam.set("TriggerSoftware", None)   # commands are executed
f = cam.feature("Gain")            # Feature object
f.limits(); f.writable(); f.entries(); f.to_string()
cam.settings_summary()             # dict of the important settings
```

Some features can only be changed while not streaming (`PixelFormat`, `Width`, ...):
`ctx.stop_acquisition()` → `cam.set(...)` → `ctx.start_acquisition()`.

### 4.6 Settings

```python
self.settings.get("speed", 1000)       # converted to the type of the default
self.settings.set("speed", 1500)
```
Stored in `settings.ini` under `[plugin.<name>]`. Typically read in `setup()`
and written in `teardown()`.

### 4.7 Using other plugins (e.g. recording)

```python
class MotorSync(Plugin):
    requires = ("Recorder",)
    def start_move(self):
        self.ctx.plugin("Recorder").start_recording(name="rotation")
        ...
```

Recorder API: `start_recording(name=None) -> path_base`, `stop_recording()`,
`is_recording`, `snapshot(suffix="") -> path`, `save_view(suffix="") -> path`.
Overlays API: `ctx.plugin("Overlays").um_per_px` (0 = not calibrated).

To offer your own API, just add public methods to your plugin and document them
in its module docstring.

### 4.8 Threading rules (important)

* Hooks marked **acq** run in the acquisition thread, once per camera frame.
  Keep them fast (the camera waits) and **never touch Qt widgets** there.
  Store results in `frame.meta` or plugin attributes and display them in
  `on_frame_displayed`, or use `ctx.run_in_gui(fn)`.
* `frame.data` is shared: in `process_frame` return a new frame
  (`frame.replace(data=new_array)`) instead of modifying the array in place.
* Long tasks in the GUI thread (moving a stage, waiting) freeze the UI. Use
  `QTimer.singleShot` step-by-step (see `exposure_sweep.py`), or a `QThread`
  / `threading.Thread` that reports back with `ctx.run_in_gui` or Qt signals.
* Hardware with blocking I/O (serial ports, stages): own worker thread with a
  command queue; the plugin's public methods only enqueue commands.

### 4.9 Recipes

**Background subtraction (affects display and recording):**
```python
class Background(Plugin):
    name = "Background"
    def setup(self):
        self.bg = None
        self.ctx.add_toolbar_action("Take background", self.take)
    def take(self):
        f = self.ctx.latest_frame()
        self.bg = None if f is None else f.data.astype("float32")
    def process_frame(self, frame):
        if self.bg is None or self.bg.shape != frame.data.shape:
            return frame
        d = frame.data.astype("float32") - self.bg + frame.full_scale / 2
        return frame.replace(data=d.clip(0, frame.full_scale).astype(frame.data.dtype))
```

**Hardware device with its own dock (e.g. rotation stage):** worker thread with
a command queue for the serial port, dock with buttons that call public methods,
`frame_metadata()` returning `{"angle_deg": self.angle}` so every recorded frame
has the angle, `recording_metadata()` with the device settings,
`teardown()` closing the port.

**Click to measure:** `on_image_mouse` stores points, `draw_overlay` draws them,
`ctx.plugin("Overlays").um_per_px` converts to µm.

### 4.10 Debugging plugins

* Import errors and exceptions in hooks appear in the **Log** dock (with traceback)
  and on the terminal (errors).
* *Plugins → Manage plugins* shows the status of each plugin (hover over "error").
* `python run.py --sim --no-user-plugins --plugins plugins_dev/` tests a plugin
  in isolation; `--list-plugins` checks discovery.

---

## 5. Other extension points

### 5.1 Camera backend (another camera type)

```python
from spinview_base import Camera, CameraBackend, CameraInfo, Frame, register_backend
from spinview_base.core.features import SimpleFeature, FeatureType, category

class MyCamera(Camera):
    name = "My camera"
    def __init__(self):
        self._tree = category("Root", [
            SimpleFeature("ExposureTime", FeatureType.FLOAT, 1000.0, unit="us",
                          limits=(10, 1e6, None), on_set=self._apply_exposure)])
    def feature_trees(self): return {"Camera": self._tree}
    def start(self): ...
    def stop(self): ...
    def grab(self, timeout_ms=1000): return Frame(data=...)   # or None on timeout
    def close(self): ...

@register_backend
class MyBackend(CameraBackend):
    name = "MyBackend"
    @classmethod
    def is_available(cls): return True, ""
    def list_cameras(self): return [CameraInfo(self.name, 0, "My camera #0")]
    def open(self, info): return MyCamera()
```

Put it into `spinview_base/backends/` (and import it in `backends/__init__.py`)
or into a plugin module (the registration runs on import; call
`self.ctx.window.scan_cameras()` in `setup()` to refresh the list).
`backends/simulated.py` is a complete small example; `backends/spinnaker.py`
shows how to adapt a GenICam node map (`Feature` subclass).

### 5.2 Recording file format

```python
from spinview_base import FrameWriter, register_writer

@register_writer
class NpyWriter(FrameWriter):
    name = "NumPy files"
    extension = ""
    def __init__(self, path_base, fps_hint=30.0):
        super().__init__(path_base, fps_hint); import os; os.makedirs(path_base); self.n = 0
    def write(self, frame):
        import numpy as np; np.save(f"{self.path_base}/{self.n:06d}.npy", frame.data); self.n += 1
    def close(self): pass
```

### 5.3 Feature editor for a feature type

`spinview_base.gui.feature_editors.EDITORS` maps `FeatureType → editor class`.
Subclass `FeatureEditor` (implement `_read()`, call `self._write(value)`) and
replace the entry.

### 5.4 When to change the core

Only if something cannot be expressed with hooks or the context, e.g. a new
hook type. Then: add the default method to `Plugin` in `plugins.py` (it becomes a
hook automatically), add a dispatch call in the core, and document it in the
tables above and in `CLAUDE.md`.

---

## 6. Recording output format

`Record` with name `rec` creates (timestamp `YYYY-MM-DD_HH-MM-SS`):

| file | content |
|---|---|
| `rec_<ts>.tif` | multi-page BigTIFF, raw bit depth (or `.avi` / folder of TIFFs, depending on format) |
| `rec_<ts>_frames.csv` | `index, camera_frame_id, camera_timestamp_ns, pc_time_s, t_rel_s` + scalar `frame.meta` values + `frame_metadata()` columns |
| `rec_<ts>_meta.json` | camera settings, `recording_metadata()` of all plugins, notes, format |

Reading in Python:
```python
import tifffile, pandas as pd, json
stack = tifffile.imread("rec_2026-10-12_14-00-00.tif")         # (n, h, w)
frames = pd.read_csv("rec_2026-10-12_14-00-00_frames.csv")
meta = json.load(open("rec_2026-10-12_14-00-00_meta.json"))
```

`camera_timestamp_ns` is the camera clock (best for frame intervals);
`pc_time_s` is the PC clock (for synchronising with other devices).

---

## 7. Installing Spinnaker / PySpin on Fedora

**Status:** installed and verified on 2026-10-12. Versions: Fedora 44, glibc 2.43,
Spinnaker 4.4.0.246 (Ubuntu 24.04 "noble" packages), PySpin cp312 in `~/.venv/base`.

Teledyne FLIR only ships Spinnaker for Ubuntu (`.deb`). On Fedora the packages are
unpacked by hand, and two problems have to be fixed:

| problem | cause | fix |
|---|---|---|
| `libavcodec.so.60 … not found` | Spinnaker links FFmpeg 6; Fedora 44 has FFmpeg 8 | build FFmpeg 6.1.x from source (shared, minimal) into `/opt/spinnaker/lib` |
| `libSpinnaker.so.4: cannot enable executable stack` | libSpinnaker/libSpinVideo are flagged "executable stack"; glibc ≥ 2.41 refuses to load them | `patchelf --clear-execstack` on both libraries |

Procedure (repeat for a new Spinnaker version):

1. Download from the Spinnaker SDK page (Teledyne FLIR login):
   *Spinnaker SDK – Linux Ubuntu amd64* and *Spinnaker Python* (same version, cp312).
2. Unpack the archive, then extract `data.tar.zst` of these packages into a staging folder
   (`ar x pkg.deb && tar --zstd -xf data.tar.zst -C stage`):
   `libgentl`, `libspinnaker`, `libspinvideo`, `spinupdate`, `spinview-qt` (optional, SpinView GUI).
3. FFmpeg 6 (verify the GPG signature, key `FCF9 86EA … D676 58D8` from ffmpeg.org):
   ```bash
   ./configure --prefix=$PWD/inst --enable-shared --disable-static --disable-programs \
       --disable-doc --disable-x86asm --disable-autodetect --disable-avdevice \
       --disable-postproc --disable-avfilter
   make -j$(nproc) && make install
   cp -a inst/lib/lib{avcodec,avformat,avutil,swscale,swresample}.so.* stage/opt/spinnaker/lib/
   ```
   (Only these libraries are needed, without external codecs. They have their own sonames
   (`.so.60`), so they don't conflict with Fedora's FFmpeg.)
4. `pip install patchelf` →
   `patchelf --clear-execstack stage/opt/spinnaker/lib/{libSpinnaker,libSpinVideo}.so.4.*`
5. Test **before installing**: `LD_LIBRARY_PATH=stage/opt/spinnaker/lib python -c "import PySpin; …"`
6. Install as root:
   * copy `stage/opt/spinnaker` → `/opt/spinnaker` (owner root), `etc/ld.so.conf.d/libspinnaker.conf`
     → `/etc/ld.so.conf.d/`, `restorecon -R /opt/spinnaker`, `ldconfig`;
   * udev rule `/etc/udev/rules.d/40-flir-spinnaker.rules` (vendors `1e10`, `1724`,
     `GROUP="flirimaging", MODE="0664", TAG+="uaccess"`), group `flirimaging` + user,
     `udevadm control --reload-rules && udevadm trigger`;
   * `/etc/profile.d/setup_spinnaker_gentl_64.sh` exporting `SPINNAKER_GENTL64_CTI` and
     `GENICAM_GENTL64_PATH` (`/opt/spinnaker/lib/spinnaker-gentl`). PySpin also works
     without them, but other GenTL tools need them;
   * USB buffer: **`usbcore` is built into the Fedora kernel, so `/etc/modprobe.d` options are
     ignored.** Use a boot argument instead:
     `grubby --update-kernel=ALL --args="usbcore.usbfs_memory_mb=1000"`.
7. `pip install spinnaker_python-<ver>-cp312-cp312-linux_x86_64.whl` (needs numpy ≥ 2).
8. Log out and back in (groups `flirimaging`, `dialout`).
9. Test: `python -c "import PySpin; s=PySpin.System.GetInstance(); print(s.GetCameras().GetSize())"`.
   FLIR's own SpinView: `/opt/spinnaker/bin/spinview` (or the menu entry).

Uninstall: remove `/opt/spinnaker`, `/etc/ld.so.conf.d/libspinnaker.conf` (then `ldconfig`),
the udev rule, `/etc/profile.d/setup_spinnaker_gentl_64.sh`,
`/usr/share/applications/spinview.desktop`, and run `pip uninstall spinnaker-python`.

Close SpinView (or any other program using the camera) before connecting.

---

## 8. Troubleshooting

| problem | fix |
|---|---|
| `Could not load the Qt platform plugin "xcb"` | `opencv-python` ships its own Qt. Use `pip install opencv-python-headless` instead (the app already protects against it, but importing `cv2` in your own plugin at module level can still trigger it: use `spinview_base.core.recording.import_cv2()`). |
| "Backend 'Spinnaker' unavailable" | PySpin is not installed in this Python environment (§7). |
| Camera listed but cannot open | another program uses it (SpinView), or missing udev rule (§7). |
| Low frame rate / incomplete frames | check `cat /sys/module/usbcore/parameters/usbfs_memory_mb` is 1000 (§7), check `DeviceLinkThroughputLimit`, reduce ROI. |
| `cannot enable executable stack` after a Spinnaker update | re-run `patchelf --clear-execstack` on the new libraries (§7 step 4). |
| A feature is greyed out | not writable now: auto mode on, or streaming (stop live view). |
| Plugin doesn't appear | file name starts with `_`? `--list-plugins`, check the Log dock for import errors. |
| Serial device permission denied | `sudo usermod -aG dialout $USER`, then log out/in. |
