"""Run with python -m unittest discover -s tests."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, QSettings, QThreadPool, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_keyward import crop_geometry
from photo_keyward.exif_cache import ExifData
from photo_keyward.keyword_filter import KeywordFilter
from photo_keyward.main_window import MainWindow
from photo_keyward.exiftool_util import find_exiftool


class GeometryTest(unittest.TestCase):
    def test_drag_past_edges(self):
        for w, h in ((601, 401), (401, 601), (501, 501)):
            for x, y in ((-1, -1), (-1, 2), (2, -1), (2, 2)):
                rect = crop_geometry.frame(QPointF(.5, .5), QPointF(x, y), QRectF(0, 0, w, h))
                self.assertEqual(rect.width(), .5)
                self.assertEqual(rect.height(), .5)
                left, top, right, bottom = crop_geometry.pixels(rect, w, h)
                self.assertTrue(0 <= left < right <= w and 0 <= top < bottom <= h)
                self.assertLessEqual(abs(right - left - w / 2), .5)
                self.assertLessEqual(abs(bottom - top - h / 2), .5)


class CutModeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, LOCALAPPDATA=temp.name, QT_QPA_PLATFORM="offscreen")
        env.start()
        self.addCleanup(env.stop)
        self.app = QApplication.instance() or QApplication([])
        root = Path(temp.name)
        settings = QSettings(str(root / "test.ini"), QSettings.IniFormat)
        with patch("photo_keyward.main_window.QSettings", return_value=settings):
            self.window = MainWindow()
        self.addCleanup(QThreadPool.globalInstance().waitForDone)
        self.addCleanup(self.window.close)
        for name in ("a.jpg", "b.png", "c.JPEG"):
            Image.new("RGB", (60, 40), "red").save(root / name)
        self.window._grid.set_folder(temp.name)
        self.first, _, self.last = self.window._grid.paths()
        self.window.show()
        self.window.activateWindow()
        self.settle()

    def settle(self):
        for _ in range(10):
            self.app.processEvents()
            if self.window._write_job:
                self.assertTrue(self.window._write_job.wait(15000))
            self.assertTrue(self.window._cut.loader.pool.waitForDone(5000))
            self.app.processEvents()
            if not self.window._write_job and not self.window._cut._pending:
                return
        self.fail("Cut Mode did not settle")

    def key(self, key, modifier=Qt.NoModifier):
        QTest.keyClick(self.app.focusWidget(), key, modifier)
        self.settle()

    def test_navigation(self):
        w = self.window
        w._grid.select_path(self.last)
        self.key(Qt.Key_M, Qt.ControlModifier)
        self.assertEqual(w._cut.current_path, self.last)
        self.assertFalse(w._cut._image.isNull())
        self.assertFalse(w._preview.isVisible() or w._keyword_panel.isVisible())
        self.assertFalse(w._trash_action.isEnabled())
        self.key(Qt.Key_Left)
        self.assertEqual(w._cut.current_path, self.first)
        self.key(Qt.Key_End)
        self.assertEqual(w._cut.current_path, self.last)
        self.key(Qt.Key_Home)
        self.key(Qt.Key_Right)
        self.assertEqual(w._cut.current_path, self.last)
        for _ in range(2):
            self.key(Qt.Key_Right)
            self.assertTrue(w._cut_action.isChecked())
            self.assertEqual(w._cut.current_path, self.last)
        self.key(Qt.Key_Escape)
        self.assertFalse(w._cut_action.isChecked())
        self.assertEqual(w._grid.selected_paths(), [self.last])
        self.assertTrue(w._preview.isVisible() and w._keyword_panel.isVisible())
        self.assertTrue(w._trash_action.isEnabled())

    def test_orientation_and_fit(self):
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (60, 40), "red").save(self.first, exif=exif)
        w = self.window
        w._cut_action.trigger()
        self.settle()
        self.assertEqual(w._cut._image.size().toTuple(), (40, 60))
        for width, height in ((800, 400), (300, 600)):
            w._cut.resize(width, height)
            image = w._cut.grab().toImage()
            width, height = image.width(), image.height()
            self.assertGreater(image.pixelColor(width // 2, height // 2).red(), 240)
            # Portrait fills the height in a wide viewport and the width in a tall one.
            self.assertEqual(image.pixelColor(width // 2, 0).red() > 240, width > height)
            self.assertEqual(image.pixelColor(0, height // 2).red() > 240, width < height)

    def test_frame(self):
        self.window._cut_action.trigger()
        view = self.window._cut
        self.settle()
        b = view._bounds()

        def drag(start, end):
            QTest.mousePress(view, Qt.LeftButton, pos=start.toPoint())
            QTest.mouseMove(view, end.toPoint())
            QTest.mouseRelease(view, Qt.LeftButton, pos=end.toPoint())

        drag(b.center(), b.topLeft())
        r = view._selection
        self.assertAlmostEqual(r.width(), .5, delta=.005)
        self.assertAlmostEqual(r.height(), r.width())
        drag(view._screen_rect().center(), b.bottomRight())
        self.assertAlmostEqual(view._selection.right(), 1)
        self.assertAlmostEqual(view._selection.bottom(), 1)
        drag(view._screen_rect().topLeft(), view._screen_rect().center())
        self.assertAlmostEqual(view._selection.width(), .25, delta=.005)
        self.assertAlmostEqual(view._selection.right(), 1)
        saved = view._selection
        self.window.resize(1000, 700)
        self.settle()
        self.assertEqual(view._selection, saved)
        self.key(Qt.Key_Escape)
        self.assertTrue(view._selection.isEmpty())
        self.assertTrue(view.isVisible())
        b = view._bounds()
        drag(b.center(), b.topLeft())
        self.assertFalse(view._selection.isEmpty())
        QTest.mouseClick(view, Qt.RightButton)
        self.assertTrue(view._selection.isEmpty())

    def test_original_comparison(self):
        view = self.window._cut
        self.window._cut_action.trigger()
        self.settle()
        backup = Path(self.first).parent / "trash" / "a_cut_001.jpg"
        backup.parent.mkdir()
        Image.new("RGB", (120, 80), "blue").save(backup)
        b = view._bounds()
        QTest.mousePress(view, Qt.LeftButton, pos=b.center().toPoint())
        QTest.mouseRelease(view, Qt.LeftButton, pos=b.bottomRight().toPoint())
        selection = view._selection
        self.assertFalse(selection.isEmpty())

        def sample():
            image = view.grab().toImage()
            return image.pixelColor(image.width() // 3, image.height() // 3)

        self.assertLess(sample().red(), 130)
        QTest.keyPress(view, Qt.Key_Space)
        self.settle()
        self.assertGreater(sample().blue(), 240)
        QTest.keyRelease(view, Qt.Key_Space)
        self.assertEqual(view._selection, selection)
        self.assertLess(sample().red(), 130)
        self.key(Qt.Key_Right)
        self.assertTrue(view._selection.isEmpty())

    @unittest.skipUnless(find_exiftool(), "Requires ExifTool")
    def test_save_undo_and_edit_original(self):
        w = self.window
        w._cut_action.trigger()
        self.settle()
        path = Path(self.first)
        initial = path.read_bytes()
        self.key(Qt.Key_Return)
        self.assertFalse((path.parent / "trash").exists())

        def save():
            b = w._cut._bounds()
            QTest.mousePress(w._cut, Qt.LeftButton, pos=b.center().toPoint())
            QTest.mouseRelease(w._cut, Qt.LeftButton, pos=b.bottomRight().toPoint())
            self.key(Qt.Key_Return)
            self.assertTrue(w._cut._selection.isEmpty(), w.statusBar().currentMessage())

        save()
        self.assertEqual(w._cut.current_path, self.last)
        self.assertEqual((path.parent / "trash/a_cut_001.jpg").read_bytes(), initial)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w._cut.current_path, self.first)
        self.assertEqual(path.read_bytes(), initial)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(path.read_bytes(), initial)
        w._auto_next.trigger()
        self.assertFalse(w._settings.value("view/auto_next", type=bool))
        save()
        self.assertEqual(w._cut._image.width(), 30)
        prior = path.read_bytes()
        self.key(Qt.Key_O)
        self.assertEqual(w._cut._image.width(), 60)
        self.assertEqual(path.read_bytes(), prior)
        save()
        self.assertEqual(w._cut._image.width(), 30)
        self.assertEqual((path.parent / "trash/a_cut_003.jpg").read_bytes(), prior)
        w._auto_next.trigger()
        self.key(Qt.Key_End)
        save()
        self.assertEqual(w._cut.current_path, self.last)
        self.assertEqual(w._cut._image.width(), 30)

    def test_restore_first_original(self):
        w = self.window
        w._cut_action.trigger()
        self.settle()
        path = Path(self.first)
        prior = path.read_bytes()
        trash = path.parent / "trash"
        trash.mkdir()
        first = trash / "a_cut_001.jpg"
        Image.new("RGB", (120, 80), "blue").save(first)
        initial = first.read_bytes()
        (trash / "a_cut_002.jpg").write_bytes(prior)
        b = w._cut._bounds()
        QTest.mousePress(w._cut, Qt.LeftButton, pos=b.center().toPoint())
        QTest.mouseRelease(w._cut, Qt.LeftButton, pos=b.bottomRight().toPoint())
        QTest.keyPress(w._cut, Qt.Key_Space)
        self.key(Qt.Key_Return)
        QTest.keyRelease(w._cut, Qt.Key_Space)
        self.assertEqual(path.read_bytes(), initial)
        self.assertEqual((trash / "a_cut_003.jpg").read_bytes(), prior)
        self.assertEqual(w._cut.current_path, self.last)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(path.read_bytes(), prior)
        w._auto_next.trigger()
        self.key(Qt.Key_O)
        self.key(Qt.Key_Return)
        self.assertEqual(path.read_bytes(), initial)
        self.assertEqual((trash / "a_cut_004.jpg").read_bytes(), prior)
        self.assertEqual(w._cut.current_path, self.first)
        self.assertEqual(w._cut._image.width(), 120)

    def test_fast_navigation_and_preloading(self):
        w = self.window
        view = w._cut
        for i in range(6):
            Image.new("RGB", (100 + i, 50)).save(Path(self.first).parent / f"d{i}.jpg")
        w._grid.set_folder(str(Path(self.first).parent))
        w._cut_action.trigger()
        for _ in range(4):
            view._next()
        self.settle()
        self.assertEqual(view._image.width(), 102)
        self.assertEqual(set(view.loader._cache), {
            Path(self.first).parent / f"d{i}.jpg" for i in (1, 2, 3)
        })
        self.key(Qt.Key_Right)
        self.assertEqual(view._image.width(), 103)
        self.key(Qt.Key_Left)
        self.assertEqual(view._image.width(), 102)

    def test_large_rotated_preview_keeps_source_dimensions(self):
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (4800, 1200)).save(self.first, exif=exif)
        self.window._cut_action.trigger()
        self.settle()
        view = self.window._cut
        self.assertEqual(view._image.height(), 3840)
        self.assertEqual(view._pixels, (1200, 4800))
        view._selection = QRectF(0, 0, .5, .5)
        requests = []
        view.save_requested.disconnect(self.window._write_cut)
        view.save_requested.connect(requests.append)
        view._save()
        self.assertEqual(requests[0].box, (0, 0, 600, 2400))

    def test_write_failure_and_duplicate_enter(self):
        w = self.window
        w._cut_action.trigger()
        self.settle()
        selection = QRectF(0, 0, .5, .5)
        w._cut._selection = selection
        with patch("photo_keyward.crop_writer.save", side_effect=OSError("disk full")) as save:
            w._cut._save()
            w._cut._save()
            self.assertFalse(w.centralWidget().isEnabled())
            self.settle()
            save.assert_called_once()
        self.assertTrue(w.centralWidget().isEnabled())
        self.assertEqual(w._cut._selection, selection)
        self.assertEqual(w._cut.current_path, self.first)
        self.assertIn("disk full", w.statusBar().currentMessage())

    def test_close_waits_for_restore(self):
        w = self.window
        w._cut_action.trigger()
        self.settle()
        path = Path(self.first)
        backup = path.parent / "trash/a_cut_001.jpg"
        backup.parent.mkdir()
        Image.new("RGB", (90, 60)).save(backup)
        self.key(Qt.Key_O)
        w._cut._save()
        self.assertFalse(w.close())
        self.settle()
        self.assertFalse(w.isVisible())
        self.assertEqual(path.read_bytes(), backup.read_bytes())

    def test_missing_original_never_saves_existing_frame(self):
        w = self.window
        w._cut_action.trigger()
        self.settle()
        path = Path(self.first)
        trash = path.parent / "trash"
        trash.mkdir()
        (trash / "a_cut_002.jpg").write_bytes(path.read_bytes())
        w._cut._selection = QRectF(0, 0, .5, .5)
        self.key(Qt.Key_O)
        self.key(Qt.Key_Return)
        self.assertIn("Original unavailable", w.statusBar().currentMessage())
        self.assertFalse((trash / "a_cut_003.jpg").exists())

    def test_keys_follow_assignments(self):
        w = self.window
        folder = str(Path(self.first).parent)
        panel = w._filter_panel
        panel.set_folder(folder)
        w._keyword_panel.set_current_folder(folder)
        w._exif_cache.put_many({p: ExifData(None) for p in (self.first, self.last)})
        w._keyword_store.add("Trip")
        w._keyword_store.add_to_folder_subset(folder, "Trip")
        self.assertEqual(panel._list.count(), 1)
        with patch.object(w._keyword_writer, "assign"), patch.object(w._keyword_writer, "unassign"):
            for path in (self.first, self.last):
                w._grid.select_path(path)
                w._keyword_panel._dispatch_assign("Trip")
                self.assertEqual(panel._list.item(1).data(Qt.UserRole), "Trip")
            for path, count in ((self.first, 2), (self.last, 1)):
                w._grid.select_path(path)
                w._keyword_panel._dispatch_unassign("Trip")
                self.assertEqual(panel._list.count(), count)
        w._exif_cache.put_many({self.first: ExifData(None, (), ("Travel|Sea",))})
        self.assertEqual(panel._current_keys(), ["Travel|Sea"])
        w._grid.select_path(self.first)
        w._on_move_to_trash()
        self.assertEqual(panel._current_keys(), [])
        w._on_undo_trash()
        self.assertEqual(panel._current_keys(), ["Travel|Sea"])

    def test_keys_untagged_filter_and_folder_change(self):
        w = self.window
        folder = Path(self.first).parent
        panel = w._filter_panel
        panel.set_folder(str(folder))
        w._exif_cache.put_many({self.first: ExifData(None, ("A",)), self.last: ExifData(None)})
        panel._list.item(1).setCheckState(Qt.Unchecked)
        self.assertIn(self.last, w._grid.paths())
        w._exif_cache.put_many({self.last: ExifData(None, ("B",))})
        self.assertEqual(panel._current_keys(), ["A", "B"])
        self.assertNotIn(self.last, w._grid.paths())
        other = folder / "other"
        other.mkdir()
        panel.set_folder(str(other))
        w._exif_cache.put_many({self.first: ExifData(None, ("C",))})
        self.assertEqual(panel._current_keys(), [])
        panel.set_folder(str(folder))
        self.assertEqual(panel._current_keys(), ["B", "C"])

    def test_cut_delete_and_undo(self):
        w = self.window
        first, last = Path(self.first), Path(self.last)
        raw = last.with_suffix(".NEF")
        raw.touch()
        w._grid.select_path(self.first)
        self.key(Qt.Key_M, Qt.ControlModifier)
        self.key(Qt.Key_Right)
        self.key(Qt.Key_Delete)
        self.assertTrue(first.exists())
        self.assertFalse(last.exists())
        self.assertFalse(raw.exists())
        self.assertEqual(w._cut.current_path, self.first)
        self.key(Qt.Key_Delete)
        self.assertIsNone(w._cut.current_path)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w._cut.current_path, self.first)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertTrue(raw.exists())
        self.assertEqual(w._cut.current_path, self.last)
        self.key(Qt.Key_Left)
        self.key(Qt.Key_Delete)
        self.assertEqual(w._cut.current_path, self.last)

    def test_filter(self):
        w = self.window
        w._toggle_preview_action.setChecked(False)
        w._exif_cache.put_many({
            self.first: ExifData(None), self.last: ExifData(None, ("trip",))
        })
        w._cut_action.trigger()
        self.settle()
        emit = w._filter_panel.filter_changed.emit
        emit(KeywordFilter(frozenset({"trip"}), False, False))
        self.key(Qt.Key_Right)
        self.assertTrue(w._cut_action.isChecked())
        self.assertEqual(w._cut.current_path, self.last)
        emit(KeywordFilter(frozenset(), False, False))
        self.assertIsNone(w._cut.current_path)
        emit(KeywordFilter(frozenset(), True, True))
        self.assertEqual(w._cut.current_path, self.first)
        self.key(Qt.Key_Escape)
        self.assertFalse(w._preview.isVisible())
        self.assertEqual(w._grid.selected_paths(), [self.first])
