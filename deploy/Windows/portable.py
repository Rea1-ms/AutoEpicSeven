"""Update only the shipped backend, in a repository owned by the unpacking user."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from deploy.Windows.config import ExecutionError
from deploy.Windows.logger import logger


class PortableUpdate:
    def __init__(self, config):
        self.config = config
        self.root = Path(config.root_filepath).resolve()
        self.tools = self.root / 'toolkit'
        self.metadata = json.loads((self.tools / 'portable.json').read_text(encoding='utf-8'))
        self.git = self.tools / 'Git/cmd/git.exe'
        self.repo = self.root / '.git'
        self.branch = config.Branch
        self.remote_ref = f'refs/remotes/origin/{self.branch}'

    def run(self, *args, data=None, offline=False, timeout=90):
        # Never inherit a parent checkout, its index, or a developer's Git configuration.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0', GIT_CEILING_DIRECTORIES=str(self.root.parent))
        if offline:
            env['GIT_NO_LAZY_FETCH'] = '1'
        command = [str(self.git), '-c', 'credential.helper=', '-c', 'http.lowSpeedLimit=1',
                   '-c', 'http.lowSpeedTime=10']
        if self.config.GitProxy:
            env['HTTPS_PROXY'] = self.config.GitProxy
        result = subprocess.run([*command, *args], cwd=self.root, env=env, input=data, capture_output=True,
                                timeout=timeout, check=False)
        if result.returncode:
            raise ExecutionError(f'Git {args[0]} failed ({result.returncode}): '
                                 f'{result.stderr.decode("utf-8", "replace").strip()[-600:]}')
        return result.stdout

    def head(self):
        return self.run('rev-parse', '--verify', 'HEAD', offline=True).decode().strip()

    def initialize(self):
        marker = self.repo / 'aes-portable'
        if self.repo.exists():
            if not marker.is_file() or self.repo.resolve() != self.repo:
                raise ExecutionError('Refusing to update an unrelated checkout')
            if marker.read_text().strip() == 'ready':
                return
        else:
            self.repo.mkdir()
            marker.write_text('initializing')
        logger.info('Preparing the local update repository from the bundled files')
        commit = self.metadata['commit']
        self.run('init', '--quiet', '--initial-branch', self.metadata['branch'])
        self.run('config', 'core.autocrlf', 'false')
        self.run('config', 'core.filemode', 'false')
        self.run('config', 'remote.origin.url', self.config.Repository)
        self.run('config', 'remote.origin.promisor', 'true')
        self.run('config', 'remote.origin.partialclonefilter', 'blob:none')
        self.run('index-pack', '--stdin', '--promisor', data=(self.tools / 'portable.pack').read_bytes())
        (self.repo / 'shallow').write_bytes((commit + '\n').encode('ascii'))

        # Seed the index from the real commit. Build the blobs from the files already
        # in the ZIP instead of shipping a second copy or downloading replay fixtures.
        directories = self.metadata['directories']
        paths = self.metadata['files']
        patterns = ['/' + d + '/' for d in directories] + ['/' + f for f in paths]
        (self.repo / 'info/sparse-checkout').write_bytes(('\n'.join(patterns) + '\n').encode())
        self.run('config', 'core.sparseCheckout', 'true')
        names = self.run('ls-tree', '-r', '-z', '--name-only', commit, '--', *directories, *paths, offline=True)
        shipped = [n for n in names.split(b'\0') if n]
        self.run('hash-object', '-w', '--stdin-paths', data=b'\n'.join(shipped) + b'\n', offline=True)
        self.run('read-tree', '--reset', commit, offline=True)
        self.run('update-ref', 'HEAD', commit, offline=True)
        self.run('sparse-checkout', 'reapply', '--no-cone', offline=True)
        self.run('update-ref', self.remote_ref, commit, offline=True)
        marker.write_text('ready')

    def target(self):
        if self.metadata['branch'] == 'release/alas' and self.branch != self.metadata['branch']:
            raise ExecutionError('This ALAS distribution only accepts updates from release/alas')
        self.run('check-ref-format', '--branch', self.branch)
        logger.info(f'Checking branch {self.branch} for updates')
        self.run('config', 'remote.origin.url', self.config.Repository)
        current = self.head()
        if self.config.GitOverCdn and self.branch == 'master':
            client = self.config.goc_client
            client.current_commit = current
            target = client.latest_commit
            if target == current:
                return current
            if target and client.download_pack():
                try:
                    self.run('index-pack', '--verify', client.filepath(f'objects/pack/pack-{target}.pack'),
                             offline=True)
                    self.run('merge-base', '--is-ancestor', current, target, offline=True)
                    self.run('update-ref', self.remote_ref, target, offline=True)
                    return target
                except ExecutionError:
                    logger.warning('Unusable CDN pack, fetching the branch instead')
        self.run('fetch', '--no-tags', '--no-recurse-submodules', '--filter=blob:none',
                 'origin', f'refs/heads/{self.branch}:{self.remote_ref}', timeout=45)
        return self.run('rev-parse', '--verify', self.remote_ref).decode().strip()

    def install_dependencies(self, target):
        # The portable runtime is built from uv.lock, not the legacy requirements.txt.
        if not self.config.InstallDependencies:
            return
        if self.run('rev-parse', 'HEAD:uv.lock') == self.run('rev-parse', f'{target}:uv.lock'):
            return
        project = Path(tempfile.mkdtemp(dir=self.repo, prefix='dependencies-'))
        for name in ('pyproject.toml', 'uv.lock'):
            (project / name).write_bytes(self.run('show', f'{target}:{name}'))
        uv = str(self.tools / 'uv.exe')
        requirements = subprocess.check_output(
            [uv, 'export', '--frozen', '--offline', '--no-dev', '--no-emit-project', '--no-header', '--no-annotate'],
            cwd=project, timeout=60)
        subprocess.run([uv, 'pip', 'install', '--python', str(self.tools / 'python.exe'),
                        '--require-hashes', '--link-mode', 'copy', '-r', '-'],
                       cwd=project, input=requirements, check=True, timeout=600)

    def update(self, manual=False):
        self.initialize()
        if not manual and not self.config.AutoUpdate:
            return
        target = self.target()
        current = self.head()
        if current == target:
            logger.info(f'Up to date: {current[:12]}')
            return
        # Never downgrade a test build, overwrite edited files, or treat a newly
        # downloaded tracking ref as proof that the installed version changed.
        self.run('merge-base', '--is-ancestor', current, target)
        self.run('diff', '--quiet', 'HEAD', '--')
        # A sparse merge can replace an untracked file when a path first
        # enters the index. Check additions explicitly, including rename targets.
        added = self.run('diff', '--name-only', '-z', '--no-renames', '--diff-filter=A',
                         current, target, '--')
        for name in added.decode('utf-8').split('\0'):
            if name and os.path.lexists(self.root / name):
                raise ExecutionError(f'Local file blocks update: {name}')
        self.install_dependencies(target)
        # Diffstat can fetch excluded replay blobs even after HEAD has moved.
        self.run('merge', '--ff-only', '--no-stat', '--no-overwrite-ignore', '--no-edit', target)
        if self.head() != target:
            raise ExecutionError('Update did not reach the requested commit')
        logger.info(f'Updated {current[:12]} -> {target[:12]}')
