"""Log dock showing messages from the app and all plugins."""
from PyQt5.QtGui import QColor, QTextCharFormat
from PyQt5.QtWidgets import QPlainTextEdit

from ..plugins import Plugin

COLORS = {"warning": QColor(200, 130, 0), "error": QColor(220, 40, 40)}


class LogPanel(Plugin):
    name = "Log"
    description = "Log messages dock"
    order = 900

    def setup(self):
        self.box = QPlainTextEdit()
        self.box.setReadOnly(True)
        self.box.setMaximumBlockCount(5000)
        for line in self.ctx.window.log_history:   # messages from before this plugin loaded
            self.box.appendPlainText(line)
        self.ctx.events.log.connect(self._append)
        self.ctx.add_dock(self.box, "Log", "bottom", tabify_with="Histogram")

    def _append(self, msg, level):
        import time
        fmt = QTextCharFormat()
        if level in COLORS:
            fmt.setForeground(COLORS[level])
        cur = self.box.textCursor()
        cur.movePosition(cur.End)
        cur.insertBlock()
        cur.insertText(f"{time.strftime('%H:%M:%S')}  {msg}", fmt)
        self.box.ensureCursorVisible()
