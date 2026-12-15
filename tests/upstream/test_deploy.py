"""Deployment error handling with all file operations and requests mocked."""

import asyncio
import importlib
import json
import mimetypes
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, call, patch

import requests

from deploy import publish_goc
from deploy.git_over_cdn.client import GitOverCdnClient
from deploy.Windows.config import ExecutionError
from deploy.Windows.git import GitConfigParser, GitManager
from deploy.Windows.portable import PortableUpdate
from module.webui.patch import patch_mimetype


class PortableUpdateTests(unittest.TestCase):
    def package(self):
        package = object.__new__(PortableUpdate)
        package.config = SimpleNamespace(AutoUpdate=True)
        package.initialize = Mock()
        package.head = Mock(return_value='1' * 40)
        package.target = Mock(return_value='2' * 40)
        package.run = Mock(return_value=b'')
        package.mark_update = Mock()
        return package

    def test_source_and_portable_use_separate_pack_paths(self):
        manager = object.__new__(GitManager)
        manager.__dict__.update(root_filepath='C:/example', git='git')
        with patch.object(GitManager, 'is_portable', new_callable=PropertyMock) as portable:
            portable.return_value = False
            source = manager.goc_client.url
            portable.return_value = True
            self.assertEqual(manager.goc_client.url, source + '/portable')
            self.assertEqual(manager.goc_client.url + '/',
                             f'https://{publish_goc.BUCKET}.oss-cn-hangzhou.aliyuncs.com/{publish_goc.PREFIX}')

    def test_manifest_follows_verified_packs_only(self):
        target = '2' * 40
        previous = '1' * 40
        paths = [Path('packs') / target / f'{previous}.zip']
        latest = Path('packs/latest.json')
        store = Mock()
        store.latest.side_effect = [previous, target]
        with patch.object(Path, 'read_bytes', return_value=json.dumps({'commit': target}).encode()), \
                patch.object(publish_goc, 'public_head', return_value=target):
            publish_goc.publish(Path('.'), store, previous, paths, latest)
        self.assertEqual(store.method_calls, [
            call.put(f'{target}/{previous}.zip', paths[0]), call.latest(),
            call.put('latest.json', latest), call.latest(),
        ])

    def test_failed_or_stale_packs_cannot_switch_manifest(self):
        target = '2' * 40
        previous = '1' * 40
        path = Path('packs') / target / f'{previous}.zip'
        latest = Path('packs/latest.json')
        for error, head, published in [(RuntimeError(), target, previous), (None, '3' * 40, previous),
                                       (None, target, '4' * 40)]:
            store = Mock()
            store.put.side_effect = error
            store.latest.return_value = published
            with patch.object(Path, 'read_bytes', return_value=json.dumps({'commit': target}).encode()), \
                    patch.object(publish_goc, 'public_head', return_value=head), self.assertRaises(RuntimeError):
                publish_goc.publish(Path('.'), store, previous, [path], latest)
            store.put.assert_called_once_with(f'{target}/{previous}.zip', path)

    def test_disabled_does_not_fetch(self):
        package = self.package()
        package.config.AutoUpdate = False
        package.update()
        package.initialize.assert_called_once_with()
        package.target.assert_not_called()

    def test_rejected_or_incomplete_update_is_not_success(self):
        package = self.package()
        package.run.side_effect = ExecutionError('not a descendant')
        with self.assertRaises(ExecutionError):
            package.update()
        package.mark_update.assert_not_called()
        package.run.side_effect = None
        package.root = Path('portable-test')
        package.run.return_value = b'module/local.py\0'
        with patch('deploy.Windows.portable.os.path.lexists', return_value=True), \
                self.assertRaisesRegex(ExecutionError, 'Local file blocks update'):
            package.update()
        package.mark_update.assert_not_called()
        package.run.return_value = b''
        with self.assertRaisesRegex(ExecutionError, 'requested commit'):
            package.update()
        package.mark_update.assert_called_once_with('merging')
        package.run.assert_called_with('merge', '--ff-only', '--no-stat', '--no-overwrite-ignore', '--no-edit', '2' * 40)

    def test_changed_runtime_never_installs_or_merges(self):
        for enabled in (False, True):
            package = self.package()
            package.config.InstallDependencies = enabled
            package.run.side_effect = lambda *args: args[1].encode() if args[0] == 'rev-parse' else b''
            with patch('deploy.Windows.portable.subprocess.run') as install, \
                    self.assertRaisesRegex(ExecutionError, 'Runtime changed'):
                package.update()
            install.assert_not_called()
            package.mark_update.assert_not_called()
            self.assertNotIn('merge', [item.args[0] for item in package.run.call_args_list])

    def test_preflight_blocks_task_stop_before_a_runtime_change(self):
        from module.webui.updater import Updater

        package = self.package()
        package.run.side_effect = lambda *args: args[1].encode() if args[0] == 'rev-parse' else b''
        updater = object.__new__(Updater)
        updater.state = 1
        updater.event = Mock()
        with patch.object(Updater, 'is_portable', new_callable=PropertyMock, return_value=True), \
                patch('deploy.Windows.portable.PortableUpdate', return_value=package), \
                patch('module.webui.updater.ProcessManager.running_instances') as instances:
            self.assertFalse(updater.run_update())
            self.assertEqual(updater.state, 'replace package')
            instances.assert_not_called()
            updater.event.set.assert_not_called()
            package.mark_update.assert_not_called()
            self.assertEqual(updater._check_update(), 'replace package')

    def test_prepared_update_never_follows_a_new_target_after_task_stop(self):
        package = self.package()
        plan = package.prepare(manual=True)
        package.target.return_value = '3' * 40
        package.head.side_effect = ['1' * 40, '2' * 40]
        package.update(manual=True, prepared=plan)
        package.target.assert_called_once_with()
        package.run.assert_called_with('merge', '--ff-only', '--no-stat', '--no-overwrite-ignore', '--no-edit',
                                       '2' * 40)
        self.assertEqual(package.mark_update.call_args_list, [call('merging'), call('ready')])

    def test_missing_git_does_not_use_system_git(self):
        package = self.package()
        package.config.GitProxy = None
        package.root = Path('portable-test').absolute()
        package.git = package.root / 'toolkit/Git/cmd/git.exe'
        with patch('deploy.Windows.portable.subprocess.run', side_effect=FileNotFoundError) as process, \
                self.assertRaises(FileNotFoundError):
            PortableUpdate.run(package, 'status')
        self.assertEqual(process.call_count, 1)
        self.assertEqual(process.call_args.args[0][0], str(package.git))


