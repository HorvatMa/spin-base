"""Entry point: python -m spinview_base [options]"""
import argparse
import sys

from PyQt5.QtWidgets import QApplication

from . import __version__


def main(argv=None):
    ap = argparse.ArgumentParser(prog="spinview_base", description="Modular SpinView-like camera app")
    ap.add_argument("--sim", action="store_true", help="connect the simulated camera and start live view")
    ap.add_argument("--plugins", action="append", default=[], metavar="DIR",
                    help="additional plugin folder (can be repeated)")
    ap.add_argument("--no-user-plugins", action="store_true",
                    help="load only built-in plugins and --plugins folders")
    ap.add_argument("--disable", action="append", default=[], metavar="NAME", help="disable a plugin")
    ap.add_argument("--enable", action="append", default=[], metavar="NAME",
                    help="enable a plugin that is off by default")
    ap.add_argument("--settings", metavar="FILE", help="settings file (default ~/.config/spinview_base/settings.ini)")
    ap.add_argument("--list-plugins", action="store_true", help="print discovered plugins and exit")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("spinview_base")
    app.setStyle("Fusion")

    from . import backends  # noqa: F401  (registers built-in camera backends)
    from .core.settings import Settings
    from .plugins import discover
    from .gui.main_window import MainWindow

    settings = Settings(args.settings)
    import_log = []
    entries = discover(args.plugins, not args.no_user_plugins, log=import_log.append)
    if args.list_plugins:
        for e in entries:
            flag = "" if e.cls.enabled_by_default else " (off by default)"
            print(f"{e.cls.name:24s} order={e.cls.order:<4d} {e.cls.description}{flag}\n"
                  f"{'':24s} {e.source}")
        for msg in import_log:
            print(msg)
        return 0

    core = settings.section("core")
    disabled = set(core.get("disabled_plugins", [])) | set(args.disable)
    enabled = (set(core.get("enabled_plugins", [])) | set(args.enable)) - set(args.disable)
    win = MainWindow(settings, entries, disabled, enabled, auto_sim=args.sim)
    for msg in import_log:
        win.log(msg, "error")
    win.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
