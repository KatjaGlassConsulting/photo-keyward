"""Versioned, exclusive JPEG backups. Sidecars stay in place."""
import os
import shutil
from hashlib import file_digest
from pathlib import Path

from .trash import TRASH_DIR_NAME


def version(path: Path) -> tuple[int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").digest()


def _highest(path: Path) -> int:
    folder = path.parent / TRASH_DIR_NAME
    prefix = f"{path.stem}_cut_"
    if not folder.exists():
        return 0
    return max((
        int(p.stem[len(prefix):]) for p in folder.iterdir()
        if p.suffix.lower() == path.suffix.lower()
        and p.stem.lower().startswith(prefix.lower())
        and p.stem[len(prefix):].isdecimal()
    ), default=0)


def original(path: Path) -> Path:
    first = path.parent / TRASH_DIR_NAME / f"{path.stem}_cut_001{path.suffix}"
    if first.is_file():
        return first
    if _highest(path):
        raise OSError(f"Original unavailable: {first.name}")
    return path


def backup(path: Path) -> tuple[Path, bytes]:
    folder = path.parent / TRASH_DIR_NAME
    folder.mkdir(exist_ok=True)
    target = folder / f"{path.stem}_cut_{_highest(path) + 1:03d}{path.suffix}"
    stream = target.open("xb")
    try:
        with stream, path.open("rb") as source:
            shutil.copyfileobj(source, stream)
            stream.flush()
            os.fsync(stream.fileno())
        checksum = digest(target)
        if checksum != digest(path):
            raise OSError("Backup verification failed")
        return target, checksum
    except Exception:
        target.unlink(missing_ok=True)
        raise
