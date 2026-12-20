# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_piano_vendor as audit


class InventoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = self.root / 'radio'
        self.files.mkdir()
        self.pin = 'dsp.img;AB|' + 'a' * 40 + '\n'
        self.listing = self.root / 'pins.txt'
        self.listing.write_text(self.pin)
        (self.files / 'dsp.img').touch()

    def check(self):
        with patch.object(audit, 'DEVICE', self.root):
            return audit.inventory(self.files, 'pins.txt')

    def test_complete(self):
        self.assertEqual(self.check(), {'dsp.img': 'a' * 40})

    def test_removed_blob_restored_by_git(self):
        (self.files / 'obsolete.img').touch()
        with self.assertRaisesRegex(ValueError, 'obsolete.img'):
            self.check()

    def test_missing(self):
        (self.files / 'dsp.img').unlink()
        with self.assertRaisesRegex(ValueError, 'missing.*dsp.img'):
            self.check()

    def test_duplicate(self):
        self.listing.write_text(self.pin * 2)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.check()


class OtaTest(unittest.TestCase):
    def test_release_board(self):
        audit.check_ota(None)

    def test_missing_partition_or_duplicate_location(self):
        board = (audit.DEVICE / 'BoardConfig.mk').read_text()
        with tempfile.TemporaryDirectory() as tmp, patch.object(audit, 'DEVICE', Path(tmp)):
            for old, new in [('    init_boot ', '    missing_boot '),
                             ('BOOT_ROLLBACK_INDEX_LOCATION := 3', 'BOOT_ROLLBACK_INDEX_LOCATION := 1')]:
                self.assertIn(old, board)
                (Path(tmp) / 'BoardConfig.mk').write_text(board.replace(old, new))
                with self.assertRaises(ValueError):
                    audit.check_ota(None)

    def test_missing_footer(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp) / 'boot.img'
            boot.write_bytes(bytes(512))
            with self.assertRaisesRegex(ValueError, 'AVB footer'):
                audit.check_ota(boot)
