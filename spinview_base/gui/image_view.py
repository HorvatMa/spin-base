"""Zoomable image view. Overlays and mouse handling are delegated to plugins."""
from PyQt5.QtCore import Qt, QRectF, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPixmap
from PyQt5.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

from ..plugins import ImageMouseEvent


class ImageView(QGraphicsView):
    """Mouse wheel = zoom, left drag = pan, fits to window until zoomed.

    overlay_painter(painter, view) and mouse_handler(ImageMouseEvent) -> bool
    are set by the main window (they dispatch to plugins).
    """
    cursor_moved = pyqtSignal(float, float)   # image coordinates
    zoom_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.FastTransformation)
        self.scene().addItem(self.item)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QBrush(QColor(30, 30, 30)))
        self.setMouseTracking(True)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.image_size = None      # (w, h)
        self._fit = True
        self._consumed = False
        self.overlay_painter = None
        self.mouse_handler = None

    # --- image ---------------------------------------------------------------
    def set_image(self, qimg):
        self.item.setPixmap(QPixmap.fromImage(qimg))
        size = (qimg.width(), qimg.height())
        if size != self.image_size:
            self.image_size = size
            self.scene().setSceneRect(QRectF(0, 0, *size))
            if self._fit:
                self.fit()
        self.viewport().update()

    @property
    def zoom(self):
        return self.transform().m11()

    def fit(self):
        self._fit = True
        if self.image_size:
            self.fitInView(self.item, Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.zoom)

    def zoom_to(self, factor):
        self._fit = False
        self.resetTransform()
        self.scale(factor, factor)
        self.zoom_changed.emit(factor)

    def wheelEvent(self, ev):
        f = 1.25 ** (ev.angleDelta().y() / 120)
        if 0.02 < self.zoom * f < 64:
            self._fit = False
            self.scale(f, f)
            self.zoom_changed.emit(self.zoom)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self._fit:
            self.fit()

    # --- plugins: overlay & mouse ------------------------------------------------
    def drawForeground(self, painter, rect):
        if self.overlay_painter is not None and self.image_size:
            self.overlay_painter(painter, self)

    def _mouse(self, kind, ev):
        p = self.mapToScene(ev.pos())
        w, h = self.image_size or (0, 0)
        e = ImageMouseEvent(kind, p.x(), p.y(),
                            int(ev.button()), int(ev.buttons()), int(ev.modifiers()),
                            0 <= p.x() < w and 0 <= p.y() < h)
        return bool(self.mouse_handler and self.mouse_handler(e))

    def mousePressEvent(self, ev):
        self._consumed = self._mouse("press", ev)
        if not self._consumed:
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        p = self.mapToScene(ev.pos())
        self.cursor_moved.emit(p.x(), p.y())
        if not (self._mouse("move", ev) or self._consumed):
            super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        consumed = self._mouse("release", ev) or self._consumed
        self._consumed = False
        if not consumed:
            super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if not self._mouse("double", ev):
            super().mouseDoubleClickEvent(ev)
