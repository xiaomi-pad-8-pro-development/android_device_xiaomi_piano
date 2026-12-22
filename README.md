# Device tree for the Xiaomi Pad 8 Pro (piano)

| | |
| --- | --- |
| Path | `device/xiaomi/piano` |
| Android | 17 |
| Firmware | HyperOS 4 Global `OS4.0.1.0.XPYMIXM`, shipped in the ROM (the vendor tree needs Git LFS) |

The [Global firmware notes](docs/GLOBAL_FIRMWARE.md) cover the source package,
extraction checks and China hardware compatibility.

## Needs

| Path | Repository |
| --- | --- |
| `device/xiaomi/piano-kernel` | [kernel prebuilts](https://github.com/xiaomi-pad-8-pro-development/android_device_xiaomi_piano-kernel) (`6.6` plain, `6.6-sukisu` SukiSU Nova) |
| `vendor/xiaomi/piano` | [vendor](https://github.com/xiaomi-pad-8-pro-development/android_vendor_xiaomi_piano) |
| `hardware/xiaomi` | [LineageOS](https://github.com/LineageOS/android_hardware_xiaomi) |
| `hardware/qcom-caf/thermal` | [thermal HAL](https://github.com/xiaomi-pad-8-pro-development/android_hardware_qcom_thermal) |
| `device/xiaomi/piano-patches` | [ROM patches and PAL extensions](https://github.com/xiaomi-pad-8-pro-development/android_device_xiaomi_piano-patches) |

Keep both `piano.xml` and `piano-patches.xml` in the local manifests directory. Optional trees from [local_manifests](https://github.com/xiaomi-pad-8-pro-development/local_manifests) are picked up when synced.

## Build

```
source build/envsetup.sh
lunch lineage_piano-cp2a-userdebug   # LineageOS, Evolution X
lunch custom_piano-cp2a-userdebug    # PixelOS
m bacon
```

Release builds set `PIANO_AVB_KEY_PATH`; otherwise the AOSP test key is used.

## Open replacements for Xiaomi services

| Service | Replaces | Notes |
| --- | --- | --- |
| `battery/piano-battery-health` | Xiaomi battery anti-aging | Reads the stock rules and sends the charge table for the battery's age |
| `thermal/piano-thermald` | `mi_thermald` | Takes over when `vendor.piano.thermald.active` is `true`; not started otherwise |
| `ir/android.hardware.ir-service.piano` | `consumerir.qcom.so` | Same SPI bit stream as stock, checked byte for byte |

The formats they read are in [docs/XIAOMI_CONFIGS.md](docs/XIAOMI_CONFIGS.md).

## Credits

Parts adapted from [xiaomi-haotian-devs sm8750-common](https://github.com/xiaomi-haotian-devs/android_device_xiaomi_sm8750-common) (`1c858a2`). Layout follows [xiaomi-pad-8-development](https://github.com/xiaomi-pad-8-development).
