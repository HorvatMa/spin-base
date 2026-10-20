"""SpinView-like editors for the backend-independent Feature model.

FeatureTree     category tree of all features with an editor per feature
QuickFeatures   form with a chosen list of features
FeaturesPanel   tabs (Quick + one tree per feature tree), visibility, search
"""
import math

from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QScrollArea, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core.features import FeatureType, Visibility


class _WheelGuard(QObject):
    """Mouse wheel changes a value only after clicking into the field."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False


_wheel_guard = _WheelGuard()


def _guard(w):
    w.setFocusPolicy(Qt.StrongFocus)
    w.installEventFilter(_wheel_guard)
    return w


def _editing(widget):
    fw = QApplication.focusWidget()
    return fw is not None and (fw is widget or widget.isAncestorOf(fw))


class FeatureEditor(QWidget):
    """Base editor. Subclasses implement _read() and connect user input to self._write()."""
    written = pyqtSignal(str)   # feature name
    failed = pyqtSignal(str)    # error message

    def __init__(self, feature, parent=None):
        super().__init__(parent)
        self.feature = feature
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.setToolTip(f"<b>{feature.name}</b><br>{feature.tooltip}")

    def refresh(self):
        if _editing(self):
            return
        try:
            readable = self.feature.readable()
            if readable:
                self._read()
            self._state(readable, readable and self.feature.writable())
        except Exception as e:
            self._state(False, False)
            self.setToolTip(f"{self.feature.name}: {e}")

    def _read(self):
        pass

    def _state(self, readable, writable):
        self.setEnabled(writable)

    def _write(self, value=None, command=False):
        try:
            self.feature.execute() if command else self.feature.set(value)
        except Exception as e:
            self.failed.emit(f"{self.feature.name}: {e}")
            QTimer.singleShot(0, self.refresh)
            return
        self.written.emit(self.feature.name)


class NumberEditor(FeatureEditor):
    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        self.is_int = feature.type == FeatureType.INTEGER
        self.spin = _guard(QDoubleSpinBox())   # double covers 64-bit ints up to 2^53
        self.spin.setKeyboardTracking(False)
        if self.is_int:
            self.spin.setDecimals(0)
        if feature.unit:
            self.spin.setSuffix(f" {feature.unit}")
        self.spin.valueChanged.connect(lambda v: self._write(int(round(v)) if self.is_int else v))
        self.lay.addWidget(self.spin)

    def _read(self):
        lo, hi, inc = self.feature.limits()
        v = self.feature.get()
        self.spin.blockSignals(True)
        if not self.is_int:
            span = max(abs(lo or 0), abs(hi or 0), abs(v), 1e-12)
            dec = 3 if span >= 1 else min(10, 3 - int(math.floor(math.log10(span))))
            self.spin.setDecimals(dec)
        self.spin.setRange(lo if lo is not None else -1e15, hi if hi is not None else 1e15)
        if inc:
            self.spin.setSingleStep(inc)
        elif not self.is_int:
            self.spin.setSingleStep(10 ** math.floor(math.log10(abs(v))) / 10 if v else 0.1)
        self.spin.setValue(v)
        self.spin.blockSignals(False)

    def _state(self, readable, writable):
        self.setEnabled(readable)
        self.spin.setReadOnly(not writable)
        self.spin.setButtonSymbols(QAbstractSpinBox.UpDownArrows if writable
                                   else QAbstractSpinBox.NoButtons)


class EnumEditor(FeatureEditor):
    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        self.combo = _guard(QComboBox())
        self.combo.activated.connect(lambda i: self._write(self.combo.itemData(i)))
        self.lay.addWidget(self.combo)

    def _read(self):
        entries = self.feature.entries()
        cur = self.feature.get()
        self.combo.blockSignals(True)
        if [(self.combo.itemData(i), self.combo.itemText(i))
                for i in range(self.combo.count())] != [(s, d) for s, d in entries]:
            self.combo.clear()
            for sym, disp in entries:
                self.combo.addItem(disp, sym)
        idx = self.combo.findData(cur)
        if idx < 0:   # current value not among available entries
            self.combo.addItem(str(cur), cur)
            idx = self.combo.count() - 1
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(False)


class BoolEditor(FeatureEditor):
    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        self.box = QCheckBox()
        self.box.toggled.connect(self._write)
        self.lay.addWidget(self.box)

    def _read(self):
        self.box.blockSignals(True)
        self.box.setChecked(bool(self.feature.get()))
        self.box.blockSignals(False)


class CommandEditor(FeatureEditor):
    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        b = QPushButton("Execute")
        b.clicked.connect(lambda: self._write(command=True))
        self.lay.addWidget(b)
        self.lay.addStretch()


class StringEditor(FeatureEditor):
    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        self.edit = QLineEdit()
        self.edit.editingFinished.connect(
            lambda: self.edit.isModified() and self._write(self.edit.text()))
        self.lay.addWidget(self.edit)

    def _read(self):
        self.edit.setText(str(self.feature.get()))
        self.edit.setModified(False)

    def _state(self, readable, writable):
        self.setEnabled(readable)
        self.edit.setReadOnly(not writable)


class TextEditor(FeatureEditor):
    """Read-only text for OTHER features."""

    def __init__(self, feature, parent=None):
        super().__init__(feature, parent)
        self.label = QLabel()
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lay.addWidget(self.label)

    def _read(self):
        self.label.setText(self.feature.to_string())

    def _state(self, readable, writable):
        self.setEnabled(readable)


EDITORS = {
    FeatureType.INTEGER: NumberEditor,
    FeatureType.FLOAT: NumberEditor,
    FeatureType.ENUM: EnumEditor,
    FeatureType.BOOL: BoolEditor,
    FeatureType.COMMAND: CommandEditor,
    FeatureType.STRING: StringEditor,
}


def make_editor(feature):
    """Editor widget for a feature. Register custom editors in EDITORS."""
    return EDITORS.get(feature.type, TextEditor)(feature)


class FeatureTree(QWidget):
    written = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, root, parent=None):
        super().__init__(parent)
        self.root = root
        self.visibility = Visibility.EXPERT
        self.editors = []    # (item, editor)
        self._filter = ""
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Feature", "Value"])
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 220)
        self.tree.itemExpanded.connect(lambda *_: self.refresh_visible())
        self.tree.verticalScrollBar().valueChanged.connect(lambda *_: self.refresh_visible())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tree)

    def build(self, visibility=None):
        if visibility is not None:
            self.visibility = visibility
        expanded = {it.text(0) for it in self._items() if it.isExpanded()}
        self.tree.clear()
        self.editors.clear()
        self._add(self.root, self.tree.invisibleRootItem())
        for it in self._items():
            if it.text(0) in expanded or not expanded and it.parent() is None:
                it.setExpanded(True)
        self.apply_filter(self._filter)

    def _add(self, cat, parent):
        n = 0
        for f in cat.children():
            if f.visibility > self.visibility:
                continue
            item = QTreeWidgetItem([f.display_name])
            item.setToolTip(0, f"{f.name}\n{f.tooltip}")
            item.setData(0, Qt.UserRole, f.name)
            parent.addChild(item)
            if f.type == FeatureType.CATEGORY:
                if self._add(f, item) == 0:
                    parent.removeChild(item)
                    continue
            else:
                ed = make_editor(f)
                ed.written.connect(self.written)
                ed.failed.connect(self.failed)
                self.tree.setItemWidget(item, 1, ed)
                self.editors.append((item, ed))
            n += 1
        return n

    def _items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            yield it
            stack.extend(it.child(i) for i in range(it.childCount()))

    def refresh_visible(self):
        """Refresh editors that are on screen (cheap enough to poll)."""
        vp = self.tree.viewport().rect()
        for item, ed in self.editors:
            if not item.isHidden():
                r = self.tree.visualItemRect(item)
                if r.isValid() and r.intersects(vp):
                    ed.refresh()

    def apply_filter(self, text):
        self._filter = text = text.strip().lower()

        def visit(item):
            match = not text or text in item.text(0).lower() \
                or text in (item.data(0, Qt.UserRole) or "").lower()
            child = False
            for i in range(item.childCount()):
                child |= visit(item.child(i))
            item.setHidden(not (match or child))
            if text and child:
                item.setExpanded(True)
            return match or child

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))
        self.refresh_visible()


class QuickFeatures(QScrollArea):
    written = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, camera, names, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        inner = QWidget()
        form = QFormLayout(inner)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.editors = []
        for name in names:
            # "A|B" = first of alternative names that exists
            f = next((camera.feature(n) for n in name.split("|") if camera.feature(n)), None)
            if f is None or f.type == FeatureType.CATEGORY:
                continue
            ed = make_editor(f)
            ed.written.connect(self.written)
            ed.failed.connect(self.failed)
            lbl = QLabel(f.display_name)
            lbl.setToolTip(f.name)
            form.addRow(lbl, ed)
            self.editors.append(ed)
        if not self.editors:
            form.addRow(QLabel("None of the quick features exist on this camera."))
        self.setWidget(inner)

    def refresh_visible(self):
        for ed in self.editors:
            ed.refresh()


class FeaturesPanel(QWidget):
    """Quick tab + full trees, visibility level, search, periodic refresh."""
    message = pyqtSignal(str, str)   # text, level

    def __init__(self, quick_names, parent=None):
        super().__init__(parent)
        self.quick_names = quick_names
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        top = QHBoxLayout()
        self.vis = QComboBox()
        for v in (Visibility.BEGINNER, Visibility.EXPERT, Visibility.GURU):
            self.vis.addItem(v.name.capitalize(), v)
        self.vis.setCurrentIndex(1)
        self.vis.currentIndexChanged.connect(self._rebuild)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search feature…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda t: [tr.apply_filter(t) for tr in self.trees])
        btn = QPushButton("⟳")
        btn.setFixedWidth(30)
        btn.setToolTip("Re-read values from the camera")
        btn.clicked.connect(self.refresh)
        top.addWidget(QLabel("Visibility:"))
        top.addWidget(self.vis)
        top.addWidget(self.search, 1)
        top.addWidget(btn)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(lambda *_: self.refresh())
        lay.addWidget(self.tabs)
        self.quick = None
        self.trees = []
        self.set_camera(None)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(1000)

    def set_camera(self, camera):
        self.tabs.clear()
        self.quick, self.trees = None, []
        if camera is None:
            lbl = QLabel("No camera connected.")
            lbl.setAlignment(Qt.AlignCenter)
            self.tabs.addTab(lbl, "—")
            return
        self.quick = QuickFeatures(camera, self.quick_names)
        self._wire(self.quick)
        self.tabs.addTab(self.quick, "Quick")
        for title, root in camera.feature_trees().items():
            tree = FeatureTree(root)
            self._wire(tree)
            tree._filter = self.search.text()
            tree.build(self.vis.currentData())
            self.trees.append(tree)
            self.tabs.addTab(tree, title)
        self.refresh()

    def _wire(self, w):
        # a write can change limits/availability of other features -> refresh
        w.written.connect(lambda name: (self.message.emit(f"Set {name}", "info"),
                                        QTimer.singleShot(0, self.refresh)))
        w.failed.connect(lambda msg: self.message.emit(msg, "warning"))

    def _rebuild(self):
        for t in self.trees:
            t.build(self.vis.currentData())

    def refresh(self):
        w = self.tabs.currentWidget()
        if w is not None and hasattr(w, "refresh_visible") and self.isVisible():
            w.refresh_visible()
