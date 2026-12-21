"""Single-image view over the grid's visible JPEGs."""
from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QShortcut
from PySide6.QtWidgets import QWidget


class CutView(QWidget):
    exit_requested = Signal()
    status_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self._paths: list[str] = []
        self._index = 0
        self._image = QImage()
        for key, callback in (
            ("Left", lambda: self._show_index(max(0, self._index - 1))),
            ("Right", self._next),
            ("Home", lambda: self._show_index(0)),
            ("End", lambda: self._show_index(len(self._paths) - 1)),
            ("Esc", self.exit_requested.emit),
        ):
            QShortcut(key, self, callback)

    @property
    def current_path(self) -> str | None:
        return self._paths[self._index] if self._paths else None

    def set_paths(self, paths: list[str], preferred: str | None = None) -> None:
        previous = self.current_path
        target = preferred or previous
        self._paths = [p for p in paths if p.lower().endswith((".jpg", ".jpeg"))]
        index = self._paths.index(target) if target in self._paths else 0
        self._show_index(index, previous=previous)

    def _next(self) -> None:
        if self._index + 1 < len(self._paths):
            self._show_index(self._index + 1)

    def _show_index(self, index: int, *, previous: str | None = None) -> None:
        self._index = index if self._paths else 0
        path = self.current_path
        if not path:
            self._image = QImage()
            status = "No matching JPEGs"
        else:
            if path != previous:
                reader = QImageReader(path)
                reader.setAutoTransform(True)
                self._image = reader.read()
            status = f"{Path(path).name}    {index + 1} / {len(self._paths)}"
        self.status_changed.emit(f"Cut Mode    {status}")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#191919"))
        if self._image.isNull():
            painter.setPen(Qt.white)
            message = "Cannot read JPEG" if self._paths else "No matching JPEGs"
            painter.drawText(self.rect(), Qt.AlignCenter, message)
            return
        size = self._image.size().scaled(self.size(), Qt.KeepAspectRatio)
        target = QRect(0, 0, size.width(), size.height())
        target.moveCenter(self.rect().center())
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawImage(target, self._image)
