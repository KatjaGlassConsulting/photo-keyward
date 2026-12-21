"""Normalized image coordinates: a square preserves the source aspect ratio."""
from PySide6.QtCore import QPointF, QRectF


def frame(anchor: QPointF, pointer: QPointF, bounds: QRectF) -> QRectF:
    """Project the mouse onto the nearest diagonal in screen coordinates."""
    dx, dy = pointer.x() - anchor.x(), pointer.y() - anchor.y()
    w, h = bounds.width(), bounds.height()
    scale = (abs(dx) * w**2 + abs(dy) * h**2) / (w**2 + h**2)
    x, y = anchor.x(), anchor.y()
    left = dx < 0 or (dx == 0 and x > .5)
    up = dy < 0 or (dy == 0 and y > .5)
    scale = min(scale, x if left else 1 - x, y if up else 1 - y)
    return QRectF(x - scale if left else x, y - scale if up else y,
                  scale, scale)


def move(rect: QRectF, delta: QPointF) -> QRectF:
    return rect.translated(
        max(-rect.left(), min(delta.x(), 1 - rect.right())),
        max(-rect.top(), min(delta.y(), 1 - rect.bottom())),
    )


def pixels(rect: QRectF, width: int, height: int) -> tuple[int, int, int, int]:
    """Exclusive right/bottom edges for Pillow."""
    w, h = max(1, round(rect.width() * width)), max(1, round(rect.height() * height))
    x = min(round(rect.left() * width), width - w)
    y = min(round(rect.top() * height), height - h)
    return x, y, x + w, y + h
