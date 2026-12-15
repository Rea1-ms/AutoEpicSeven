"""Copy runtime dependencies without local console launchers or test data."""

import json
import re
import shutil
import struct
import sys
from pathlib import Path

POLICY = json.loads(Path(__file__).with_name('alasio-runtime-policy.json').read_text(encoding='utf-8'))
EXCLUDED = re.compile('|'.join(POLICY['exclude']), re.IGNORECASE)


def copy_runtime(source: Path, destination: Path):
    source = source.resolve(strict=True)
    if destination.exists() or source in destination.resolve().parents:
        raise ValueError('Expected a separate, new runtime destination')

    def exclude(directory, names):
        relative = Path(directory).relative_to(source)
        # Match toolkit-relative paths, not arbitrary substrings. Runtime
        # modules import trio.testing and the venv script templates are data.
        return {name for name in names if EXCLUDED.search((relative / name).as_posix())}

    shutil.copytree(source, destination, ignore=exclude)


def valid_windows_header(item: Path, size: int, relative: str) -> bool:
    """Mirror Test-AlasioWindowsHeader without loading any bundled code."""
    limits = POLICY['windows_binary']
    if size < limits['minimum_size']:
        return False
    with item.open('rb') as stream:
        dos = stream.read(64)
        if len(dos) != 64 or dos[:2] != b'MZ':
            return False
        offset = struct.unpack_from('<I', dos, 60)[0]
        if not 64 <= offset <= min(limits['max_pe_offset'], size - 26):
            return False
        stream.seek(offset)
        pe = stream.read(26)
    if len(pe) != 26 or pe[:4] != b'PE\x00\x00':
        return False
    machine, sections, optional, magic = struct.unpack_from('<HH12xH2xH', pe, 4)
    # The Android bridge may be x86 even on an x64 host. Require a matching
    # optional header and enough space for the declared section table.
    return (1 <= sections <= 96 and offset + 24 + optional + sections * 40 <= size
            and ((machine == 0x8664 and magic == 0x20b and optional >= 112)
                 or (relative in limits['allow_x86'] and machine == 0x14c and magic == 0x10b and optional >= 96)))


def validate_runtime(root: Path):
    for name in POLICY['required'] + POLICY['windows_binary']['required']:
        item = root / name
        if not item.is_file() or item.stat().st_size < POLICY['minimum_size']:
            raise ValueError(f'Missing or truncated runtime file: {name}')
        if item.suffix.lower() in {'.exe', '.dll'} and not valid_windows_header(item, item.stat().st_size, name):
            raise ValueError(f'Invalid Windows binary: {name}')
    for item in root.rglob('*'):
        name = item.relative_to(root).as_posix()
        if EXCLUDED.search(name):
            raise ValueError(f'Unexpected runtime member: {name}')


if __name__ == '__main__':
    if sys.argv[1] == '--validate':
        validate_runtime(Path(sys.argv[2]))
    else:
        copy_runtime(*map(Path, sys.argv[1:]))
