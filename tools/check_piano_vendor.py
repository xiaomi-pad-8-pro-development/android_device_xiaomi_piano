#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify generated Piano vendor files before publishing a Global rebase."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

DEVICE = Path(__file__).resolve().parents[1]


def pins(filename):
    for line in (DEVICE / filename).read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        spec, *hashes = line.split('|')
        dest = spec.lstrip('-').split(';')[0].split(':')[-1]
        if not hashes or not re.fullmatch('[0-9a-f]{40}', hashes[-1]):
            raise ValueError(f'Missing output pin for {dest}')
        yield dest, hashes[-1]


def inventory(root, filename):
    expected = {}
    for name, sha in pins(filename):
        if name in expected:
            raise ValueError(f'Duplicate destination in {filename}: {name}')
        expected[name] = sha
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*')
              if p.is_file() or p.is_symlink()}
    missing = sorted(expected.keys() - actual)
    extra = sorted(actual - expected.keys())
    if not expected or missing or extra:
        raise ValueError(f'{filename} inventory mismatch: missing {missing[:5]}, extra {extra[:5]}')
    return expected


def verify(path, expected):
    digest = hashlib.sha1()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f'Pin mismatch for {path}')


def signature(node):
    return node.tag, node.attrib, [signature(child) for child in node]


def check_mixer(root):
    sku = Path('etc/audio/sku_sun')
    overlay = ET.parse(root / 'odm' / sku / 'mixer_paths_overlay_static.xml').getroot()
    if not overlay.findall('ctl') or not overlay.findall('path'):
        raise ValueError('Static overlay is missing defaults or routes')
    for part in ('odm', 'vendor'):
        mixer = ET.parse(root / part / sku / 'mixer_paths_sun_mtp.xml').getroot()
        for entry in overlay:
            matches = [node for node in mixer.findall(entry.tag)
                       if node.get('name') == entry.get('name') and node.get('id') == entry.get('id')]
            if len(matches) != 1 or signature(matches[0]) != signature(entry):
                raise ValueError(f'{part} mixer disagrees with static overlay for {entry.attrib}')
    print(f'Both mixers match {len(overlay)} static entries')


def check_peripherals(root):
    init = root / 'odm/etc/init'
    for path in (DEVICE / 'rootdir/etc/init.xiaomi.rc', init / 'init.mfp-daemon.aidl.rc',
                 init / 'vendor.xiaomi.hw.touchfeature-service.rc'):
        for line in path.read_text().splitlines():
            fields = line.split()
            if len(fields) != 3 or fields[0] != 'chmod':
                continue
            node = fields[2]
            if node.startswith('/dev/input/event') or (
                    node in ('/dev/xiaomi-touch', '/dev/xiaomi-fp', '/dev/mifp_id')
                    and int(fields[1], 8) & 0o007):
                raise ValueError(f'Review input permissions in {path}: {line}')

    make = (DEVICE / 'device.mk').read_text()
    copies = dict((dest, DEVICE / src) for src, dest in re.findall(
        r'\$\(LOCAL_PATH\)/(configs/\S+?):\$\(TARGET_COPY_OUT_VENDOR\)/usr/(\S+)', make))
    for product in ('3280', '3281', '4d80', '5081'):
        name = f'Vendor_0022_Product_{product}'
        layout = copies[f'keylayout/{name}.kl'].read_text()
        chars = copies[f'keychars/{name}.kcm'].read_text()
        config = copies[f'idc/{name}.idc'].read_text()
        buttons = re.findall(r'^key\s+\d+\s+(BUTTON_\d+)', layout, re.M)
        if not buttons or 'keyboard.doNotWakeByDefault = 1' not in config:
            raise ValueError(f'Check pen layout and wake policy for {name}')
        for button in buttons:
            if not re.search(rf'key\s+{button}\s*\{{\s*base:\s*none\s*\}}', chars):
                raise ValueError(f'Missing non-typing mapping for {name} {button}')

    for chipset in ('peach', 'peach_v2'):
        config = root / 'vendor/etc/wifi' / chipset / 'WCNSS_qcom_cfg.ini'
        lines = config.read_text().splitlines()
        for key in ('g11dSupportEnabled', 'gCountryCodePriority'):
            if [s for s in lines if s.startswith(key + '=')] != [key + '=1']:
                raise ValueError(f'Review {chipset} regulatory setting {key}')

    effect = DEVICE / 'dolby/DolbyManager/src/co/aospa/dolby/DolbyAudioEffect.kt'
    uuid, = re.findall(r'UUID.fromString\("([0-9a-f-]+)"\)', effect.read_text())
    for name in ('audio_effects.xml', 'audio_effects_config.xml'):
        config = ET.parse(root / 'vendor/etc/audio/sku_sun' / name)
        libraries = {e.get('name'): e.get('path') for e in config.findall('.//{*}library')}
        matches = [libraries.get(e.get('library')) for e in config.findall('.//{*}effect')
                   if e.get('uuid') == uuid]
        if matches != ['libhwdapaidl.so'] or not (root / 'vendor/lib64/soundfx/libhwdapaidl.so').is_file():
            raise ValueError(f'Dolby effect mismatch in {name}')
    print('Checked input permissions, pen mappings, Wi-Fi country settings and Dolby effects')


