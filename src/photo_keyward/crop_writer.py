"""Write a verified JPEG beside its destination before replacing it."""
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageOps

from .crop_backup import backup, digest, original, version
from .exiftool_util import EXIFTOOL_MISSING_MESSAGE, exiftool_argfile, find_exiftool


@dataclass(frozen=True)
class Crop:
    path: Path
    source: Path
    loaded: tuple[int, int, int]
    source_loaded: tuple[int, int, int]
    box: tuple[int, int, int, int] | None  # None restores the complete first backup


@dataclass(frozen=True)
class Undo:
    path: Path
    saved: tuple[int, int, int]
    backup: Path
    checksum: bytes


def _tool(*args: str) -> bytes:
    exe = find_exiftool()
    if not exe:
        raise OSError(EXIFTOOL_MISSING_MESSAGE)
    with exiftool_argfile(args) as argfile:
        result = subprocess.run(
            [exe, "-charset", "filename=utf8", "-@", argfile],
            capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    if result.returncode:
        raise OSError(result.stderr.decode("utf8", "replace").strip() or "ExifTool failed")
    return result.stdout


def _metadata(current: Path, temp: Path, size: tuple[int, int]) -> None:
    w, h = size
    _tool("-overwrite_original", "-TagsFromFile", str(current), "-all:all",
          "--IFD1:all", "--PreviewImage", "--JpgFromRaw", "--ThumbnailImage",
          "-IFD0:Orientation#=1", "-ExifIFD:ExifImageWidth=" + str(w),
          "-ExifIFD:ExifImageHeight=" + str(h),
          "-IFD0:ImageWidth=" + str(w), "-IFD0:ImageHeight=" + str(h),
          "-XMP-tiff:Orientation#=1", f"-XMP-tiff:ImageWidth={w}",
          f"-XMP-tiff:ImageHeight={h}", f"-XMP-exif:ExifImageWidth={w}",
          f"-XMP-exif:ExifImageHeight={h}", str(temp))
    before, after = json.loads(_tool(
        "-j", "-G1", "-a", "-n", "-Keywords", "-Subject", "-HierarchicalSubject",
        "-DateTimeOriginal", "-GPSLatitude", "-GPSLongitude", "-Rating",
        "-Copyright", "-Model", "-LensModel", str(current), str(temp)))
    for data in (before, after):
        data.pop("SourceFile", None)
    if before != after:
        raise OSError("Metadata verification failed")


def _check(path: Path, expected: tuple[int, int, int]) -> None:
    if path.is_symlink() or version(path) != expected:
        raise OSError(f"File changed or linked. Reload {path.name} before editing.")


def _temporary(path: Path) -> Path:
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as f:
        return Path(f.name)


def _render(crop: Crop, saved: Path, temp: Path) -> None:
    if crop.box is None:
        shutil.copyfile(crop.source, temp)
        with Image.open(temp, formats=["JPEG"]) as image:
            image.load()
        if digest(temp) != digest(crop.source):
            raise OSError("Original verification failed")
        return
    source = saved if crop.source == crop.path else crop.source
    with Image.open(source, formats=["JPEG"]) as image:
        ImageOps.exif_transpose(image, in_place=True)
        x, y, right, bottom = crop.box
        if not (0 <= x < right <= image.width and 0 <= y < bottom <= image.height):
            raise ValueError("Invalid crop bounds")
        icc = image.info.get("icc_profile")
        region = image.crop(crop.box)
        size = region.size
        region.save(temp, "JPEG", quality=98, subsampling=0, icc_profile=icc)
    _metadata(saved, temp, size)
    with Image.open(temp) as result:
        result.load()
        if (result.size != size or result.getexif().get(274, 1) != 1
                or result.info.get("icc_profile") != icc):
            raise OSError("JPEG verification failed")


def save(crop: Crop) -> Undo:
    path = crop.path
    _check(path, crop.loaded)
    _check(crop.source, crop.source_loaded)
    if path.suffix.lower() not in (".jpg", ".jpeg") or not os.access(path, os.W_OK):
        raise OSError("A writable JPEG is required")
    if crop.box is None and (crop.source == path or crop.source != original(path)):
        raise OSError("First backup unavailable")
    saved, checksum = backup(path)
    temp = _temporary(path)
    try:
        _render(crop, saved, temp)
        _check(crop.source, crop.source_loaded)
        if digest(saved) != checksum or digest(path) != checksum:
            raise OSError("Original or backup changed during processing")
        _check(path, crop.loaded)
        undo = Undo(path, version(temp), saved, checksum)
        os.replace(temp, path)
        return undo
    finally:
        temp.unlink(missing_ok=True)


def restore(undo: Undo) -> None:
    _check(undo.path, undo.saved)
    temp = _temporary(undo.path)
    try:
        shutil.copyfile(undo.backup, temp)
        if digest(temp) != undo.checksum:
            raise OSError("Backup has changed")
        _check(undo.path, undo.saved)
        os.replace(temp, undo.path)
    finally:
        temp.unlink(missing_ok=True)
