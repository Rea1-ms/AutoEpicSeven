"""Build incremental packs for the sparse Windows distribution from public master."""

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .package_windows import DIRECTORIES, FILES
else:
    from package_windows import DIRECTORIES, FILES

SOURCE = 'https://github.com/Rea1-ms/AutoEpicSeven.git'
BRANCH = 'refs/heads/master'
BUCKET = 'autoepicseven-base'
PREFIX = 'pack/Rea1ms_AutoEpicSeven_master/portable/'
LIMIT = 5


def sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{40}', value):
        raise ValueError('Expected a full Git commit ID')
    return value


def git(repo, *args, data=b''):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1')
    return subprocess.check_output(['git', '-C', str(repo), *args], input=data, env=env)


def public_head(repo):
    return sha(git(repo, 'ls-remote', '--exit-code', SOURCE, BRANCH).decode().split()[0])


def fetch(cache, target):
    # Keep a separate, bare cache. Never check out or run code from the public branch.
    if not cache.exists():
        cache.mkdir(parents=True)
        git(cache, 'init', '--bare', '--quiet')
        git(cache, 'remote', 'add', 'origin', SOURCE)
        git(cache, 'config', 'remote.origin.promisor', 'true')
        git(cache, 'config', 'remote.origin.partialclonefilter', 'blob:none')
    if git(cache, 'rev-parse', '--is-bare-repository').strip() != b'true' or (
            git(cache, 'remote', 'get-url', 'origin').decode().strip() != SOURCE):
        raise RuntimeError('Unexpected Git cache')
    git(cache, 'fetch', '--quiet', '--no-tags', '--filter=blob:none', 'origin', BRANCH)
    if git(cache, 'rev-parse', 'FETCH_HEAD').decode().strip() != target:
        raise RuntimeError('Public master changed. Retry with the new commit.')


def shipped(repo, commit):
    # An old portable install only has the blobs in its own snapshot. Do not
    # assume that a file restored from an earlier revision is already available.
    raw = git(repo, 'ls-tree', '-r', '-z', commit, '--', *DIRECTORIES, *FILES)
    blobs = {}
    for entry in raw.split(b'\0'):
        if entry:
            info, path = entry.split(b'\t', 1)
            mode, kind, oid = info.split()
            if kind != b'blob' or mode not in (b'100644', b'100755'):
                raise ValueError(f'Unexpected runtime entry: {path!r}')
            blobs[path.decode()] = oid
    return blobs


def ids(values):
    return b''.join(oid + b'\n' for oid in sorted(values))


def build_pack(repo, output, base, target, current):
    previous = shipped(repo, base)
    changed = set(current.values()) - set(previous.values())
    # Include the target's complete tree, even for paths outside the sparse
    # checkout. Commit ancestry is needed for the client's fast-forward check.
    objects = set(git(repo, 'rev-list', '--objects', '--no-object-names',
                      '--filter=blob:none', '-1', target).splitlines())
    # A shallow install has no side-branch parents of its base merge. Include
    # commit objects across those boundaries without their historical blobs.
    objects.update(git(repo, 'rev-list', target).splitlines())
    if changed:
        check = git(repo, 'cat-file', '--batch-check=%(objectname) %(objecttype)', data=ids(changed))
        missing = [line.split()[0] for line in check.splitlines() if line.endswith(b' missing')]
        if missing:
            git(repo, '-c', 'fetch.negotiationAlgorithm=noop', 'fetch', '--quiet',
                '--no-tags', '--no-write-fetch-head', '--no-filter', '--stdin', 'origin', data=ids(missing))
    work = output.parent / 'objects' / base
    work.mkdir(parents=True, exist_ok=True)
    # Let Git create the index and verify the pair before exposing a ZIP.
    digest = sha(git(repo, 'pack-objects', '--quiet', '--threads=1',
                     str(work / 'pack'), data=ids(objects | changed)).decode().strip())
    stem = work / f'pack-{digest}'
    git(repo, 'verify-pack', str(stem.with_suffix('.idx')))
    dest = output / target / f'{base}.zip'
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, 'x') as archive:
        for suffix in ('.pack', '.idx'):
            archive.writestr(f'pack-{target}{suffix}', stem.with_suffix(suffix).read_bytes())
    print(f'{base[:12]} -> {target[:12]}: {len(changed)} blobs, {dest.stat().st_size:,} bytes')
    return dest


