#!/usr/bin/env python3
"""Owner-profile Notes and Canvas snapshots for a trusted rooted ADB connection."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import uuid

APPS = {"notes": ("com.miui.notes", "3344"), "canvas": ("com.miui.creation", "420")}
ROOTS = {"private": ("databases", "shared_prefs", "files"), "external": ("files",)}


def digest(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def inventory(path, kind):
    result = {}
    with tarfile.open(path, "r:") as archive:
        for item in archive:
            parts = item.name.split("/")
            if (parts[0] not in ROOTS[kind] or any(p in ("", ".", "..") for p in parts)
                    or not (item.isdir() or item.isfile()) or item.name in result
                    or (len(parts) == 1 and not item.isdir()) or item.issparse()):
                raise ValueError("Unexpected archive entry: " + item.name)
            result[item.name] = digest(archive.extractfile(item)) if item.isfile() else None
    return result


def verify(folder, app):
    meta = json.loads((folder / "snapshot.json").read_text())
    if (meta["format"] != 1 or (meta["package"], meta["version"]) != APPS[app]
            or set(meta["sha256"]) != set(ROOTS)):
        raise ValueError("Wrong app, version or snapshot format")
    files = {}
    for kind in ROOTS:
        path = folder / (kind + ".tar")
        with path.open("rb") as stream:
            if digest(stream) != meta["sha256"][kind]:
                raise ValueError("Corrupt " + kind + " archive")
        files[kind] = inventory(path, kind)
    if not any(v is not None for v in files["private"].values()):
        raise ValueError("Refusing a snapshot without internal data")
    return files


class Device:
    def __init__(self, app):
        self.app = app
        self.package, version = APPS[app]
        self.roots = {"private": "/data/user/0/" + self.package,
                      "external": "/storage/emulated/0/Android/data/" + self.package}
        if self.shell("id -u") != "0" or self.shell("am get-current-user") != "0":
            raise RuntimeError("Requires root ADB and unlocked owner profile")
        if self.shell("am get-started-user-state 0") != "RUNNING_UNLOCKED":
            raise RuntimeError("Unlock the owner profile")
        package_info = self.shell("dumpsys package " + self.package)
        if (("versionCode=" + version) not in package_info.split()
                or "org.lineageos.piano.ImportActivity" not in package_info):
            raise RuntimeError("Install the matching Piano port first")
        self.uid = int(self.shell("stat -c %u " + self.roots["private"]))
        if self.uid < 10000:
            raise RuntimeError("Unexpected package UID")
        for root in self.roots.values():
            self.shell(f"test -d {root} && test ! -L {root}")
        self.stop()

    def shell(self, command, **kwargs):
        kwargs.setdefault("stdout", subprocess.PIPE)
        output = subprocess.run(["adb", "shell", "-T", command], check=True, **kwargs).stdout
        return output.decode().strip() if output is not None else ""

    def stop(self):
        self.shell("am force-stop --user 0 " + self.package)

    def capture(self, kind, path):
        root = self.roots[kind]
        names = []
        for name in ROOTS[kind]:
            state = self.shell(f"cd {root} || exit 1; test ! -L {name} || exit 1; "
                               f"if test -d {name}; then echo dir; else test ! -e {name}; fi")
            if state == "dir":
                names.append(name)
        if names:
            with path.open("xb") as stream:
                self.shell(f"cd {root} && tar -cf - " + " ".join(names), stdout=stream)
        else:
            with tarfile.open(path, "x"):
                pass
        return inventory(path, kind)

    def backup(self, folder):
        folder.mkdir(mode=0o700)
        hashes = {}
        for kind in ROOTS:
            path = folder / (kind + ".tar")
            self.capture(kind, path)
            with path.open("rb") as stream:
                hashes[kind] = digest(stream)
        meta = dict(format=1, package=self.package, version=APPS[self.app][1], sha256=hashes)
        (folder / "snapshot.json").write_text(json.dumps(meta, indent=2) + "\n")
        verify(folder, self.app)

    def restore(self, folder, rescue):
        expected = verify(folder, self.app)
        self.backup(rescue)
        print("Verified pre-restore snapshot:", rescue, flush=True)
        tag = ".piano-" + uuid.uuid4().hex
        moves = []
        with tempfile.TemporaryDirectory() as tmp:
            # Rebuild each tar with plain files, no links, owners or extended metadata.
            for kind, root in self.roots.items():
                stage = root + "/" + tag
                self.shell(f"mkdir -m 700 {stage} && mkdir {stage}/old {stage}/new")
                if not expected[kind]:
                    continue
                safe = Path(tmp) / (kind + ".tar")
                with tarfile.open(folder / (kind+".tar"), "r:") as src, tarfile.open(safe, "w") as dst:
                    for item in src:
                        entry = tarfile.TarInfo(item.name)
                        entry.type = tarfile.DIRTYPE if item.isdir() else tarfile.REGTYPE
                        entry.mode = 0o700 if item.isdir() else 0o600
                        entry.size = 0 if item.isdir() else item.size
                        entry.mtime = int(item.mtime)
                        dst.addfile(entry, None if item.isdir() else src.extractfile(item))
                if inventory(safe, kind) != expected[kind]:
                    raise ValueError("Staging mismatch")
                with safe.open("rb") as stream:
                    self.shell(f"cd {stage}/new && tar -xf -", stdin=stream)
                if kind == "private":
                    self.shell(f"chown -R {self.uid}:{self.uid} {stage}/new")
            self.stop()
            try:
                for kind, root in self.roots.items():
                    for name in ROOTS[kind]:
                        live = root + "/" + name
                        old, new = (root + "/" + tag + "/" + x + "/" + name for x in ("old", "new"))
                        if self.shell(f"if test -d {live}; then echo yes; fi") == "yes":
                            self.shell(f"mv {live} {old}")
                            moves.append((old, live))
                        if name in expected[kind]:
                            self.shell(f"mv {new} {live}")
                            moves.append((live, new))
                            if kind == "private":
                                self.shell(f"restorecon -RF {live}")
                    if self.capture(kind, Path(tmp) / (kind+".check")) != expected[kind]:
                        raise ValueError("Restore readback mismatch")
            except BaseException:
                for source, target in reversed(moves):
                    self.shell(f"mv {source} {target}")
                raise
            for root in self.roots.values():
                self.shell(f"rm -rf {root}/{tag}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("app", choices=APPS)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rescue", type=Path, help="new directory for the required rollback copy")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "backup":
        Device(args.app).backup(args.folder)
    else:
        verify(args.folder, args.app)
        if args.action == "restore":
            if not args.rescue:
                parser.error("restore requires --rescue NEW_DIRECTORY")
            Device(args.app).restore(args.folder, args.rescue)
    print(args.app, args.action, "verified")


if __name__ == "__main__":
    main()
