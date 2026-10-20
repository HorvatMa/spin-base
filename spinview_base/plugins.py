"""Plugin system.

A plugin is a subclass of `Plugin` placed in a module that the app discovers
(built-ins in `spinview_base/builtin_plugins/`, user plugins in `plugins/`,
`~/.config/spinview_base/plugins/`, $SPINVIEW_PLUGIN_PATH or --plugins DIR).

A plugin
  * builds its UI in `setup()` through `self.ctx` (docks, toolbar, menus, ...),
  * reacts to the application by overriding *hook* methods (see `Plugin`),
  * stores settings in `self.settings` (persistent, per plugin),
  * can use other plugins via `self.ctx.plugin("Name")`.

Only overridden hooks are called, so unused hooks cost nothing. Exceptions in
hooks are caught and logged; a frame hook that keeps failing is disabled.
"""
import importlib
import importlib.util
import inspect
import os
import pkgutil
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtWidgets import QAction, QDockWidget

# ---------------------------------------------------------------------------
# Event bus
# ---------------------------------------------------------------------------


class Events(QObject):
    """Application-wide Qt signals (thread-safe to emit from any thread)."""
    log = pyqtSignal(str, str)                  # message, level ("info"|"warning"|"error")
    camera_opened = pyqtSignal(object)          # Camera
    camera_closed = pyqtSignal()
    acquisition_started = pyqtSignal()
    acquisition_stopped = pyqtSignal()
    frame_displayed = pyqtSignal(object)        # Frame (GUI thread, display rate)
    recording_started = pyqtSignal(str)         # path base
    recording_stopped = pyqtSignal(str)
    invoke = pyqtSignal(object)                 # run a callable in the GUI thread

    def __init__(self):
        super().__init__()
        self.invoke.connect(lambda fn: fn(), Qt.QueuedConnection)


@dataclass
class ImageMouseEvent:
    kind: str           # "press" | "move" | "release" | "double"
    x: float            # image (pixel) coordinates
    y: float
    button: int         # Qt.MouseButton of this event (Qt.NoButton for move)
    buttons: int        # all pressed buttons
    modifiers: int      # Qt.KeyboardModifiers (e.g. Qt.ShiftModifier)
    in_image: bool      # inside the image area


# ---------------------------------------------------------------------------
# Plugin base class
# ---------------------------------------------------------------------------
class Plugin:
    """Base class for all plugins. Override what you need.

    Class attributes
        name         unique name (used for settings, ctx.plugin(), enabling)
        description  one line shown in Plugins → Manage plugins
        order        lower = loaded / called earlier (built-ins use 10..900)
        requires     names of plugins that must be loaded first
        enabled_by_default

    Hooks (only overridden ones are called)
      GUI thread:
        on_camera_opened(camera)       after a camera was connected
        on_camera_closed()
        on_acquisition_started()
        on_acquisition_stopped()
        on_frame_displayed(frame)      ~30 Hz, the frame just shown
        display_filter(img, frame) -> img
                                       display-only image transform; `img` is the
                                       array to show (starts as frame.data), return
                                       uint8/uint16 mono or RGB. Chained by `order`.
        draw_overlay(painter, view)    QPainter in image pixel coordinates
                                       (painter.resetTransform() -> screen coords)
        on_image_mouse(event) -> bool  ImageMouseEvent; return True to consume
                                       (stops panning for that press/drag)
        on_recording_started(path_base)
        on_recording_stopped(path_base)
        recording_metadata() -> dict   stored in <recording>_meta.json under `name`
      Acquisition thread (keep fast, don't touch widgets – use ctx.run_in_gui):
        process_frame(frame) -> frame | None
                                       modify frames before display AND recording
                                       (e.g. background subtraction); None drops it
        on_frame_acquired(frame)       every frame (analysis, triggering, ...)
        frame_metadata(frame) -> dict  extra CSV columns for each recorded frame
    """
    name = ""
    description = ""
    order = 100
    requires = ()
    enabled_by_default = True

    def __init__(self, ctx):
        self.ctx = ctx
        self.settings = ctx.settings_for(self.name)

    def setup(self):
        """Create widgets/actions here."""

    def teardown(self):
        """Called on exit (save settings, close hardware)."""

    # hooks – defaults do nothing
    def on_camera_opened(self, camera): pass
    def on_camera_closed(self): pass
    def on_acquisition_started(self): pass
    def on_acquisition_stopped(self): pass
    def on_frame_displayed(self, frame): pass
    def display_filter(self, img, frame): return img
    def draw_overlay(self, painter, view): pass
    def on_image_mouse(self, event): return False
    def on_recording_started(self, path_base): pass
    def on_recording_stopped(self, path_base): pass
    def recording_metadata(self): return {}
    def process_frame(self, frame): return frame
    def on_frame_acquired(self, frame): pass
    def frame_metadata(self, frame): return {}