def check_device(root, dump, kernel):
    for path in [*DEVICE.glob('overlay/**/*.xml'), *DEVICE.glob('configs/**/*.xml')]:
        ET.parse(path)
    display = ET.parse(DEVICE / 'overlay/FrameworkOverlayPiano/res/values/config.xml')
    def curve(name):
        return [int(n.text) for n in display.findall(f".//integer-array[@name='{name}']/item")]
    lux = curve('config_autoBrightnessLevels')
    levels = curve('config_autoBrightnessLcdBacklightValues')
    if not lux or sorted(set(lux)) != lux or len(levels) != len(lux) + 1 or sorted(levels) != levels:
        raise ValueError('Invalid automatic brightness curve')

    power = json.loads((DEVICE / 'configs/power/powerhint.json').read_text())
    nodes = {n['Name']: n for n in power['Nodes']}
    if len(nodes) != len(power['Nodes']):
        raise ValueError('Duplicate power node')
    for n in nodes.values():
        if not 0 <= n.get('DefaultIndex', 0) < len(n['Values']):
            raise ValueError(f'Invalid power default for {n["Name"]}')
    for action in power['Actions']:
        if action['Value'] not in nodes[action['Node']]['Values']:
            raise ValueError(f'Unknown power target {action}')

    camera = 'odm/bin/hw/misensor_camera'
    if not (root / camera).is_file() or '/' + camera not in (root / 'odm/etc/init/misensor_camera.rc').read_text():
        raise ValueError('Missing Xiaomi camera sensor service')
    for rc, name in [('vendor/etc/init/init.vendor.wlan.rc', 'wifi_qos_daemon'),
                     ('odm/etc/init/vendor.xiaomi.hw.touchfeature-service.rc', 'toucheventcheck')]:
        if f'service {name} ' in (root / rc).read_text():
            raise ValueError(f'Review restored init entry for {name}')

    def data_flags(path):
        flags, = [l.split()[4] for l in path.read_text().splitlines()
                  if l.split()[1:3] == ['/data', 'f2fs']]
        return set(flags.split(',')) - {'formattable'}

    flags = data_flags(DEVICE / 'rootdir/etc/fstab.qcom')
    if flags != data_flags(DEVICE / 'recovery.fstab'):
        raise ValueError('Recovery and boot userdata flags differ')
    if dump:
        if flags != data_flags(dump / 'vendor/etc/fstab.qcom'):
            raise ValueError('Review new stock userdata flags')
        stock = (dump / 'odm/etc/build.prop').read_text().splitlines()
        local = (DEVICE / 'properties/odm.prop').read_text().splitlines()
        for key in ('vendor.xiaomi.trustedvm.version', 'persist.vendor.audio.mi.perception'):
            expected, = [line for line in stock if line.startswith(key + '=')]
            if expected not in local:
                raise ValueError(f'Review Global ODM change for {key}')
    if kernel:
        for part in ('system_dlkm', 'vendor_dlkm'):
            directory = kernel / 'modules' / part
            modules = (directory / 'modules.load').read_text().split()
            if not modules or len(set(modules)) != len(modules):
                raise ValueError(f'Empty or duplicate module list in {part}')
            for module in modules:
                if not (directory / module).is_file():
                    raise ValueError(f'Missing {part}/{module}')
            print(f'Checked {len(modules)} modules in {part}')
    print('Checked device XML, brightness, power hints, init entries and userdata flags')


