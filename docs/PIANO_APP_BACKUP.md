# Piano app backup and restore

The optional Global ports use Android Auto Backup. The host tool provides a
separate local snapshot for an unlocked owner profile on a userdebug build
with root ADB. It covers Notes 3.3.4.4 and Canvas 4.2.0. It stops the
selected app. Save work first, keep the tablet unlocked and leave the app
closed until the command finishes. Connect one trusted tablet.

Run from the Piano device repository. Use a new folder for each snapshot.

```sh
adb root
adb wait-for-device
python3 tools/piano_backup.py backup notes "$HOME/Piano-notes-01"
python3 tools/piano_backup.py backup canvas "$HOME/Piano-canvas-01"
adb unroot
python3 tools/piano_backup.py verify notes "$HOME/Piano-notes-01"
python3 tools/piano_backup.py verify canvas "$HOME/Piano-canvas-01"
```

The snapshot includes private databases, shared preferences and files, plus
app-specific external files including attachments and Canvas drawings.
It excludes caches, shared downloads, exports, device-protected storage,
no_backup and Android Keystore keys. Locked notes or other device-bound
data may remain unreadable after migration. Keep independent copies of
important exports. Store the unencrypted archives on encrypted storage.
The checksums detect corruption. Only restore snapshots you trust.

## Restore

Launch the same port once on the target to create its directories, then
save and close it. Restore replaces the covered folders. It needs space
for a second copy on the device and a new rescue snapshot on the host.
For a disposable test of Notes, run the following. Substitute canvas
and the corresponding folders for a drawing test.

```sh
adb root
adb wait-for-device
python3 tools/piano_backup.py restore notes "$HOME/Piano-notes-01" --rescue "$HOME/Piano-notes-before-restore"
adb unroot
```

The tool rejects an existing rescue directory, stages content, verifies
file digests after replacement and attempts rollback on errors. A lost USB
connection or power failure can interrupt rollback. Keep the rescue folder
and reconnect before reopening the app. A failed operation may leave a
.piano-* staging directory inside the app directories. Verify the restored
notes, attachments and editable strokes before removing any backups.

## Local verification

Run `python3 -B tools/test_piano_backup.py` for host fixture tests.
On-device SELinux, storage permissions, ADB access, and restoration of real
application data still require testing on a spare profile or test device
using its owner account.
