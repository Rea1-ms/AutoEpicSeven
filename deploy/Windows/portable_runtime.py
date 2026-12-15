"""Copy runtime dependencies without local console launchers or test data."""

import json
import re
import shutil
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


def validate_runtime(root: Path):
    for name in POLICY['required']:
        item = root / name
        if not item.is_file() or item.stat().st_size < 16:
            raise ValueError(f'Missing or truncated runtime file: {name}')
    for item in root.rglob('*'):
        name = item.relative_to(root).as_posix()
        if EXCLUDED.search(name):
            raise ValueError(f'Unexpected runtime member: {name}')


if __name__ == '__main__':
    if sys.argv[1] == '--validate':
        validate_runtime(Path(sys.argv[2]))
    else:
        copy_runtime(*map(Path, sys.argv[1:]))
