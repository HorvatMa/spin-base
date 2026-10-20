# CLAUDE.md — spin_base (spinview_base)

Context for extending this app. The workspace rules in `../CLAUDE.md` apply
(ask before changing existing code; English; never edit a CLAUDE.md without approval).

## What this is
A modular, SpinView-like camera GUI (PyQt5 + numpy) for FLIR/Teledyne cameras via
PySpin, running on **Fedora**. It is the base for future experiment GUIs (e.g. the
dynamic-cell rotation experiment, later ferronematic (F7) experiments). Experiment
features are added as **plugins**, not by editing the core.

Related: `../dynamic_cell/experiment_control/control_gui/` is an older single-purpose
app (camera + serial rotation motor) written before this one. Its `motor.py` (serial
worker thread + `S`/`RESET_POS`/`GX` protocol, 3200 steps/rev) is the reference for
porting the motor to a plugin here.

## Run / test
```bash
cd ~/Work/spin_base
python run.py --sim                       # simulated camera
python run.py --list-plugins
QT_QPA_PLATFORM=offscreen python …        # headless tests
```
* PySpin status: **installed** (2026-10-12): Spinnaker 4.4.0.246 in `/opt/spinnaker`,
  PySpin cp312 in `~/.venv/base` (run the app with that Python). Fedora needed an
  FFmpeg 6 build and `patchelf --clear-execstack`; on a Spinnaker update, repeat
  README §7. Without hardware, test with the simulated backend.
* There is no automated test suite yet. Verify changes by a headless script that
  starts `MainWindow` with `auto_sim=True`, drives plugins via
  `win.ctx.plugin(name)`, uses `QTimer.singleShot` and checks output files; look
  at a `win.grab()` screenshot for layout.
* Delete `__pycache__/` folders after testing.

## Architecture (keep these invariants)
* `spinview_base/__init__.py` = public API. Plugins import only from `spinview_base`
  (plus `spinview_base.core.*` helpers). Don't break these names.
* `core/` has no widgets. `backends/` is the only place that knows PySpin.
* Camera settings use the `Feature` model (`core/features.py`): ENUM values are
  symbolic strings, INTEGER/FLOAT have `limits() -> (min, max, inc)`.
  `Camera.get/set(name, value)` is the convenient API.
* Frames: `Frame(data, frame_id, timestamp_ns, pc_time, pixel_format, meta)`;
  `data` is uint8/uint16, mono (h,w) or RGB (h,w,3). Scalars in `frame.meta` go
  to the recording CSV automatically.
* Plugin hooks are the methods of `Plugin` in `plugins.py`; `HOOKS` is derived
  from them automatically. Only overridden hooks are dispatched. Errors are
  isolated by `PluginManager` (frame hooks disabled after 10 failures).
* Threads: `process_frame`, `on_frame_acquired` and `frame_metadata` run in the
  acquisition thread. No widget access there; use `ctx.run_in_gui(fn)`.
* GUI integration only via `AppContext` (`add_dock`, `add_toolbar_action`,
  `add_menu_action`, `add_status_widget`, `request_repaint`, …). Dock object names
  are `dock:<title>` (used for saving the layout), so keep dock titles unique and stable.
* Settings: `self.settings.get(key, default)` / `.set`, in
  `~/.config/spinview_base/settings.ini`, section `plugin.<name>`.
* Recording: `Recorder` plugin public API (`start_recording`, `stop_recording`,
  `is_recording`, `snapshot`, `save_view`). New formats: `@register_writer` `FrameWriter`.
* Never import `cv2` at module level (the pip `opencv-python` wheel breaks PyQt5's
  xcb plugin). Use `core.recording.import_cv2()` lazily.

## How to add an experiment feature (checklist)
1. New file `plugins/<experiment>.py` (or package `plugins/<experiment>/`), start
   from `plugins/_template.py`.
2. Hardware I/O in its own worker thread with a command queue; public methods only
   enqueue. Close it in `teardown()`.
3. Per-frame state that must be saved (angle, position, temperature):
   `frame_metadata(frame)`. Static settings: `recording_metadata()`.
4. Need recording? `requires = ("Recorder",)` and use its API.
5. Persist UI values via `self.settings` (read in `setup`, write in `teardown`).
6. Document the plugin (module docstring: purpose, UI, public API, assumptions about
   the hardware protocol) and add a line to README §4.7 if it offers an API.
7. Test with `--sim` headless (see above). Hardware without a simulator: add a
   `SIMULATED` mode to the device class (as `control_gui/motor.py` does).

Only change the core when a hook/context method is genuinely missing. Then add the
hook to `Plugin`, dispatch it in the core, and update README §4.3/4.4 and this file.

## Physics / experiment context
See `../CLAUDE.md` (dynamic cell: disclination lines in E7, rotating top plate;
F7 ferronematics upcoming, so ask before assuming properties). Any physics claim in
docs or plugins needs a verified reference (workspace rule 6).
