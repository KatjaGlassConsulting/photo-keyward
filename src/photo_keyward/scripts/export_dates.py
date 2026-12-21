# src/photo_keyward/scripts/export_dates.py
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..constants import RAW_EXTENSIONS
from ._common import ExifToolError, exif_to_iso, find_files, read_exif_batch, save_json
from ._result import ScriptResult

ProgressCb = Callable[[int, int], None] | None


def run(folder: Path, progress_cb: ProgressCb = None) -> ScriptResult:
    """Export DateTimeOriginal of RAW files in ``folder`` to
    ``<folder>/dates.json``.

    JSON shape:
        { "<filename without extension>": { "date_taken": "YYYY-MM-DDTHH:MM:SS" } }
    """
    raws = find_files(folder, tuple(RAW_EXTENSIONS))
    total = len(raws)
    if total == 0:
        return ScriptResult(error="no RAW files in folder")

    try:
        records = read_exif_batch(raws, ["DateTimeOriginal"])
    except ExifToolError as e:
        return ScriptResult(error=str(e))

    out: dict[str, dict] = {}
    warnings: list[str] = []
    dates: dict[str, set[str]] = {}
    for i, raw in enumerate(raws, start=1):
        rec = records.get(raw, {})
        iso = exif_to_iso(rec.get("DateTimeOriginal"))
        if iso is None:
            warnings.append(f"no DateTimeOriginal on {raw.name}")
        else:
            dates.setdefault(raw.stem, set()).add(iso)
        if progress_cb is not None:
            progress_cb(i, total)

    for stem, values in dates.items():
        if len(values) > 1:
            warnings.append(f"conflicting RAW dates for {stem}, skipped")
        else:
            out[stem] = {"date_taken": next(iter(values))}

    try:
        save_json(folder / "dates.json", out)
    except OSError as e:
        return ScriptResult(error=f"failed to write dates.json: {e}")

    return ScriptResult(
        processed=len(out),
        skipped=total - len(out),
        warnings=tuple(warnings),
    )
