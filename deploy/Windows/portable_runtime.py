"""Copy runtime dependencies without local console launchers or test data."""

import shutil
import sys
from pathlib import Path


def copy_runtime(source: Path, destination: Path):
    source = source.resolve(strict=True)
    if destination.exists() or source in destination.resolve().parents:
        raise ValueError('Expected a separate, new runtime destination')

    def exclude(directory, names):
        relative = Path(directory).relative_to(source)
        ignored = set()
        for name in names:
            part = name.casefold()
            if not relative.parts and part == 'scripts':
                # Generated console launchers contain absolute interpreter paths.
                # The portable build uses python.exe and uv.exe at its root.
                ignored.add(name)
            elif (part == '__pycache__' or part.endswith(('.pyc', '.pyo'))
                  or (part in {'test', 'tests', 'idle_test'} and (Path(directory) / name).is_dir())):
                ignored.add(name)
        return ignored

    shutil.copytree(source, destination, ignore=exclude)


if __name__ == '__main__':
    copy_runtime(*map(Path, sys.argv[1:]))