class AdbReplacementTests(unittest.TestCase):
    def manager(self):
        # Importing the Windows deploy module installs an event-loop policy;
        # restore it so test order cannot affect other modules.
        policy = asyncio.get_event_loop_policy()
        try:
            module = importlib.import_module('deploy.Windows.emulator')
        finally:
            asyncio.set_event_loop_policy(policy)
        manager = object.__new__(module.EmulatorManager)
        manager.adb = 'replacement.exe'
        manager.iter_adb_to_replace = Mock(return_value=iter(['one.exe', 'two.exe']))
        manager.adb_path_to_backup = Mock(side_effect=lambda path, **_: path + '.bak')
        manager.adb_kill = Mock()
        return manager

    def test_locked_binary_does_not_prevent_next_replacement(self):
        manager = self.manager()
        with patch('deploy.Windows.emulator.shutil.move', side_effect=[PermissionError('locked'), None]) as move, \
                patch('deploy.Windows.emulator.shutil.copy') as copy:
            manager.adb_replace()
        self.assertEqual(move.call_count, 2)
        copy.assert_called_once_with('replacement.exe', 'two.exe')

    def test_failed_copy_restores_original_then_continues(self):
        manager = self.manager()
        with patch('deploy.Windows.emulator.shutil.move'), \
                patch('deploy.Windows.emulator.shutil.copy', side_effect=[OSError('copy failed'), None, None]) as copy:
            manager.adb_replace()
        self.assertEqual(copy.call_args_list, [call('replacement.exe', 'one.exe'),
                                              call('one.exe.bak', 'one.exe'),
                                              call('replacement.exe', 'two.exe')])

    def test_failed_restore_keeps_backup_and_continues(self):
        manager = self.manager()
        with patch('deploy.Windows.emulator.shutil.move') as move, \
                patch('deploy.Windows.emulator.shutil.copy',
                      side_effect=[PermissionError('copy failed'), PermissionError('restore failed'), None]) as copy, \
                patch('deploy.Windows.emulator.os.remove', side_effect=AssertionError('No deletion allowed')):
            manager.adb_replace()
        self.assertEqual(move.call_args_list, [call('one.exe', 'one.exe.bak'), call('two.exe', 'two.exe.bak')])
        self.assertEqual(copy.call_args_list[-1], call('replacement.exe', 'two.exe'))


