"""Exercise the portable seed and real restarts against a tiny local-only Git source."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[2]
BRANCH = 'master'
LEGACY = 'release/alas'
GIT = shutil.which('git')
ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0',
           GIT_ALLOW_PROTOCOL='file')


def git(cwd, *args, data=None):
    return subprocess.check_output([GIT, '-c', 'user.name=Fixture', '-c', 'user.email=offline.invalid',
                                    '-c', 'core.autocrlf=false', *args], cwd=cwd, input=data, env=ENV)


def worker(root, mode):
    sys.path.insert(0, str(SOURCE))
    from deploy.Windows.portable import ExecutionError, PortableUpdate
    settings = (root / 'config/deploy.yaml').read_text()
    assert 'AutoUpdate: true' in settings
    origin = root.parent / ('unavailable' if mode.startswith('offline') else 'origin')
    branch = settings.split('Branch: ', 1)[1].splitlines()[0]
    config = SimpleNamespace(root_filepath=root, AutoUpdate=True, Repository=origin.as_uri(),
                             GitProxy=None, GitOverCdn=False, Branch='dev' if mode == 'foreign' else branch)
    package = PortableUpdate(config)
    package.git = Path(GIT)
    if mode == 'interrupted':
        # The real FF must have advanced HEAD and updated the files before
        # interrupting the process, just before the ready marker is persisted.
        original = package.mark_update

        def mark(state):
            if state == 'ready':
                assert package.head() != package.metadata['commit']
                os._exit(17)
            original(state)
        package.mark_update = mark
    try:
        if mode == 'prepared':
            plan = package.prepare(manual=True)
            assert plan
            package.update(manual=True, prepared=plan)
        else:
            package.update(manual=mode == 'offline-manual')
    except ExecutionError as exc:
        print('refused', mode, type(exc).__name__, flush=True)
        return 2
    print('started', mode, package.head(), flush=True)
    return 0


def exercise(base):
    origin = base / 'origin'
    origin.mkdir(parents=True)
    git(origin, 'init', '-q', '--initial-branch', BRANCH)
    git(origin, 'config', 'uploadpack.allowFilter', 'true')
    git(origin, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
    tracked = ['gui.py', 'uv.lock', 'config/template.json']
    for name, value in zip([*tracked, 'tests/not-shipped'], ['old', 'lock', '{}', 'excluded']):
        file = origin / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(value)

    def commit(name):
        git(origin, 'add', '.')
        git(origin, 'commit', '-qm', name)
        return git(origin, 'rev-parse', 'HEAD').decode().strip()

    first = commit('first')
    # Old installations already reached the bridge. Only master advances from here.
    git(origin, 'branch', LEGACY, first)
    ids = git(origin, 'rev-list', '--objects', '--no-object-names', '--filter=blob:none', '-1', first)
    seed = git(origin, 'pack-objects', '--stdout', data=ids)
    sentinel = base / 'AES-alasio' / 'config' / 'profile.json'
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text('{"other":true}')
    protected = {sentinel: sentinel.read_bytes()}

    def launch(folder, mode='automatic', code=0):
        result = subprocess.run([sys.executable, '-B', __file__, str(folder), mode], env=ENV,
                                capture_output=True, timeout=35, check=False)
        assert result.returncode == code, (mode, result.stdout, result.stderr)
        assert all(p.read_bytes() == original for p, original in protected.items())
        print(folder.name, mode, 'exit', code, 'preserved', len(protected), flush=True)

    def make(name, branch=BRANCH):
        root = base / name
        tools = root / 'toolkit'
        tools.mkdir(parents=True)
        for file in tracked:
            target = root / file
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(origin / file, target)
        (tools / 'portable.pack').write_bytes(seed)
        (tools / 'portable.json').write_text(json.dumps({
            'branch': branch, 'commit': first, 'files': tracked, 'directories': ['module'],
        }))
        profile = root / 'config/trial.json'
        profile.write_text(json.dumps({'Alas': {'Emulator': {'GameServer': 'OVERSEA-Play',
                                                              'GameLanguage': 'global_cn', 'Serial': 'offline'},
                                                 'Optimization': {'CombatScreenshotInterval': 0.4}},
                                       'Daily': {'Scheduler': {'Enable': False, 'NextRun': '2026-12-12 05:00:00'}},
                                       'UnknownOption': {'Keep': 42}}))
        deploy = root / 'config/deploy.yaml'
        deploy.write_text(f'Deploy:\n  Git:\n    Branch: {branch}\n    AutoUpdate: true\n'
                          '  Webui:\n    WebuiPort: 22669\n    EnableReload: true\n')
        env = tools / 'runtime'
        env.write_text('immutable')
        for p in (profile, deploy, env, tools / 'portable.json'):
            protected[p] = p.read_bytes()
        launch(root)
        assert (root / '.git/shallow').is_file()
        assert git(root, 'ls-files', '-t', 'tests/not-shipped').startswith(b'S ')
        assert not (root / 'tests/not-shipped').exists()
        return root

    ok, edits, clash, changed, interrupted, automatic = map(
        make, ('normal', 'edited', 'collision', 'lock', 'interrupted', 'automatic'))
    legacy = make('legacy', LEGACY)
    (origin / 'gui.py').write_text('new')
    (origin / 'module').mkdir()
    (origin / 'module/added.py').write_text('added')
    second = commit('second')
    launch(legacy, 'foreign', 2)
    launch(legacy, 'offline-start')
    assert git(legacy, 'rev-parse', 'HEAD').decode().strip() == first
    launch(legacy, 'prepared')
    launch(legacy, 'restart')
    assert git(legacy, 'rev-parse', 'HEAD').decode().strip() == second
    assert git(legacy, 'rev-parse', 'refs/remotes/origin/master').decode().strip() == second
    assert (legacy / 'gui.py').read_text() == 'new'
    launch(ok, 'offline-manual', 2)
    launch(ok, 'offline-start')
    launch(ok, 'foreign', 2)
    assert git(ok, 'rev-parse', 'HEAD').decode().strip() == first
    launch(ok, 'prepared')
    launch(ok, 'restart')
    launch(automatic)
    launch(automatic, 'restart')
    assert git(automatic, 'rev-parse', 'HEAD').decode().strip() == second
    assert git(ok, 'rev-parse', 'HEAD').decode().strip() == second
    assert (ok / 'gui.py').read_text() == 'new' and (ok / 'module/added.py').read_text() == 'added'
    (edits / 'gui.py').write_text('edited')
    launch(edits, 'edited', 2)
    assert (edits / 'gui.py').read_text() == 'edited'
    (clash / 'module').mkdir(exist_ok=True)
    (clash / 'module/added.py').write_text('mine')
    launch(clash, 'collision', 2)
    assert (clash / 'module/added.py').read_text() == 'mine'
    launch(interrupted, 'interrupted', 17)
    assert (interrupted / '.git/aes-portable').read_text() == 'merging'
    assert (interrupted / 'gui.py').read_text() == 'new'
    launch(interrupted, 'restart', 2)
    (origin / 'uv.lock').write_text('new lock')
    commit('changed lock')
    launch(changed, 'changed', 2)
    launch(changed, 'restart', 2)
    for root in (edits, clash, changed):
        assert git(root, 'rev-parse', 'HEAD').decode().strip() == first
        assert (root / '.git/aes-portable').read_text() == 'ready'
    print('PASS sparse update and restart, before/after', len(protected))
    for p, original in protected.items():
        print(p.relative_to(base), hashlib.sha256(original).hexdigest(), hashlib.sha256(p.read_bytes()).hexdigest())


if __name__ == '__main__':
    directory = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 3:
        sys.exit(worker(directory, sys.argv[2]))
    exercise(directory)
