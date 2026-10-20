"""Persistent settings in an INI file (~/.config/spinview_base/settings.ini)."""
import os
from pathlib import Path

from PyQt5.QtCore import QSettings


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(Path.home(), ".config")
    return Path(base) / "spinview_base"


class Settings:
    def __init__(self, path=None):
        self.path = str(path or config_dir() / "settings.ini")
        self.q = QSettings(self.path, QSettings.IniFormat)

    def section(self, name):
        return SettingsSection(self.q, name)

    def sync(self):
        self.q.sync()


class SettingsSection:
    """Key/value store for one plugin. Values are converted to the type of `default`."""

    def __init__(self, q, name):
        self.q = q
        self.prefix = name.replace("/", "_") + "/"

    def get(self, key, default=None):
        v = self.q.value(self.prefix + key, default)
        if v is None or default is None:
            return v
        try:
            if isinstance(default, bool):
                return v if isinstance(v, bool) else str(v).lower() in ("true", "1", "yes")
            if isinstance(default, (list, tuple)):
                return list(v) if isinstance(v, (list, tuple)) else ([v] if v else [])
            return type(default)(v)
        except (TypeError, ValueError):
            return default

    def set(self, key, value):
        self.q.setValue(self.prefix + key, value)
