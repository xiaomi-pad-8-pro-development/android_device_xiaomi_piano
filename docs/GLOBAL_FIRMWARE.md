# Global firmware for piano

The first Global baseline uses the Android 17 full OTA
`piano_global-ota_full-OS4.0.1.0.XPYMIXM-user-17.0-c8bfb5c4fc.zip`.
Its payload SHA-256 is
`5343eaf4acd94ed69e6617e3ee6c173c194a522083c4512b229974298a795490`.
Both boot and vendor report the November 1, 2026 security patch.

The ROM includes the Global boot chain and `countrycode.img`. The latter
contains `global` and is covered by AVB. Xiaomi identifies this package as
`piano_global` for model `25091RP04G`. Compatibility with China hardware
has not been established. Keep the China baseline available for those devices
until the region and bootloader requirements have been validated.

## Changes from OS4.0.6.0.XPYCNXM

- 30 of 31 firmware images differ. Only `multiimgqti.img` is identical.
  The Global modem contains both `peach/bd_p81.elf` and `peach/bd_p81gl.elf`.
  Both peach Wi-Fi configs enable 802.11d.
- Stock now supplies the lazy Widevine APEX. The service security level and
  playback behavior still require testing on a device.
- The stock sensor calibration service is disabled and its VINTF fragment
  is empty. The Global dump lacks the QSAP sensor and DCF executables.
  Omit their startup files and the stale QSAP location startup file.
- The Global audio logger links tinyxml2. Use the same private stock library
  as the audio effects HAL. The Global ID provisioning library now links
  KeyMint V3 and the platform LLNDK library `libvendorsupport`.
- Both battery configurations and 47 thermal configurations matched after
  decoding. The device tree's existing speaker volume scaling is retained.

## Reproduce the vendor tree

Use the revisions of extract-utils and extract-tools in
`.github/scripts/hyperos-update.sh`. In the dump directory place the extracted
`vendor/`, `odm/` and `product/` directories alongside the 31 firmware images
listed in `proprietary-firmware.txt`. Run the following from the device tree
in a clean Android checkout with Git LFS installed.

```sh
./extract-files.py /absolute/path/to/dump
```

Normal extraction checks all input hashes before writing the vendor tree.
The Global update workflow uses `--kang` to refresh input and output hashes
after checking the release metadata. Review the generated device and vendor
changes together. Include both repositories in the same build.

## Verify a regenerated vendor tree

From the Android root run
`python3 device/xiaomi/piano/tools/check_piano_vendor.py vendor/xiaomi/piano`.
The update workflow runs this before publishing. It checks post-fixup pins,
the radio image hashes and A/B partition list, and compares both generated
mixers with the stock static overlay, including the order of nested controls.

Source PAL loads a single mixer file. Regenerate both vendor and ODM copies
together with their device tree pins. The Global static overlay supplies 11
startup controls and 53 paths. The regional dynamic headphone overlay remains
separate. After flashing, check voice recording, speaker playback at low
volume, stream restarts and headphone routing on hardware.

For a full local check, append `--dump /path/to/global-dump --kernel device/xiaomi/piano-kernel`.
This also compares userdata mount flags and the Global ODM audio perception
and Trusted VM properties. Review changes in these values before accepting a
new release. Existing persistent audio settings may survive an OTA.

The Global camera sensor service is installed on demand through the existing
`vendor.xiaomi.sensor.camera.IMiCam/default` interface. Verify its startup
with the physical camera and check for linker errors and SELinux denials.
Wi-Fi keeps its early boot writes. The ROM omits startup of the absent
Wi-Fi QoS daemon and the unbundled root touch diagnostics. Test both touch
panel variants, Wi-Fi reconnect, Bluetooth audio and pen input after boot.

## OTA release checks

Pass `--boot /path/to/stock/boot.img` to the vendor checker to compare the
embedded AVB rollback index with the device configuration. The Global
OS4.0.1.0 boot index is 1793491200. The custom boot chain uses index
1788220800 at location 3. The chain locations and the 2026-11-01
patch levels match stock. The lower index only matters to a locked
bootloader, which already rejects the custom key. Never lock the bootloader
with this ROM installed. The checker leaves the indices unchanged.

The configured dynamic group has 10 MiB reserved outside it. Check actual
image sizes and snapshot space using the finished target files. Validate
an incremental OTA from the previous signed build and a recovery boot
before distributing an update.