class GitInitializationTests(unittest.TestCase):
    def initialize(self, current, stale=None, first_init_succeeds=True):
        manager = object.__new__(GitManager)
        manager.git = 'git'
        manager.git_config = GitConfigParser()
        manager.git_config.read_dict(stale or {})
        manager.execute = Mock(side_effect=lambda *_args, **_kwargs: True)
        if not first_init_succeeds:
            manager.execute.side_effect = [False] + [True] * 20
        manager.remove = Mock()
        # No real repository/config is read or changed. The parser intentionally
        # starts cached, and read_dict merges like ConfigParser.read does: stale
        # sections survive unless production clears the cache after git init.
        with patch.object(manager.git_config, 'read',
                          side_effect=lambda _path: manager.git_config.read_dict(current)) as read, \
                patch('deploy.Windows.git.os.path.exists', return_value=False):
            manager.git_repository_init(repo='https://upstream.invalid/repo')
        return manager, read

    def test_file_mode_is_normalized_after_init_and_before_fetch(self):
        for mode in (None, 'true', 'false'):
            with self.subTest(mode=mode):
                config = {} if mode is None else {'core': {'filemode': mode}}
                manager, read = self.initialize(config)
                read.assert_called_once_with('./.git/config')
                commands = [entry.args[0] for entry in manager.execute.call_args_list]
                normalize = '"git" config --local core.fileMode false'
                self.assertEqual(commands.count(normalize), int(mode != 'false'))
                if mode != 'false':
                    self.assertLess(commands.index('"git" init'), commands.index(normalize))
                    self.assertLess(commands.index(normalize), commands.index('"git" fetch origin master'))
                manager.remove.assert_not_called()

    def test_cached_config_does_not_hide_current_mode_or_removed_proxy(self):
        manager, read = self.initialize(
            {'core': {'filemode': 'true'}},
            stale={'core': {'filemode': 'false'}, 'http': {'proxy': 'obsolete.invalid'}},
        )
        read.assert_called_once_with('./.git/config')
        commands = [entry.args[0] for entry in manager.execute.call_args_list]
        self.assertIn('"git" config --local core.fileMode false', commands)
        self.assertNotIn('"git" config --local --unset http.proxy', commands)
        self.assertFalse(manager.git_config.has_section('http'))

    def test_repaired_initialization_also_normalizes_file_mode(self):
        manager, read = self.initialize({'core': {'filemode': 'true'}}, first_init_succeeds=False)
        read.assert_called_once_with('./.git/config')
        commands = [entry.args[0] for entry in manager.execute.call_args_list]
        self.assertEqual(commands[:3], ['"git" init', '"git" init',
                                       '"git" config --local core.fileMode false'])
        self.assertEqual(manager.remove.call_count, 4)