HOOKS = [n for n, v in vars(Plugin).items()
         if callable(v) and not n.startswith("_") and n not in ("setup", "teardown")]
FRAME_HOOKS = {"process_frame", "on_frame_acquired", "frame_metadata",
               "display_filter", "on_frame_displayed", "draw_overlay"}


# ---------------------------------------------------------------------------
# Context given to plugins
# ---------------------------------------------------------------------------
_AREAS = {"left": Qt.LeftDockWidgetArea, "right": Qt.RightDockWidgetArea,
          "top": Qt.TopDockWidgetArea, "bottom": Qt.BottomDockWidgetArea}


class AppContext:
    """Everything a plugin may use. Stable API – prefer this over reaching into
    the main window directly."""

    def __init__(self, window, manager, settings):
        self.window = window          # MainWindow (QMainWindow)
        self.manager = manager        # PluginManager
        self.events = window.events   # Events (Qt signals)
        self._settings = settings

    # --- state -----------------------------------------------------------
    @property
    def camera(self):
        """Currently opened Camera or None."""
        return self.window.camera

    @property
    def acquiring(self):
        return self.window.acq is not None

    @property
    def view(self):
        """The central ImageView (QGraphicsView)."""
        return self.window.view

    def latest_frame(self):
        """Last processed Frame (or None)."""
        return self.window.acq.latest() if self.window.acq else None

    def plugin(self, name):
        """Another loaded plugin by name (None if not loaded)."""
        return self.manager.plugins.get(name)

    def settings_for(self, name):
        return self._settings.section(f"plugin.{name}")

    # --- actions ---------------------------------------------------------
    def log(self, msg, level="info"):
        """Log to the Log panel and status bar (any thread)."""
        self.events.log.emit(str(msg), level)

    def run_in_gui(self, fn):
        """Run `fn()` in the GUI thread (use from acquisition-thread hooks)."""
        self.events.invoke.emit(fn)

    def request_repaint(self):
        """Redraw the image view (call after changing overlay state)."""
        self.view.viewport().update()

    def start_acquisition(self):
        self.window.start_live()

    def stop_acquisition(self):
        self.window.stop_live()

    # --- UI ----------------------------------------------------------------
    def add_dock(self, widget, title, area="right", tabify_with=None, visible=True):
        """Add a dock panel. `tabify_with` = title of an existing dock."""
        d = QDockWidget(title, self.window)
        d.setObjectName(f"dock:{title}")
        d.setWidget(widget)
        self.window.addDockWidget(_AREAS[area], d)
        if tabify_with and tabify_with in self.window.docks:
            self.window.tabifyDockWidget(self.window.docks[tabify_with], d)
        self.window.docks[title] = d
        self.window.view_menu.addAction(d.toggleViewAction())
        d.setVisible(visible)
        return d

    def add_toolbar_action(self, text, callback=None, *, checkable=False, checked=False,
                           shortcut=None, tooltip="", toolbar="Plugins"):
        """Add a button to a toolbar ("Main" or any name – created on demand)."""
        a = QAction(text, self.window)
        a.setCheckable(checkable)
        a.setChecked(checked)
        if shortcut:
            a.setShortcut(shortcut)
        a.setToolTip(tooltip or text)
        if callback:
            (a.toggled if checkable else a.triggered).connect(callback)
        self.window.toolbar(toolbar).addAction(a)
        return a

    def add_toolbar_widget(self, widget, toolbar="Plugins"):
        self.window.toolbar(toolbar).addWidget(widget)
        return widget

    def add_menu_action(self, menu, text, callback=None, *, checkable=False, checked=False,
                        shortcut=None):
        """Add an item to a menu path like "Tools" or "Tools/Calibration"."""
        a = QAction(text, self.window)
        a.setCheckable(checkable)
        a.setChecked(checked)
        if shortcut:
            a.setShortcut(shortcut)
        if callback:
            (a.toggled if checkable else a.triggered).connect(callback)
        self.window.menu(menu).addAction(a)
        return a

    def add_status_widget(self, widget, permanent=True):
        sb = self.window.statusBar()
        (sb.addPermanentWidget if permanent else sb.addWidget)(widget)
        return widget

    # --- extension registries ---------------------------------------------
    def register_camera_backend(self, cls):
        from .core.camera import register_backend
        register_backend(cls)

    def register_writer(self, cls):
        from .core.recording import register_writer
        register_writer(cls)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