def build(repo, output, target, previous=None, *, preview=False):
    sha(target)
    current = shipped(repo, target)
    if not preview and not {'deploy/Windows/portable.py', *FILES} <= current.keys():
        raise RuntimeError('Public master does not yet contain the portable distribution')
    history = git(repo, 'rev-list', '--first-parent', target).decode().splitlines()
    if previous and sha(previous) not in history:
        raise RuntimeError('Refusing to roll back or replace a published history')
    bases = []
    for commit in history[1:LIMIT + 1]:
        if not preview and not git(repo, 'ls-tree', commit, '--', 'deploy/Windows/portable.py'):
            break
        bases.append(commit)
    if previous and previous != target and previous not in bases:
        bases.append(previous)
    output.mkdir(parents=True, exist_ok=False)
    paths = [build_pack(repo, output, base, target, current) for base in bases]
    latest = output / 'latest.json'
    with latest.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump({'commit': target, 'time': datetime.now(timezone.utc).isoformat(), 'bases': bases}, stream)
    return paths, latest


class Storage:
    def __init__(self):
        import alibabacloud_oss_v2 as oss

        key, secret = (sys.stdin.readline().strip() for _ in range(2))
        if not key or not secret:
            raise RuntimeError('Missing OSS publishing credentials')
        config = oss.config.load_default()
        config.region = 'cn-hangzhou'
        config.credentials_provider = oss.credentials.StaticCredentialsProvider(key, secret)
        self.oss = oss
        self.client = oss.Client(config)

    def latest(self):
        request = self.oss.GetObjectRequest(bucket=BUCKET, key=PREFIX + 'latest.json')
        try:
            response = self.client.get_object(request)
        except self.oss.exceptions.OperationError as exc:
            error = exc.unwrap()
            if (isinstance(error, self.oss.exceptions.ServiceError)
                    and error.status_code == 404 and error.code == 'NoSuchKey'):
                return None
            raise
        with response.body as stream:
            return sha(json.loads(stream.read())['commit'])

    def put(self, key, path):
        manifest = key == 'latest.json'
        with path.open('rb') as stream:
            checksum = hashlib.md5(usedforsecurity=False)
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                checksum.update(chunk)
            stream.seek(0)
            self.client.put_object(self.oss.PutObjectRequest(
                bucket=BUCKET, key=PREFIX + key, body=stream,
                content_md5=base64.b64encode(checksum.digest()).decode(),
                content_type='application/json' if manifest else 'application/zip',
                cache_control='no-cache' if manifest else 'public, max-age=31536000',
            ))
        info = self.client.head_object(self.oss.HeadObjectRequest(bucket=BUCKET, key=PREFIX + key))
        if info.content_length != path.stat().st_size or info.etag.strip('"').lower() != checksum.hexdigest():
            raise RuntimeError(f'Uploaded object failed verification: {key}')


def publish(repo, storage, previous, paths, latest):
    target = sha(json.loads(latest.read_bytes())['commit'])
    for path in paths:
        storage.put(path.relative_to(latest.parent).as_posix(), path)
    if public_head(repo) != target or storage.latest() != previous:
        raise RuntimeError('Source or published version changed. Refusing to switch the manifest.')
    storage.put('latest.json', latest)
    if storage.latest() != target:
        raise RuntimeError('Published version did not match the requested target')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    storage = Storage() if args.publish else None
    previous = storage.latest() if storage else None
    target = public_head(Path.cwd())
    print(f'Public master: {target}')
    if target == previous:
        print('Already published')
        return
    cache = args.cache.resolve()
    fetch(cache, target)
    if storage and not git(cache, 'ls-tree', target, '--', 'deploy/Windows/portable.py'):
        if previous:
            raise RuntimeError('Portable updater is missing from the new release')
        print('Waiting for the first portable master commit')
        return
    packs, latest = build(cache, args.output.resolve(), target, previous, preview=not storage)
    if storage:
        publish(cache, storage, previous, packs, latest)
        print(f'Published {len(packs)} packs and switched the manifest')
    else:
        print(f'Preview only: {len(packs)} packs, no upload')


if __name__ == '__main__':
    main()