def check_ota(boot):
    board = (DEVICE / 'BoardConfig.mk').read_text().replace('\\\n', ' ')
    def setting(name):
        value, = re.findall(rf'^{name}\s*:=\s*([^#\n]+)', board, re.M)
        return value.strip()

    partitions = setting('BOARD_QTI_DYNAMIC_PARTITIONS_PARTITION_LIST').split()
    ab = setting('AB_OTA_PARTITIONS').split()
    required = set(partitions) | {'boot', 'init_boot', 'vendor_boot', 'recovery', 'dtbo',
                                  'vbmeta', 'vbmeta_system'}
    if required - set(ab) or len(ab) != len(set(ab)):
        raise ValueError('Check A/B partition coverage and duplicate entries')
    group = int(setting('BOARD_QTI_DYNAMIC_PARTITIONS_SIZE'))
    capacity = int(setting('BOARD_SUPER_PARTITION_SIZE'))
    if not 0 < group < capacity:
        raise ValueError('Invalid dynamic partition budget')
    locations = [int(setting(f'BOARD_AVB_{part}_ROLLBACK_INDEX_LOCATION'))
                 for part in ('BOOT', 'RECOVERY', 'VBMETA_SYSTEM')]
    if len(set(locations)) != len(locations):
        raise ValueError('AVB rollback locations overlap')
    print(f'Checked {len(ab)} OS partitions, {capacity - group} bytes reserved outside the group')
    if boot:
        with boot.open('rb') as stream:
            stream.seek(-64, 2)
            footer = stream.read(64)
            if footer[:4] != b'AVBf':
                raise ValueError('Missing boot AVB footer')
            stream.seek(int.from_bytes(footer[20:28], 'big'))
            header = stream.read(256)
        if len(header) != 256 or header[:4] != b'AVB0':
            raise ValueError('Missing embedded boot vbmeta')
        stock = int.from_bytes(header[112:120], 'big')
        local = int(setting('BOARD_AVB_BOOT_ROLLBACK_INDEX'))
        if local != stock:
            print(f'::warning::Review boot rollback index before release. Stock {stock}, tree {local}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vendor', type=Path, help='path to vendor/xiaomi/piano')
    parser.add_argument('--dump', type=Path, help='Global OTA dump')
    parser.add_argument('--kernel', type=Path, help='Piano kernel prebuilt tree')
    parser.add_argument('--boot', type=Path, help='stock boot.img with AVB footer')
    args = parser.parse_args()
    check_ota(args.boot)
    vendor = args.vendor
    firmware = inventory(vendor / 'radio', 'proprietary-firmware.txt')
    radio = re.findall(r'add-radio-file-sha1-checked,radio/([^,]+),([0-9a-f]+)\)',
                       (vendor / 'Android.mk').read_text())
    if not firmware or len(radio) != len(firmware) or dict(radio) != firmware:
        raise ValueError('Android.mk radio checks differ from the firmware list')
    board = (vendor / 'BoardConfigVendor.mk').read_text().replace('\\\n', ' ')
    ab = re.findall(r'^AB_OTA_PARTITIONS\s*\+=\s*(.*)$', board, re.M)
    partitions = ' '.join(ab).split()
    if sorted(partitions) != sorted(Path(name).stem for name in firmware):
        raise ValueError('A/B partition list differs from the firmware list')
    for name, sha in firmware.items():
        verify(vendor / 'radio' / name, sha)
    root = vendor / 'proprietary'
    check_device(root, args.dump, args.kernel)
    check_peripherals(root)
    check_mixer(root)
    blobs = inventory(root, 'proprietary-files.txt')
    for name, sha in blobs.items():
        verify(root / name, sha)
    print(f'Checked {len(blobs)} blob pins and {len(firmware)} A/B firmware images')


if __name__ == '__main__':
    main()
