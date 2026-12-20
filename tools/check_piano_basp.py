#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile the kernel BASP validator on the host and replay decoded Piano tables."""

import argparse
import json
import struct
import subprocess
import tempfile
from pathlib import Path


def pack(table):
    jeita, wire = table['jeita-term-para'], table['wire']
    modes = ('FFC', 'normal')
    words = [0, 0, 0] + [len(group[m]) for group in (jeita, wire) for m in modes] + [0, 0]
    for mode in modes:
        for entry in jeita[mode]:
            words.extend(entry[k] for k in ('idx', 'temp-min', 'temp-max', 'vterm', 'iterm'))
    for mode in modes:
        for entry in wire[mode]:
            words.extend((1, int(mode == 'FFC')))
            words.extend(entry['temp'][k] for k in ('idx', 'min', 'max'))
            words.append(len(entry['step']))
            for step in entry['step']:
                words.extend(step[k] for k in ('mV', 'mA_h', 'mA_l'))
    words[0] = len(words) * 4
    data = bytearray(struct.pack(f'<{len(words)}i', *words))
    struct.pack_into('<I', data, 4, sum(data))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('config', type=Path, help='decoded BAA_config_piano.json')
    args = parser.parse_args()
    mca = args.kernel / 'drivers/power/supply/mca'
    header = (mca / 'include/mca/smartchg/smart_chg_class.h').read_text()
    driver = (mca / 'mca_smart_charge/mca_smart_charge.c').read_text()
    config = json.loads(args.config.read_text())['BasedOnCC-VolDown']['vendor_id_2']
    source = '''
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
#include <string.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint8_t u8;
'''
    source += header[header.index('struct smart_batt_spec_curve {'):header.index('enum mca_smartchg_if_chg_type')]
    source += driver[driver.index('static int smart_charge_validate_basp('):driver.index('static void smart_charge_handle_mmap_data(')]
    source += '''
int main(void) {
    _Alignas(8) char data[4096];
    size_t size = fread(data, 1, sizeof(data), stdin);
    return smart_charge_validate_basp(data, size) == 0 ? 0 : 1;
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / 'validate'
        subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                       input=source.encode(), check=True)
        for name in ('CN-battery', 'GL-battery'):
            tables = config[name]['cyclecount']
            if len(tables) != 4:
                raise ValueError(f'Review cycle buckets for {name}')
            for table in tables:
                data = pack(table)
                index = table['cyclecount_index']
                if name == 'CN-battery' and index == 2 and struct.unpack_from('<II', data) != (496, 12642):
                    raise ValueError('Stock reference table changed')
                subprocess.run([exe], input=data, check=True)
                bad = data.copy()
                bad[-1] ^= 1
                invalid_count = data.copy()
                struct.pack_into('<I', invalid_count, 12, 0xffffffff)
                struct.pack_into('<I', invalid_count, 4, 0)
                struct.pack_into('<I', invalid_count, 4, sum(invalid_count))
                for invalid in (data[:-1], bad, invalid_count):
                    if subprocess.run([exe], input=invalid).returncode != 1:
                        raise ValueError(f'Invalid table test failed for {name} {index}')
                print(name, index, len(data), struct.unpack_from('<I', data, 4)[0])


if __name__ == '__main__':
    main()
