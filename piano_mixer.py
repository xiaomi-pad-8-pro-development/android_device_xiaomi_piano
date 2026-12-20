# SPDX-License-Identifier: Apache-2.0
"""Fold Xiaomi's static overlay into the one mixer file read by source PAL."""

from xml.parsers import expat


def _entries(data, unique=None):
    # Use byte offsets to preserve comments, encoding and vendor formatting.
    parser = expat.ParserCreate('UTF-8')
    entries = {}
    depth = 0
    first_path = end = key = start = None

    def opening(tag, attrs):
        nonlocal depth, first_path, key, start
        if depth == 0 and tag != 'mixer':
            raise ValueError('Expected a mixer document')
        if depth == 1:
            if tag not in ('ctl', 'path') or not attrs.get('name'):
                raise ValueError(f'Unsupported mixer entry: {tag} {attrs}')
            key = tag, attrs['name'], attrs.get('id')
            if key in entries and (unique is None or key in unique):
                raise ValueError(f'Duplicate mixer entry: {key}')
            start = parser.CurrentByteIndex
            if tag == 'path' and first_path is None:
                first_path = start
        depth += 1

    def closing(tag):
        nonlocal depth, end
        depth -= 1
        pos = parser.CurrentByteIndex
        if depth == 1:
            # Expat reports the next byte for self-closing elements.
            if data.startswith(b'</' + tag.encode(), pos):
                pos = data.index(b'>', pos) + 1
            entries[key] = start, pos
        elif depth == 0:
            end = pos

    parser.StartElementHandler = opening
    parser.EndElementHandler = closing
    parser.Parse(data, True)
    if first_path is None:
        raise ValueError('Mixer contains no routes')
    return entries, first_path, end


def merge_mixer_paths(base: str, overlay: str) -> str:
    data, source = base.encode(), overlay.encode()
    overrides, _, _ = _entries(source)
    existing, first_path, end = _entries(data, overrides)
    edits = []
    controls, routes = [], []
    for key, (left, right) in overrides.items():
        entry = source[left:right]
        if key in existing:
            edits.append((*existing[key], entry))
        elif key[0] == 'ctl':
            controls.append(entry + b'\n    ')
        else:
            routes.append(b'    ' + entry + b'\n\n')
    # Defaults must precede the routes. Nested controls stay inside their path.
    edits.extend([(first_path, first_path, b''.join(controls)), (end, end, b''.join(routes))])
    for left, right, replacement in sorted(edits, reverse=True):
        data = data[:left] + replacement + data[right:]
    _entries(data, overrides)
    return data.decode()
