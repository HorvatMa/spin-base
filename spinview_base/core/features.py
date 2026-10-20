"""Backend-independent camera feature model (GenICam-like).

Every camera backend exposes its settings as a tree of `Feature` objects.
The GUI (feature editors) and plugins only use this interface, so they work
with any backend (Spinnaker, simulated, or one you add).
"""
from enum import IntEnum


class FeatureType(IntEnum):
    CATEGORY = 0
    INTEGER = 1
    FLOAT = 2
    ENUM = 3
    BOOL = 4
    COMMAND = 5
    STRING = 6
    OTHER = 7     # read-only text (registers, ports, ...)


class Visibility(IntEnum):
    BEGINNER = 0
    EXPERT = 1
    GURU = 2
    INVISIBLE = 3


class Feature:
    """Abstract feature. Backends subclass this.

    Values:  INTEGER -> int, FLOAT -> float, BOOL -> bool, STRING -> str,
             ENUM -> symbolic entry name (str, e.g. "Off", "Mono8").
    """
    type = FeatureType.OTHER
    name = ""
    display_name = ""
    tooltip = ""
    unit = ""
    visibility = Visibility.BEGINNER

    # --- access -----------------------------------------------------------
    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def get(self):
        raise NotImplementedError

    def set(self, value):
        raise NotImplementedError(f"{self.name} is not writable")

    def execute(self):
        raise NotImplementedError(f"{self.name} is not a command")

    def to_string(self) -> str:
        try:
            return str(self.get())
        except Exception:
            return "—"

    # --- type specific ------------------------------------------------------
    def limits(self):
        """(min, max, increment or None) for INTEGER/FLOAT."""
        return (None, None, None)

    def entries(self):
        """[(symbolic, display_name), ...] of currently available ENUM entries."""
        return []

    def children(self):
        """Child features of a CATEGORY."""
        return []

    def __repr__(self):
        return f"<{type(self).__name__} {self.name} ({self.type.name})>"


def iter_features(root):
    """Depth-first iteration over all non-category features below `root`."""
    for f in root.children():
        if f.type == FeatureType.CATEGORY:
            yield from iter_features(f)
        else:
            yield f


# ---------------------------------------------------------------------------
# Simple in-memory implementation (used by the simulated camera, handy for
# backends that have no feature tree of their own)
# ---------------------------------------------------------------------------
class SimpleFeature(Feature):
    """Feature that stores its value in Python.

    `on_set(value)` is called after a write, `is_writable()` / `is_readable()`
    are optional callables for dynamic access (e.g. locked while streaming).
    """

    def __init__(self, name, type, value=None, *, display_name=None, tooltip="",
                 unit="", visibility=Visibility.BEGINNER, limits=(None, None, None),
                 entries=None, children=None, on_set=None, is_writable=None,
                 is_readable=None, read_only=False, command=None):
        self.name = name
        self.type = type
        self.value = value
        self.display_name = display_name or name
        self.tooltip = tooltip
        self.unit = unit
        self.visibility = visibility
        self._limits = limits
        self._entries = entries or []          # [(symbolic, display)] or [symbolic]
        self._children = children or []
        self._on_set = on_set
        self._is_writable = is_writable
        self._is_readable = is_readable
        self._read_only = read_only
        self._command = command

    def readable(self):
        return self._is_readable() if self._is_readable else True

    def writable(self):
        if self._read_only:
            return False
        return self._is_writable() if self._is_writable else True

    def get(self):
        return self.value() if callable(self.value) else self.value

    def set(self, value):
        if not self.writable():
            raise PermissionError(f"{self.name} is not writable now")
        lo, hi, inc = self.limits()
        if self.type in (FeatureType.INTEGER, FeatureType.FLOAT):
            if lo is not None and not (lo <= value <= hi):
                raise ValueError(f"{self.name}: {value} outside [{lo}, {hi}]")
            value = int(value) if self.type == FeatureType.INTEGER else float(value)
        if self.type == FeatureType.ENUM and value not in [e[0] for e in self.entries()]:
            raise ValueError(f"{self.name}: unknown entry {value!r}")
        self.value = value
        if self._on_set:
            self._on_set(value)

    def execute(self):
        if self._command is None:
            raise NotImplementedError(f"{self.name} is not a command")
        self._command()

    def limits(self):
        lim = self._limits() if callable(self._limits) else self._limits
        return tuple(lim)

    def entries(self):
        return [e if isinstance(e, tuple) else (e, e) for e in self._entries]

    def children(self):
        return self._children


def category(name, children, **kw):
    return SimpleFeature(name, FeatureType.CATEGORY, children=children, **kw)
