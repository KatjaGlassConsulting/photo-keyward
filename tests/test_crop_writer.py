import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageCms

from photo_keyward import crop_writer as writer
from photo_keyward.crop_backup import backup, original, version
from photo_keyward.exiftool_util import find_exiftool


class WriterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "Küste.JPG"
        self.icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        Image.new("RGB", (90, 60), "green").save(self.path, icc_profile=self.icc)

    def crop(self):
        stamp = version(self.path)
        return writer.Crop(self.path, self.path, stamp, stamp, (0, 0, 30, 45))

    def test_gaps_and_missing_original(self):
        trash = self.path.parent / "trash"
        trash.mkdir()
        (trash / "Küste_cut_007.JPG").write_bytes(b"test")
        with self.assertRaises(OSError):
            original(self.path)
        self.assertEqual(backup(self.path)[0].name, "Küste_cut_008.JPG")

    def test_failure_leaves_file_intact(self):
        before = self.path.read_bytes()
        for target in ("backup", "_metadata"):
            with patch.object(writer, target, side_effect=OSError("failure")):
                with self.assertRaises(OSError):
                    writer.save(self.crop())
            self.assertEqual(self.path.read_bytes(), before)
            self.assertFalse(list(self.path.parent.glob("*.tmp")))
        crop = self.crop()
        self.path.write_bytes(b"external change")
        with self.assertRaises(OSError):
            writer.save(crop)
        self.assertEqual(self.path.read_bytes(), b"external change")

    @unittest.skipUnless(find_exiftool(), "Requires ExifTool")
    def test_recrop_preserves_current_keywords_and_rejects_bad_backup(self):
        raw = self.path.read_bytes()
        writer.save(self.crop())
        writer._tool("-overwrite_original", "-XMP:Subject=Updated", str(self.path))
        current = self.path.read_bytes()
        source = original(self.path)
        undo = writer.save(writer.Crop(self.path, source, version(self.path),
                                       version(source), (0, 0, 75, 50)))
        self.assertEqual(source.read_bytes(), raw)
        self.assertEqual(undo.backup.read_bytes(), current)
        self.assertIn(b"Updated", writer._tool("-XMP:Subject", str(self.path)))
        written = self.path.read_bytes()
        undo.backup.write_bytes(b"damaged")
        with self.assertRaises(OSError):
            writer.restore(undo)
        self.assertEqual(self.path.read_bytes(), written)
        undo.backup.unlink()
        with self.assertRaises(OSError):
            writer.restore(undo)
        self.assertEqual(self.path.read_bytes(), written)

    @unittest.skipUnless(find_exiftool(), "Requires ExifTool")
    def test_metadata_orientation_and_undo(self):
        writer._tool("-overwrite_original", "-IFD0:Orientation#=6",
                     "-IPTC:Keywords=Sea", "-XMP:Subject=Sea",
                     "-XMP-lr:HierarchicalSubject=Travel|Sea",
                     "-EXIF:DateTimeOriginal=2024:05:01 11:22:33",
                     "-GPSLatitude=52.2", "-GPSLongitude=13.1", str(self.path))
        before = self.path.read_bytes()
        undo = writer.save(self.crop())
        with Image.open(self.path) as result:
            self.assertEqual(result.size, (30, 45))
            self.assertEqual(result.getexif()[274], 1)
            self.assertEqual(result.info["icc_profile"], self.icc)
        self.assertIn(b"Travel|Sea", writer._tool("-HierarchicalSubject", str(self.path)))
        writer.restore(undo)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(undo.backup.read_bytes(), before)
        with self.assertRaises(OSError):
            writer.restore(undo)
