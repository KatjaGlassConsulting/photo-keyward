"""Single-image view over the grid's visible JPEGs."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import QWidget

from . import crop_geometry
from .constants import path_key
from .cut_jobs import Preview, PreviewLoader
from .crop_writer import Crop


class CutView(QWidget):
    exit_requested = Signal()
    status_changed = Signal(str)
    comparison_failed = Signal(str)
    save_requested = Signal(object)
    undo_requested = Signal()
    delete_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self._paths: list[str] = []
        self._positions: dict[str, int] = {}
        self._index = 0
        self._loaded_path: str | None = None
        self._source: Path | None = None
        self._auto_next = True
        self.loader = PreviewLoader(self)
        self.loader.ready.connect(self._loaded_preview)
        self._pending = ""
        self._confirm = False
        self._original_failed = False
        self._image = QImage()
        self._selection = QRectF()
        self._anchor: QPointF | None = None
        self._moving = QRectF()
        self._original = QImage()
        self._scaled = QImage()
        self.setMouseTracking(True)
        for key, callback in (
            ("Left", lambda: self._show_index(max(0, self._index - 1))),
            ("Right", self._next),
            ("Home", lambda: self._show_index(0)),
            ("End", lambda: self._show_index(len(self._paths) - 1)),
            ("Esc", self._escape),
            ("Return", self._save),
            ("Enter", self._save),
            ("O", self._edit_original),
            ("Ctrl+Z", self.undo_requested.emit),
            ("Del", self.delete_requested.emit),
        ):
            shortcut = QShortcut(key, self, callback)
            if key in ("Return", "Enter", "O", "Ctrl+Z", "Del"):
                shortcut.setContext(Qt.WidgetShortcut)
            if key not in ("Left", "Right"):
                shortcut.setAutoRepeat(False)

    @property
    def current_path(self) -> str | None:
        return self._paths[self._index] if self._paths else None

    def set_paths(self, paths: list[str], preferred: str | None = None) -> None:
        previous = self.current_path
        target = preferred or previous
        visible = [p for p in paths if p.lower().endswith((".jpg", ".jpeg"))]
        if visible != self._paths:
            self._paths = visible
            self._positions = {path_key(p): i for i, p in enumerate(visible)}
        index = self._positions.get(path_key(target), 0) if target else 0
        self._show_index(index)

    def _next(self) -> None:
        if self._index + 1 < len(self._paths):
            self._show_index(self._index + 1)

    def delete_target(self) -> str | None:
        if self._pending or self._image.isNull() or self._anchor is not None:
            return None
        return self.current_path

    def neighbor(self) -> str | None:
        if len(self._paths) < 2:
            return None
        return self._paths[self._index + 1 if self._index + 1 < len(self._paths) else self._index - 1]

    def _show_index(self, index: int) -> None:
        self._index = index if self._paths else 0
        path = self.current_path
        if path != self._loaded_path:
            self._clear()
            self._original = QImage()
            self._scaled = QImage()
            self._loaded_path = path
            self._source = Path(path) if path else None
            self._image = QImage()
            self._confirm = False
            self._pending = ""
            if self._source:
                self._pending = "current"
                neighbors = [Path(self._paths[i]) for i in (index + 1, index - 1)
                             if 0 <= i < len(self._paths)]
                self.loader.request(self._source, neighbors)
            else:
                self.loader.release()
        self._status()
        self.update()

    def set_auto_next(self, enabled: bool) -> None:
        self._auto_next = enabled
        if self.isVisible():
            self._status()

    def _status(self) -> None:
        path = self.current_path
        if not path:
            status = "No matching JPEGs"
        else:
            status = f"{Path(path).name}    {self._index + 1} / {len(self._paths)}"
            if self._source != Path(path):
                status += "    Original"
        auto = "On" if self._auto_next else "Off"
        self.status_changed.emit(f"Cut Mode    {status}    Auto Next: {auto}")

    def _save(self) -> None:
        if self._original_failed:
            self.comparison_failed.emit("Original unavailable. Press Esc or draw a new frame.")
            return
        if self._pending:
            self._confirm = self._pending in ("edit", "compare")
            return
        if self._anchor is not None or self._image.isNull():
            return
        path = Path(self.current_path)
        if not self._original.isNull() or self._selection.isEmpty():
            source, stamp = ((self._source, self._source_loaded) if self._original.isNull()
                             else self._comparison_source)
            if source != path:
                self.save_requested.emit(Crop(path, source, self._loaded, stamp, None))
            return
        w, h = self._pixels
        box = crop_geometry.pixels(self._selection, w, h)
        if box != (0, 0, w, h):
            self.save_requested.emit(Crop(Path(self.current_path), self._source,
                                          self._loaded, self._source_loaded, box))

    def after_write(self, path: Path, *, advance: bool) -> None:
        index = self._positions.get(path_key(str(path)))
        if index is None:
            return
        self._loaded_path = None
        self._show_index(min(index + int(advance), len(self._paths) - 1))
        self.setFocus()

    def visible_path(self, path: Path) -> str | None:
        index = self._positions.get(path_key(str(path)))
        return self._paths[index] if index is not None else None

    def _edit_original(self) -> None:
        if not self.current_path or not self._original.isNull() or self._image.isNull():
            return
        if not self._pending:
            self._pending = "edit"
            self.loader.request(Path(self.current_path), first=True)

    def _loaded_preview(self, generation: int, preview: Preview | None, error: str) -> None:
        if generation != self.loader.generation:
            return
        mode, self._pending = self._pending, ""
        confirm, self._confirm = self._confirm, False
        if preview is None:
            self._original_failed = mode in ("compare", "edit")
            self.comparison_failed.emit(error)
            self.update()
            return
        self._original_failed = False
        if mode == "compare":
            self._comparison_source = preview.path, preview.stamp
            self._original = preview.image
        else:
            if mode == "current":
                self._loaded = preview.stamp
            self._clear()
            self._source, self._source_loaded = preview.path, preview.stamp
            self._pixels = preview.pixels
            self._image = preview.image
        self._scaled = QImage()
        self._status()
        self.update()
        if confirm:
            self._save()
            self._end_comparison()

    def _clear(self) -> None:
        self._original_failed = False
        self._selection = QRectF()
        self._anchor = None
        self.unsetCursor()
        self.update()

    def _escape(self) -> None:
        if self._pending in ("edit", "compare"):
            self.loader.cancel()
            self._pending = ""
            self._confirm = False
            return
        if self._anchor is not None or not self._selection.isEmpty():
            self._clear()
        else:
            self.exit_requested.emit()

    def _bounds(self) -> QRectF:
        image = self._image if self._original.isNull() else self._original
        if image.isNull():
            return QRectF()
        size = QSizeF(image.size()).scaled(QSizeF(self.size()), Qt.KeepAspectRatio)
        rect = QRectF(QPointF(), size)
        rect.moveCenter(QRectF(self.rect()).center())
        return rect

    def _screen_rect(self) -> QRectF:
        b, r = self._bounds(), self._selection
        return QRectF(b.x() + b.width() * r.x(), b.y() + b.height() * r.y(),
                      b.width() * r.width(), b.height() * r.height())

    def _point(self, pos: QPointF) -> QPointF:
        b = self._bounds()
        return QPointF((pos.x() - b.x()) / b.width(), (pos.y() - b.y()) / b.height())

    @staticmethod
    def _corners(r: QRectF):
        return (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())

    def _corner(self, pos: QPointF) -> int | None:
        if not self._selection.isEmpty():
            for i, corner in enumerate(self._corners(self._screen_rect())):
                if (pos - corner).manhattanLength() <= 10:
                    return i
        return None

    def mousePressEvent(self, event) -> None:
        if self._pending or not self._original.isNull():
            return
        if event.button() == Qt.RightButton:
            self._clear()
            return
        pos = event.position()
        corner = self._corner(pos)
        if event.button() != Qt.LeftButton or (corner is None and not self._bounds().contains(pos)):
            return
        self.setFocus()
        self._original_failed = False
        self._moving = QRectF()
        if corner is not None:
            self._anchor = self._corners(self._selection)[(corner + 2) % 4]
        else:
            self._anchor = self._point(pos)
            if self._selection.contains(self._anchor):
                self._moving = self._selection
            else:
                self._selection = QRectF()
                self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if not self._original.isNull() or self._bounds().isEmpty():
            return
        if self._anchor is not None:
            point = self._point(pos)
            if self._moving.isEmpty():
                self._selection = crop_geometry.frame(self._anchor, point, self._bounds())
            else:
                self._selection = crop_geometry.move(self._moving, point - self._anchor)
            self.update()
            return
        corner = self._corner(pos)
        if corner is not None:
            self.setCursor(Qt.SizeFDiagCursor if corner % 2 == 0 else Qt.SizeBDiagCursor)
        elif self._screen_rect().contains(pos):
            self.setCursor(Qt.SizeAllCursor)
        elif self._bounds().contains(pos):
            self.setCursor(Qt.CrossCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._anchor is not None:
            self.mouseMoveEvent(event)
            self._anchor = None
            r = self._screen_rect()
            if min(r.width(), r.height()) < 4:
                self._clear()

    def keyPressEvent(self, event) -> None:
        if event.key() != Qt.Key_Space or not self.current_path:
            return super().keyPressEvent(event)
        if event.isAutoRepeat() or self._anchor is not None or self._pending or self._image.isNull():
            return
        self._pending = "compare"
        self.loader.request(Path(self.current_path), first=True)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._end_comparison()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self._end_comparison()
        super().focusOutEvent(event)

    def _end_comparison(self) -> None:
        if self._pending == "compare" and not self._confirm:
            self.loader.cancel()
            self._pending = ""
        if not self._original.isNull():
            self._original = QImage()
            self._scaled = QImage()
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#191919"))
        if self._image.isNull():
            painter.setPen(Qt.white)
            message = "Cannot read JPEG" if self._paths else "No matching JPEGs"
            if self._pending:
                message = "Loading…"
            painter.drawText(self.rect(), Qt.AlignCenter, message)
            return
        target = self._bounds()
        size = (target.size() * self.devicePixelRatioF()).toSize()
        if self._scaled.size() != size:
            source = self._image if self._original.isNull() else self._original
            self._scaled = source.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        painter.drawImage(target, self._scaled)
        if self._selection.isEmpty() or not self._original.isNull():
            return
        r = self._screen_rect()
        shade = QPainterPath()
        shade.addRect(target)
        shade.addRect(r)
        painter.fillPath(shade, QColor(0, 0, 0, 160))
        painter.setPen(QPen(QColor(255, 255, 255, 170), 1))
        for fraction in (1/3, 2/3):
            x, y = r.x() + r.width() * fraction, r.y() + r.height() * fraction
            painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        painter.setPen(QPen(Qt.white, 2))
        painter.drawRect(r)
        painter.setPen(Qt.black)
        painter.setBrush(Qt.white)
        for corner in self._corners(r):
            painter.drawRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8))
