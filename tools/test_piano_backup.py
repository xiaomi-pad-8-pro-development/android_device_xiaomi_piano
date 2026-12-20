import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from piano_backup import APPS, Device, verify, inventory


class Fixture(Device):
    """Exercise the same staging commands on a disposable local filesystem."""
    def __init__(self, folder, app):
        self.app = app
        self.package = APPS[app][0]
        self.uid = os.getuid()
        self.roots = {k: str(folder / k) for k in ("private", "external")}
        self.fail = False
        for path in self.roots.values():
            (Path(path) / "files").mkdir(parents=True)
        self.db = folder / "private/databases/app.db"
        self.db.parent.mkdir()
        self.db.write_bytes(b"database")
        self.image = folder / "external/files/Sketch 画.png"
        self.image.write_bytes(b"art")

    def stop(self):
        pass

    def shell(self, command, **kwargs):
        if command.startswith(("restorecon ", "chown ")):
            return ""
        if self.fail and command.startswith("mv ") and "/new/files " in command and "external" in command:
            self.fail = False
            raise OSError("Simulated restore failure")
        kwargs.setdefault("stdout", subprocess.PIPE)
        out = subprocess.run(["sh", "-c", command], check=True,
                             env=dict(os.environ, COPYFILE_DISABLE="1"), **kwargs).stdout
        return out.decode().strip() if out is not None else ""


class TestBackup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "snapshot"
        self.device = Fixture(self.root, "canvas")
        self.device.backup(self.folder)

    def test_restore_and_rescue(self):
        self.device.db.write_bytes(b"newer")
        self.device.image.unlink()
        rescue = self.root / "rescue"
        self.device.restore(self.folder, rescue)
        self.assertEqual(self.device.db.read_bytes(), b"database")
        self.assertEqual(self.device.image.read_bytes(), b"art")
        self.device.restore(rescue, self.root / "another")
        self.assertEqual(self.device.db.read_bytes(), b"newer")
        self.assertFalse(self.device.image.exists())

    def test_rollback(self):
        self.device.db.write_bytes(b"newer")
        self.device.fail = True
        with self.assertRaises(OSError):
            self.device.restore(self.folder, self.root / "rescue")
        self.assertEqual(self.device.db.read_bytes(), b"newer")
        self.assertEqual(self.device.image.read_bytes(), b"art")

    def test_reject_wrong_app_and_damage(self):
        with self.assertRaises(ValueError):
            verify(self.folder, "notes")
        (self.folder / "private.tar").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.device.restore(self.folder, self.root / "rescue")
        self.assertFalse((self.root / "rescue").exists())

    def test_unsafe_entries(self):
        bad = self.root / "bad.tar"
        for name, kind in [("files/../x",tarfile.REGTYPE), ("files/link",tarfile.SYMTYPE),
                           ("/absolute",tarfile.REGTYPE), ("lib/bin",tarfile.REGTYPE)]:
            with tarfile.open(bad, "w") as tar:
                entry = tarfile.TarInfo(name)
                entry.type = kind
                tar.addfile(entry, io.BytesIO())
            with self.assertRaises(ValueError):
                inventory(bad, "private")


if __name__ == "__main__":
    unittest.main()
