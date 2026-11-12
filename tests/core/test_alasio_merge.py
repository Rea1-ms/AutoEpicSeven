"""Game-upstream integration through the production Alasio config boundary."""
import copy
import tempfile
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.config.deep import deep_get
from module.config.visibility import iter_hidden_args
from module.config_alasio.adapter import AesSqliteAdapter, ConfigAdapterError


class AlasioMergeTests(unittest.TestCase):
    def setUp(self):
        from alasio.ext import env

        self.original_root = env.PROJECT_ROOT
        root = Path(__file__).resolve().parents[2] / 'build/merge-game-config-tests'
        root.mkdir(parents=True, exist_ok=True)
        # Preserve test databases for inspection: no automatic file deletion.
        self.root = Path(tempfile.mkdtemp(dir=root))
        (self.root / 'config').mkdir()
        env.set_project_root(str(self.root))
        self.addCleanup(env.set_project_root, self.original_root)
        self.adapter = AesSqliteAdapter()
        self.name = 'offline-' + uuid.uuid4().hex

    def test_template_edits_remain_in_memory_without_pending_writes(self):
        from module.config.config import AzurLaneConfig

        with patch.object(AesSqliteAdapter, '_persist', side_effect=AssertionError('Template wrote a database')):
            config = AzurLaneConfig('template-merge-isolation')
            config.Emulator_PackageName = 'OVERSEA-Play'
            self.assertEqual(config.Emulator_PackageName, 'OVERSEA-Play')
            self.assertEqual(deep_get(config.data, 'Alas.Emulator.PackageName'), 'OVERSEA-Play')
            self.assertEqual(config.modified, {})
            self.assertFalse(config.save())

    def test_new_runtime_dictionaries_survive_sqlite_reopen_and_partial_writes(self):
        paths = [
            'MissionReward.MissionReward.DailyPlan', 'MissionReward.MissionReward.DailyBudget',
            'Knights.KnightsShopRuntime.Purchases', 'SecretShop.SecretShopRuntime.Session',
            'DimensionalExploration.DimensionalExplorationRuntime.Session',
            'DimensionalExploration.DimensionalExplorationRuntime.EventHistory',
            'SpecialActivity.ActivityRuntime.CheckedEvents', 'DataUpdate.ResourceRuntime.State',
        ]
        expected = {path: {'observed': index, 'nested': {'zero': 0, 'done': False}} for index, path in enumerate(paths)}
        self.adapter._persist(self.name, expected)
        newer = {'observed': 99, 'nested': {'zero': 0, 'done': True}}
        self.adapter._persist(self.name, {paths[0]: newer})
        expected[paths[0]] = newer
        loaded = AesSqliteAdapter().read_file(self.name)
        for path, value in expected.items():
            with self.subTest(path=path):
                self.assertEqual(deep_get(loaded, path), value)

    def test_invalid_new_option_rejects_entire_batch(self):
        self.adapter._persist(self.name, {'Knights.KnightsShopWeekly.MysticMedals': 1})
        with self.assertRaises(ConfigAdapterError):
            self.adapter._persist(self.name, {
                'Knights.KnightsShopWeekly.MysticMedals': 0,
                'Knights.KnightsShopMonthly.Molagora': 100,
            })
        data = self.adapter.read_file(self.name)
        self.assertEqual(deep_get(data, 'Knights.KnightsShopWeekly.MysticMedals'), 1)
        self.assertEqual(deep_get(data, 'Knights.KnightsShopMonthly.Molagora'), 0)

    def test_new_numeric_limits_reject_invalid_inputs(self):
        for path, value in (
            ('BuyPenguins.BuyPenguins.BatchCount', 0),
            ('Episode.Episode.MaxStages', -1),
            ('DimensionalExploration.DimensionalExploration.RunCount', 1000),
        ):
            with self.subTest(path=path), self.assertRaises(ConfigAdapterError):
                self.adapter._persist(self.name, {path: value})

    def test_new_defaults_and_hidden_history_remain_readable(self):
        data = self.adapter.read_file('template-offline-schema', is_template=True)
        self.assertEqual(deep_get(data, 'SanctuaryMonthly.SanctuaryMonthly.RewardTier'), 'A')
        ref = self.adapter._task_index['SanctuaryMonthly'].group['SanctuaryMonthly']
        self.assertIn('Smart', self.adapter._mod.get_group_model(
            file=ref.file, cls=ref.cls).__annotations__['RewardTier'].__args__)
        self.assertIsInstance(deep_get(data, 'SpecialActivity.ActivityRuntime.CheckedEvents'), dict)
        for task in ('BuyPenguins', 'DimensionalExploration', 'EquipmentReroll', 'Episode'):
            self.assertFalse(deep_get(data, f'{task}.Scheduler.Enable'))

    def test_manual_request_is_consumed_before_device_creation(self):
        from aes import AutoEpicSeven
        from module.alas import AzurLaneAutoScript

        for name in AutoEpicSeven.MANUAL_TOOL_TASKS:
            app = AutoEpicSeven.__new__(AutoEpicSeven)
            app.config = SimpleNamespace(
                cross_get=Mock(side_effect=lambda path, default=False: path == f'{name}.Scheduler.Enable'),
                cross_set=Mock(), bind=Mock(),
            )
            app.execution_progress = Mock()
            with self.subTest(task=name), patch.object(AzurLaneAutoScript, 'get_next_task', side_effect=AssertionError('Daily selection used')):
                self.assertEqual(app.get_next_task(), name)
                app.config.cross_set.assert_called_once_with(f'{name}.Scheduler.Enable', False)
                app.config.bind.assert_called_once_with(name)
                self.assertEqual(app.config.task.command, name)
                self.assertNotIn('device', app.__dict__)

    def test_consumed_request_does_not_repeat_on_next_selection(self):
        from aes import AutoEpicSeven
        from module.alas import AzurLaneAutoScript

        requested = {'BuyPenguins.Scheduler.Enable': True}
        app = AutoEpicSeven.__new__(AutoEpicSeven)
        app.config = SimpleNamespace(cross_get=lambda path, default=False: requested.get(path, default),
                                     cross_set=lambda path, value: requested.update({path: value}), bind=Mock())
        app.execution_progress = Mock()
        self.assertEqual(app.get_next_task(), 'BuyPenguins')
        with patch.object(AzurLaneAutoScript, 'get_next_task', return_value='Mail'):
            self.assertEqual(app.get_next_task(), 'Mail')

    def test_activity_visibility_uses_native_selected_profile(self):
        from module.config_alasio.const import ConfigConst

        data = {'Alas': {'Game': {'PackageName': 'OVERSEA-Play', 'GameLanguage': 'cn'}}}
        snapshot = copy.deepcopy(data)
        with patch('tasks.activity.calendar.active_activities', return_value=[]) as active:
            hidden = ConfigConst.gui_config_hidden(data)
            self.assertIn('LimitedActivity.LimitedActivity.GetFreeGacha', hidden)
            self.assertTrue(active.call_count)
            for call_ in active.call_args_list:
                self.assertEqual(call_.args[0].Emulator_PackageName, 'OVERSEA-Play')
                self.assertEqual(call_.kwargs['assets_lang'], 'global_cn')
        self.assertEqual(data, snapshot)

    def test_new_visibility_dependencies_preserve_user_choices(self):
        data = {
            'SecretShop': {'SecretShop': {'OnlyFree': False, 'CompletionMode': 'PurchaseCount', 'BuyCovenantBookmark': False, 'TargetCovenant': 50}},
            'Combat': {'Combat': {'Domain': 'SpiritAltar', 'AltarBalance': True, 'Element': 'Water'}},
            'Arena': {'Arena': {'ClaimWeeklyRewards': False}},
        }
        before = copy.deepcopy(data)
        hidden = set(iter_hidden_args(data))
        self.assertTrue({'SecretShop.SecretShop.MaxRefresh', 'SecretShop.SecretShop.TargetCovenant',
                         'Combat.Combat.Element', 'Combat.Combat.AltarGrade', 'Arena.Arena.WeeklyReward'} <= hidden)
        self.assertNotIn('SecretShop.SecretShop.TargetMystic', hidden)
        self.assertEqual(data, before)

    def test_datetime_and_new_reminder_roundtrip(self):
        value = datetime(2026, 11, 11, 10, 20)
        self.adapter._persist(self.name, {'Episode.Scheduler.NextRun': value,
                                       'SanctuaryMonthly.SanctuaryMonthly.ReminderLeadDays': 7})
        data = self.adapter.read_file(self.name)
        self.assertEqual(deep_get(data, 'Episode.Scheduler.NextRun'), value)
        self.assertEqual(deep_get(data, 'SanctuaryMonthly.SanctuaryMonthly.ReminderLeadDays'), 7)

    def test_activity_split_preserves_saved_opt_outs_and_schedule_once(self):
        from alasio.config.table.config import AlasioConfigTable

        due = datetime(2026, 11, 15, 2, 30)
        receipts = {'historical-event': {'OVERSEA': '2026-11-01'}}
        for enabled in (False, True):
            name = self.name + str(enabled)
            self.adapter._persist(name, {
                'SpecialActivity.Scheduler.Enable': enabled,
                'SpecialActivity.Scheduler.NextRun': due,
                'SpecialActivity.SpecialActivity.GetFreeGacha': False,
                'SpecialActivity.ActivityRuntime.CheckedEvents': receipts,
            })
            original = {(r.task, r.group): r.value for r in AlasioConfigTable(name).select()}
            with self.subTest(enabled=enabled):
                loaded = self.adapter.read_file(name)
                self.assertEqual(deep_get(loaded, 'LimitedActivity.Scheduler.Enable'), enabled)
                self.assertEqual(deep_get(loaded, 'LimitedActivity.Scheduler.NextRun'), due)
                self.assertFalse(deep_get(loaded, 'LimitedActivity.LimitedActivity.GetFreeGacha'))
                self.assertEqual(deep_get(loaded, 'SpecialActivity.ActivityRuntime.CheckedEvents'), receipts)
                current = {(r.task, r.group): r.value for r in AlasioConfigTable(name).select()}
                for key, raw in original.items():
                    self.assertEqual(current[key], raw)
                self.adapter._persist(name, {
                    'LimitedActivity.Scheduler.Enable': not enabled,
                    'LimitedActivity.LimitedActivity.GetFreeGacha': True,
                })
                again = AesSqliteAdapter().read_file(name)
                self.assertEqual(deep_get(again, 'LimitedActivity.Scheduler.Enable'), not enabled)
                self.assertTrue(deep_get(again, 'LimitedActivity.LimitedActivity.GetFreeGacha'))

    def test_activity_redirect_keeps_explicit_choices_and_newer_legacy_precedence(self):
        from alasio.config.table.config import AlasioConfigTable, ConfigRow
        from msgspec.msgpack import encode

        for explicit in (None, True, False):
            name = self.name + str(explicit)
            old = {'GetFreeGacha': True, 'GetKoharuRaffleReward': True}
            newer = {'GetFreeGacha': False, 'GetKoharuRaffleReward': False}
            if explicit is not None:
                newer['GetMeirinReward'] = explicit
            table = AlasioConfigTable(name)
            table.upsert_row([
                ConfigRow(task='SpecialActivity', group='SpecialActivity', value=encode(old)),
                ConfigRow(task='LimitedActivity', group='LimitedActivity', value=encode(newer)),
            ], conflicts=['task', 'group'])
            with self.subTest(explicit=explicit):
                loaded = self.adapter.read_file(name)
                self.assertFalse(deep_get(loaded, 'LimitedActivity.LimitedActivity.GetFreeGacha'))
                self.assertEqual(deep_get(loaded, 'LimitedActivity.LimitedActivity.GetMeirinReward'),
                                 False if explicit is None else explicit)
                again = AesSqliteAdapter().read_file(name)
                self.assertEqual(again, loaded)

        # A saved empty group means the user chose defaults; omitted fields
        # must not be mistaken for a never-migrated destination.
        name = self.name + '-saved-defaults'
        self.adapter._persist(name, {
            'SpecialActivity.Scheduler.Enable': True,
            'SpecialActivity.SpecialActivity.GetFreeGacha': False,
        })
        AlasioConfigTable(name).upsert_row([
            ConfigRow(task='LimitedActivity', group='Scheduler', value=encode({})),
            ConfigRow(task='LimitedActivity', group='LimitedActivity', value=encode({})),
        ], conflicts=['task', 'group'])
        loaded = self.adapter.read_file(name)
        self.assertFalse(deep_get(loaded, 'LimitedActivity.Scheduler.Enable'))
        self.assertTrue(deep_get(loaded, 'LimitedActivity.LimitedActivity.GetFreeGacha'))
