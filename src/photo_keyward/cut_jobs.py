"""Serialized JPEG preview loads and a dedicated thread for each write."""
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader

from . import crop_writer
from .crop_backup import original, version


@dataclass(frozen=True)
class Preview:
    path: Path
    stamp: tuple[int, int, int]
    pixels: tuple[int, int]
    image: QImage


class PreviewLoader(QObject):
    ready = Signal(int, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        # Only the worker accesses the cache. A navigation burst leaves at
        # most one obsolete decode running and replaces all queued work.
        self.pool.setMaxThreadCount(1)
        self._cache: OrderedDict[Path, Preview] = OrderedDict()
        self.generation = 0

    def cancel(self):
        self.generation += 1
        self.pool.clear()

    def release(self):
        self.cancel()
        self.pool.start(self._cache.clear)

    def request(self, path: Path, neighbors=(), *, first=False):
        self.cancel()
        generation = self.generation

        def load():
            try:
                preview = self._read(original(path) if first else path)
            except Exception as exc:
                self.ready.emit(generation, None, str(exc))
            else:
                self.ready.emit(generation, preview, "")

        self.pool.start(load)
        for neighbor in neighbors:
            self.pool.start(lambda p=neighbor: self._prefetch(p))

    def _prefetch(self, path):
        try:
            self._read(path)
        except Exception:
            # Report errors only when the user actually opens the file.
            pass

    def _read(self, path: Path) -> Preview:
        stamp = version(path)
        cached = self._cache.get(path)
        if cached and cached.stamp == stamp:
            self._cache.move_to_end(path)
            return cached
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        raw = reader.size()
        if max(raw.width(), raw.height()) > 3840:
            reader.setScaledSize(raw.scaled(3840, 3840, Qt.KeepAspectRatio))
        if reader.transformation() & QImageIOHandler.TransformationRotate90:
            raw.transpose()
        image = reader.read()
        if image.isNull() or not raw.isValid():
            raise OSError(f"{path.name}: {reader.errorString()}")
        if version(path) != stamp:
            raise OSError(f"{path.name} changed while loading")
        preview = Preview(path, stamp, raw.toTuple(), image)
        self._cache[path] = preview
        self._cache.move_to_end(path)
        while len(self._cache) > 3:
            self._cache.popitem(last=False)
        return preview


class WriteJob(QThread):
    def __init__(self, operation: crop_writer.Crop | crop_writer.Undo, parent):
        super().__init__(parent)
        self.operation = operation
        self.result = None
        self.error = ""

    def run(self):
        try:
            if isinstance(self.operation, crop_writer.Crop):
                self.result = crop_writer.save(self.operation)
            else:
                crop_writer.restore(self.operation)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