@dataclass
class PluginEntry:
    cls: type
    source: str          # file / module
    builtin: bool


def default_plugin_dirs():
    from .core.settings import config_dir
    dirs = [Path(__file__).resolve().parent.parent / "plugins", config_dir() / "plugins"]
    env = os.environ.get("SPINVIEW_PLUGIN_PATH", "")
    dirs += [Path(p) for p in env.split(os.pathsep) if p]
    return dirs


def _plugin_classes(module):
    return [c for _, c in inspect.getmembers(module, inspect.isclass)
            if issubclass(c, Plugin) and c is not Plugin and c.__module__ == module.__name__
            and not getattr(c, "abstract", False)]


def discover(extra_dirs=(), user_plugins=True, log=print):
    """Return list of PluginEntry (built-ins first). Import errors are logged."""
    entries = []
    from . import builtin_plugins
    for info in pkgutil.iter_modules(builtin_plugins.__path__):
        if info.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{builtin_plugins.__name__}.{info.name}")
        except Exception:
            log(f"Built-in plugin {info.name} failed to import:\n{traceback.format_exc()}")
            continue
        entries += [PluginEntry(c, mod.__file__, True) for c in _plugin_classes(mod)]

    dirs = list(extra_dirs) + (default_plugin_dirs() if user_plugins else [])
    seen = set()
    for d in dirs:
        d = Path(d).expanduser().resolve()
        if d in seen or not d.is_dir():
            continue
        seen.add(d)
        if str(d) not in sys.path:
            sys.path.insert(0, str(d))
        for p in sorted(d.iterdir()):
            is_pkg = p.is_dir() and (p / "__init__.py").exists()
            if p.name.startswith(("_", ".")) or not (is_pkg or p.suffix == ".py"):
                continue
            modname = p.stem
            try:
                if modname in sys.modules:
                    mod = importlib.reload(sys.modules[modname])
                else:
                    mod = importlib.import_module(modname)
            except Exception:
                log(f"Plugin {p} failed to import:\n{traceback.format_exc()}")
                continue
            entries += [PluginEntry(c, str(p), False) for c in _plugin_classes(mod)]
    for e in entries:
        if not e.cls.name:
            e.cls.name = e.cls.__name__
    return entries


