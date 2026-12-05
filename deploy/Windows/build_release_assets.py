"""Install the desktop build's frontend into the portable Alasio package."""

import json
import shutil
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path

import trio
from alasio.backend.app.frontend import (
    FRONTEND_FOLDER,
    INDEX_HTML,
    MANIFEST_FILE,
    FrontendSite,
)
from alasio.deploy_dev.pack.encode_manifest import PackEncodeManifest
from alasio.ext import env


async def install_frontend(source: Path, site_packages: Path):
    destination = site_packages / FRONTEND_FOLDER
    source_files = sorted(path.relative_to(source) for path in source.rglob('*') if path.is_file())
    existing_files = {path.relative_to(destination) for path in destination.rglob('*') if path.is_file()}
    unexpected = existing_files.difference(source_files)
    if unexpected:
        raise ValueError(f'Portable runtime already contains an unrelated frontend file: {min(unexpected)}')

    shutil.copytree(source, destination, dirs_exist_ok=True)
    manifest = PackEncodeManifest()
    for relative in source_files:
        manifest.add_file(f'{FRONTEND_FOLDER}/{relative.as_posix()}', (destination / relative).read_bytes())
    (site_packages / MANIFEST_FILE).write_bytes(b''.join(manifest.iter_manifest_data()))

    site = FrontendSite(str(site_packages), MANIFEST_FILE)
    script = next(path.as_posix() for path in source_files if path.parts[0] == '_app' and path.suffix == '.js')
    for url, relative in [('/', INDEX_HTML), (f'/{script}', script)]:
        response = await site.get_response(url, {'method': 'GET', 'headers': []})
        if response.status_code != 200 or response.body != (source / relative).read_bytes():
            raise ValueError(f'Bundled backend failed to serve frontend resource: {url}')


if __name__ == '__main__':
    frontend, expected_commit = sys.argv[1:]
    site_packages = Path(sysconfig.get_path('purelib')).resolve()
    if Path(env.ALASIO_ROOT).resolve() != site_packages:
        raise ValueError('Alasio must be installed inside the portable runtime')
    origin = json.loads(distribution('alasio').read_text('direct_url.json') or '{}')
    if origin.get('vcs_info', {}).get('commit_id') != expected_commit:
        raise ValueError('The locked Alasio package and the frontend must come from the same commit')
    trio.run(install_frontend, Path(frontend), site_packages)
