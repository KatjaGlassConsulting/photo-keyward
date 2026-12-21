import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from photo_keyward.constants import RAW_EXTENSIONS, SUPPORTED_EXTENSIONS
from photo_keyward.scripts import export_dates
from photo_keyward.trash import move_to_trash, restore_from_trash


class RawTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_move_and_restore(self):
        self.assertTrue(RAW_EXTENSIONS.isdisjoint(SUPPORTED_EXTENSIONS))
        names = {"IMG.JPG", "img.xmp", "IMG.JPG.XMP"}
        names.update("Img" + ext.upper() for ext in RAW_EXTENSIONS)
        other = {"IMG.png", "IMG2.NEF", "IMG.JPG.DNG"}
        for name in names | other:
            (self.root / name).touch()
        result = move_to_trash([str(self.root / "IMG.JPG")])
        self.assertEqual({p.name for p in (self.root / "trash").iterdir()}, names)
        self.assertTrue(all((self.root / name).exists() for name in other))
        self.assertFalse(restore_from_trash(result.groups).skipped)
        self.assertTrue(all((self.root / name).exists() for name in names))

    def test_export(self):
        files = [self.root / name for name in
                 ("a.NEF", "a.dng", "b.OrF", "b.CR3", "c.ARW", "d.RAF")]
        for p in files + [self.root / "e.jpg", self.root / "c.xmp"]:
            p.touch()
        records = {p: {"DateTimeOriginal": "2024:01:02 03:04:05"} for p in files}
        records[files[1]] = {"DateTimeOriginal": "2025:01:02 03:04:05"}
        records[files[-1]] = {}
        with patch.object(export_dates, "read_exif_batch", return_value=records) as read:
            result = export_dates.run(self.root)
        self.assertCountEqual(read.call_args.args[0], files)
        data = json.loads((self.root / "dates.json").read_text())
        self.assertEqual(set(data), {"b", "c"})
        self.assertEqual(data["b"]["date_taken"], "2024-01-02T03:04:05")
        self.assertEqual(len(result.warnings), 2)
