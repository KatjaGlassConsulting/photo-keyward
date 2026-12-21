"""Run with python -m unittest discover -s tests."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSettings, QThreadPool, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_keyward.exif_cache import ExifData
from photo_keyward.keyword_filter import KeywordFilter
from photo_keyward.main_window import MainWindow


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
        self.app.processEvents()

    def key(self, key, modifier=Qt.NoModifier):
        QTest.keyClick(self.app.focusWidget(), key, modifier)
        self.app.processEvents()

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
        self.app.processEvents()
        self.assertEqual(w._cut._image.size().toTuple(), (40, 60))
        for width, height in ((800, 400), (300, 600)):
            w._cut.resize(width, height)
            image = w._cut.grab().toImage()
            width, height = image.width(), image.height()
            self.assertGreater(image.pixelColor(width // 2, height // 2).red(), 240)
            # Portrait fills the height in a wide viewport and the width in a tall one.
            self.assertEqual(image.pixelColor(width // 2, 0).red() > 240, width > height)
            self.assertEqual(image.pixelColor(0, height // 2).red() > 240, width < height)

    def test_filter(self):
        w = self.window
        w._toggle_preview_action.setChecked(False)
        w._exif_cache.put_many({
            self.first: ExifData(None), self.last: ExifData(None, ("trip",))
        })
        w._cut_action.trigger()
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