class DownloadTests(unittest.TestCase):
    COMMIT = 'a' * 40

    def response(self, status=200, text=None):
        return SimpleNamespace(status_code=status, text=json.dumps({'commit': self.COMMIT}) if text is None else text)

    def test_single_address_and_cached_commit(self):
        client = GitOverCdnClient('https://primary.invalid/pack/', '/offline')
        session = Mock()
        session.get.return_value = self.response()
        with patch.object(GitOverCdnClient, 'session', new_callable=PropertyMock, return_value=session):
            self.assertEqual(client.latest_commit, self.COMMIT)
            self.assertEqual(client.latest_commit, self.COMMIT)
        session.get.assert_called_once_with('https://primary.invalid/pack/latest.json', timeout=3)

    def test_request_and_response_errors_try_next_address(self):
        failures = [requests.ConnectionError('offline'), self.response(status=503), self.response(text='broken'),
                    self.response(text='{}'), self.response(text='[]'), self.response(text='{"commit":12}'),
                    self.response(text='{"commit":"../invalid"}')]
        for failure in failures:
            with self.subTest(failure=failure):
                client = GitOverCdnClient(['https://primary.invalid', 'https://backup.invalid/'], '/offline')
                session = Mock()
                session.get.side_effect = [failure, self.response()]
                with patch.object(GitOverCdnClient, 'session', new_callable=PropertyMock, return_value=session):
                    self.assertEqual(client.latest_commit, self.COMMIT)
                self.assertEqual(client.urlpath('/pack.zip'), 'https://backup.invalid/pack.zip')
                self.assertEqual(session.get.call_count, 2)

    def test_all_addresses_fail_without_altering_repository(self):
        client = GitOverCdnClient(['https://one.invalid', 'https://two.invalid'], '/offline')
        client.current_commit = 'b' * 40
        client.git_command, client.download_pack = Mock(), Mock()
        session = Mock()
        session.get.side_effect = requests.Timeout('offline')
        with patch.object(GitOverCdnClient, 'session', new_callable=PropertyMock, return_value=session):
            self.assertFalse(client.update(keep_changes=True))
        self.assertEqual(client.url, 'https://one.invalid')
        self.assertEqual(session.get.call_count, 2)
        client.git_command.assert_not_called()
        client.download_pack.assert_not_called()

    def test_update_preserves_local_changes_policy(self):
        client = GitOverCdnClient('https://primary.invalid', '/offline')
        client.current_commit, client.latest_commit = 'b' * 40, self.COMMIT
        client.download_pack, client.update_refs = Mock(return_value=True), Mock(return_value=True)
        client.git_command = Mock()
        self.assertTrue(client.update(keep_changes=True))
        self.assertEqual(client.git_command.call_args_list,
                         [call('stash'), call('reset', '--hard', 'origin/master'), call('stash', 'pop')])

    def test_empty_address_is_rejected(self):
        for urls in ([], '', ['https://primary.invalid', ' ']):
            with self.subTest(urls=urls), self.assertRaises(ValueError):
                GitOverCdnClient(urls, '/offline')


class WebTypeTests(unittest.TestCase):
    def test_polluted_file_types_are_reset_without_loading_system_table(self):
        keys = ('inited', '_db', 'encodings_map', 'suffix_map', 'types_map', 'common_types')
        original = {key: getattr(mimetypes, key) for key in keys}
        with patch.multiple(mimetypes, **original), patch.object(mimetypes, 'init',
                                                               side_effect=AssertionError('Read system table')):
            mimetypes.inited = True
            mimetypes._db = mimetypes.MimeTypes(filenames=())
            mimetypes._db.add_type('text/plain', '.js')
            mimetypes._db.add_type('application/broken', '.css')
            patch_mimetype()
            self.assertIn(mimetypes.guess_type('app.js')[0], ('application/javascript', 'text/javascript'))
            self.assertEqual(mimetypes.guess_type('app.css')[0], 'text/css')
            self.assertEqual(mimetypes.guess_type('icon.svg')[0], 'image/svg+xml')


if __name__ == '__main__':
    unittest.main()
