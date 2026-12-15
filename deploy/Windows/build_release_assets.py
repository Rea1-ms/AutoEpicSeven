"""Install with the locked build tools, verify with the selected runtime."""

import hashlib
import json
import re
import shutil
import site
import sys
import sysconfig
from importlib.metadata import distribution
from importlib.util import find_spec
from pathlib import Path


def local_packages(expected_commit: str, stage: str) -> Path:
    root = Path(sys.executable).resolve().parent
    packages = Path(sysconfig.get_path('purelib')).resolve(strict=True)
    if stage != 'both':
        if not (sys.flags.isolated and sys.flags.no_site and packages == root / 'Lib/site-packages'):
            raise ValueError('Use the isolated portable interpreter without site startup')
        sys.path[:] = [p for p in sys.path if p and Path(p).resolve().is_relative_to(root)]
        sys.path.append(str(packages))
        # The optional accelerator explicitly probes site.getusersitepackages()
        # even under -I. Keep that lookup inside this process's toolkit.
        site.USER_BASE, site.USER_SITE = str(root), str(packages)

    dist = distribution('alasio')
    origin = json.loads(dist.read_text('direct_url.json') or '{}')
    if (Path(dist.locate_file('')).resolve() != packages
            or origin.get('vcs_info', {}).get('commit_id') != expected_commit):
        raise ValueError('The locked Alasio package and the frontend must come from the same commit')
    from alasio.ext import env

    if Path(env.ALASIO_ROOT).resolve() != packages:
        raise ValueError('Alasio must be installed inside the portable runtime')
    if stage == 'verify' and find_spec('alasio.deploy_dev') is not None:
        raise ValueError('Build tools remained in the selected runtime')
    return packages


def files(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file())


def install_frontend(source: Path, site_packages: Path):
    from alasio.backend.app.frontend import FRONTEND_FOLDER, MANIFEST_FILE
    from alasio.deploy_dev.pack.encode_manifest import PackEncodeManifest

    destination = site_packages / FRONTEND_FOLDER
    source_files = files(source)
    unexpected = set(files(destination)).difference(source_files)
    if unexpected:
        raise ValueError(f'Portable runtime already contains an unrelated frontend file: {min(unexpected)}')

    shutil.copytree(source, destination, dirs_exist_ok=True)
    manifest = PackEncodeManifest()
    for relative in source_files:
        manifest.add_file(f'{FRONTEND_FOLDER}/{relative}', (destination / relative).read_bytes())
    (site_packages / MANIFEST_FILE).write_bytes(b''.join(manifest.iter_manifest_data()))


async def verify_frontend(source: Path, site_packages: Path):
    from alasio.backend.app.frontend import FRONTEND_FOLDER, INDEX_HTML, MANIFEST_FILE, FrontendSite
    from alasio.deploy.pack.decode_manifest import PackDecodeManifest

    destination = site_packages / FRONTEND_FOLDER
    manifest = PackDecodeManifest((site_packages / MANIFEST_FILE).read_bytes())
    manifest.validate()
    if manifest.manifest_version != 0:
        raise ValueError('Unexpected frontend manifest version')
    expected = files(source)
    if files(destination) != expected or set(manifest.files) != {f'{FRONTEND_FOLDER}/{p}' for p in expected}:
        raise ValueError('Frontend manifest, runtime and source paths differ')
    # FrontendSite warns and serves mismatching files. Require exact bytes
    # and check every record before exercising the two backend responses.
    for relative in expected:
        body = (source / relative).read_bytes()
        record = manifest.files[f'{FRONTEND_FOLDER}/{relative}']
        if (record.size != len(body) or record.sha1 != hashlib.sha1(body).digest()
                or (destination / relative).read_bytes() != body):
            raise ValueError(f'Frontend content differs: {relative}')

    html = (source / INDEX_HTML).read_text(encoding='utf-8')
    scripts = re.findall(r'''(?:href=|src=|import\()\s*["'](?:\./|/)?(_app/[^"'?#\s]+\.js)["']''', html)
    if not scripts or any(script not in expected for script in scripts):
        raise ValueError('Missing referenced frontend script')
    site = FrontendSite(str(site_packages), MANIFEST_FILE)
    script = scripts[0]
    for url, relative in [('/', INDEX_HTML), (f'/{script}', script)]:
        response = await site.get_response(url, {'method': 'GET', 'headers': []})
        if response.status_code != 200 or response.body != (source / relative).read_bytes():
            raise ValueError(f'Bundled backend failed to serve frontend resource: {url}')
        print(f'Frontend {url} 200 {len(response.body)} bytes sha256={hashlib.sha256(response.body).hexdigest()}')


if __name__ == '__main__':
    frontend, commit, *args = sys.argv[1:]
    if args not in ([], ['install'], ['verify']):
        raise ValueError('Expected install or verify')
    mode = args[0] if args else 'both'  # Unfiltered internal releases use the original two arguments.
    packages = local_packages(commit, mode)
    if mode != 'verify':
        install_frontend(Path(frontend), packages)
    if mode != 'install':
        import trio

        trio.run(verify_frontend, Path(frontend), packages)
