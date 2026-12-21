"""Single-image view over the grid's visible JPEGs."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import QWidget

from . import crop_geometry
from .trash import TRASH_DIR_NAME


class CutView(QWidget):
    exit_requested = Signal()
    status_changed = Signal(str)
    comparison_failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self._paths: list[str] = []
        self._index = 0
        self._loaded_path: str | None = None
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
        ):
            shortcut = QShortcut(key, self, callback)
            if key == "Esc":
                shortcut.setAutoRepeat(False)

    @property
    def current_path(self) -> str | None:
        return self._paths[self._index] if self._paths else None

    def set_paths(self, paths: list[str], preferred: str | None = None) -> None:
        previous = self.current_path
        target = preferred or previous
        self._paths = [p for p in paths if p.lower().endswith((".jpg", ".jpeg"))]
        index = self._paths.index(target) if target in self._paths else 0
        self._show_index(index)

    def _next(self) -> None:
        if self._index + 1 < len(self._paths):
            self._show_index(self._index + 1)

    def _show_index(self, index: int) -> None:
        self._index = index if self._paths else 0
        path = self.current_path
        if path != self._loaded_path:
            self._clear()
            self._original = QImage()
            self._scaled = QImage()
            self._loaded_path = path
            self._image = self._read(path) if path else QImage()
        if not path:
            status = "No matching JPEGs"
        else:
            status = f"{Path(path).name}    {index + 1} / {len(self._paths)}"
        self.status_changed.emit(f"Cut Mode    {status}")
        self.update()

    @staticmethod
    def _read(path: str) -> QImage:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        return reader.read()

    def _clear(self) -> None:
        self._selection = QRectF()
        self._anchor = None
        self.unsetCursor()
        self.update()

    def _escape(self) -> None:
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
        if not self._original.isNull():
            return
        if event.button() == Qt.RightButton:
            self._clear()
            return
        pos = event.position()
        corner = self._corner(pos)
        if event.button() != Qt.LeftButton or (corner is None and not self._bounds().contains(pos)):
            return
        self.setFocus()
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
        if event.isAutoRepeat() or self._anchor is not None:
            return
        try:
            self._compare(Path(self.current_path))
        except OSError as exc:
            self.comparison_failed.emit(f"Cannot access original: {exc}")

    def _compare(self, path: Path) -> None:
        trash = path.parent / TRASH_DIR_NAME
        prefix = f"{path.stem}_cut_"
        backup = trash / f"{prefix}001{path.suffix}"
        if backup.is_file():
            self._original = self._read(str(backup))
        elif not trash.is_dir() or not any(
            p.suffix.lower() == path.suffix.lower()
            and p.stem.lower().startswith(prefix.lower())
            and p.stem[len(prefix):].isdigit()
            for p in trash.iterdir()
        ):
            self._original = self._image
        if self._original.isNull():
            self.comparison_failed.emit(f"Original unavailable: {backup.name}")
            return
        self._scaled = QImage()
        self.update()

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._end_comparison()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self._end_comparison()
        super().focusOutEvent(event)

    def _end_comparison(self) -> None:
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