# ---------------------------------------------------------------------------
# Manager
# ---------------------------------------------------------------------------
class PluginManager:
    MAX_FRAME_ERRORS = 10

    def __init__(self, log):
        self.log = log
        self.entries = []        # all discovered
        self.plugins = {}        # name -> instance (loaded)
        self.failed = {}         # name -> error text
        self._hooks = {h: [] for h in HOOKS}
        self._errors = {}

    def load(self, ctx, entries, disabled=(), enabled=()):
        """Instantiate and set up plugins. `disabled`/`enabled` (names) override
        `enabled_by_default`."""
        self.entries = entries
        by_name = {}
        for e in entries:
            if e.cls.name in by_name:
                self.log(f"Duplicate plugin name '{e.cls.name}' in {e.source} – ignored", "warning")
                continue
            by_name[e.cls.name] = e
        wanted = {n for n, e in by_name.items()
                  if n not in disabled and (e.cls.enabled_by_default or n in enabled)}
        for name in self._load_order(by_name, wanted):
            cls = by_name[name].cls
            missing = [r for r in cls.requires if r not in self.plugins]
            if missing:
                self.failed[name] = f"requires {', '.join(missing)}"
                self.log(f"Plugin '{name}' not loaded: requires {missing}", "warning")
                continue
            try:
                inst = cls(ctx)
                inst.setup()
            except Exception:
                self.failed[name] = traceback.format_exc()
                self.log(f"Plugin '{name}' failed in setup:\n{self.failed[name]}", "error")
                continue
            self.plugins[name] = inst
            for h in HOOKS:
                if getattr(cls, h) is not getattr(Plugin, h):
                    self._hooks[h].append(inst)

    def _load_order(self, by_name, wanted):
        order, visiting = [], set()

        def visit(n):
            if n in order or n not in wanted or n in visiting:
                return
            visiting.add(n)
            for r in sorted(by_name[n].cls.requires, key=lambda r: by_name[r].cls.order
                            if r in by_name else 0):
                if r in by_name:
                    visit(r)
            order.append(n)

        for n in sorted(wanted, key=lambda n: (by_name[n].cls.order, n)):
            visit(n)
        return order

    def teardown(self):
        for name, p in reversed(list(self.plugins.items())):
            try:
                p.teardown()
            except Exception:
                self.log(f"Plugin '{name}' teardown failed:\n{traceback.format_exc()}", "error")

    def has(self, hook):
        return bool(self._hooks[hook])

    # --- dispatch ----------------------------------------------------------
    def _fail(self, plugin, hook):
        key = (plugin.name, hook)
        n = self._errors[key] = self._errors.get(key, 0) + 1
        if n == 1:
            self.log(f"Plugin '{plugin.name}'.{hook} raised:\n{traceback.format_exc()}", "error")
        if hook in FRAME_HOOKS and n >= self.MAX_FRAME_ERRORS:
            if plugin in self._hooks[hook]:
                self._hooks[hook].remove(plugin)
                self.log(f"Disabled '{plugin.name}'.{hook} after {n} errors", "error")

    def call(self, hook, *args):
        """Broadcast a hook to all plugins implementing it."""
        for p in list(self._hooks[hook]):
            try:
                getattr(p, hook)(*args)
            except Exception:
                self._fail(p, hook)

    def process_frame(self, frame):
        for p in list(self._hooks["process_frame"]):
            try:
                frame = p.process_frame(frame)
            except Exception:
                self._fail(p, "process_frame")
            if frame is None:
                return None
        return frame

    def display_filter(self, img, frame):
        for p in list(self._hooks["display_filter"]):
            try:
                out = p.display_filter(img, frame)
                if out is not None:
                    img = out
            except Exception:
                self._fail(p, "display_filter")
        return img

    def mouse(self, event):
        consumed = False
        for p in list(self._hooks["on_image_mouse"]):
            try:
                consumed = bool(p.on_image_mouse(event)) or consumed
            except Exception:
                self._fail(p, "on_image_mouse")
        return consumed

    def draw_overlay(self, painter, view):
        for p in list(self._hooks["draw_overlay"]):
            painter.save()
            try:
                p.draw_overlay(painter, view)
            except Exception:
                self._fail(p, "draw_overlay")
            finally:
                painter.restore()

    def recording_metadata(self):
        out = {}
        for p in list(self._hooks["recording_metadata"]):
            try:
                out[p.name] = p.recording_metadata()
            except Exception:
                self._fail(p, "recording_metadata")
        return out

    def frame_metadata(self, frame):
        out = {}
        for p in list(self._hooks["frame_metadata"]):
            try:
                out.update(p.frame_metadata(frame))
            except Exception:
                self._fail(p, "frame_metadata")
        return out
