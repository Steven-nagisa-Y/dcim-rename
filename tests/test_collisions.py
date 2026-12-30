import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import localtime, strftime
from unittest.mock import patch

from tinydb import Query, TinyDB
from tinydb.storages import MemoryStorage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from Main import do_rename
from Rename import rename
from pattern_manager import PatternManager


class RenameCollisions(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = TinyDB(storage=MemoryStorage)
        self.addCleanup(self.db.close)

    def plan(self, path):
        path.write_bytes(b'original')
        manager = PatternManager()
        pattern = (manager.get_image_pattern_match(path.name)
                   or manager.get_video_pattern_match(path.name))
        do_rename(str(path.parent), path.name, self.db, pattern, str(path))
        return self.db.all()[-1]

    def test_existing_and_pending_names_in_same_folder(self):
        def target(offset):
            return strftime('IMG_%Y%m%d_%H%M%S.jpg', localtime(1700000000 + offset))

        # 已有文件尚未扫描，第二张照片还要避开第一张照片预定的名字。
        occupied = self.root / target(0)
        occupied.write_bytes(b'keep')
        first = self.plan(self.root / '1700000000000.jpg')
        second = self.plan(self.root / '1700000000100.jpg')
        self.assertEqual([first['new'], second['new']], [target(1), target(2)])
        rename(self.db, Query().status)
        self.assertEqual(occupied.read_bytes(), b'keep')
        for offset in (1, 2):
            self.assertEqual((self.root / target(offset)).read_bytes(), b'original')

    def test_same_video_name_in_separate_folders(self):
        for name in ('A', 'B'):
            folder = self.root / name
            folder.mkdir()
            record = self.plan(folder / '20250501_120000.mp4')
            self.assertEqual(record['status'], 'NEXT')
            self.assertEqual(record['new'], 'VID_20250501_120000.mp4')

    def test_fixed_name_already_occupied(self):
        (self.root / 'VID_20250501_120000.mp4').write_bytes(b'keep')
        record = self.plan(self.root / '20250501_120000.mp4')
        self.assertEqual(record['status'], 'ERROR')

    def test_new_files_after_scan_and_before_restore(self):
        source = self.root / '20250501_120000.mp4'
        target = self.root / self.plan(source)['new']
        for direction, occupied, original in [(0, target, source), (1, source, target)]:
            occupied.write_bytes(b'keep')
            with patch('Rename.os.rename', wraps=os.rename) as move:
                rename(self.db, Query().status, direction)
                move.assert_not_called()
            self.assertEqual(occupied.read_bytes(), b'keep')
            self.assertEqual(original.read_bytes(), b'original')
            occupied.unlink()
            rename(self.db, Query().status, direction)
            self.assertEqual(occupied.read_bytes(), b'original')
            self.assertFalse(original.exists())
