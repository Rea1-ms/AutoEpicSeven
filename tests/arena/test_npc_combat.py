"""NPC round regressions: stale controls do not undo a pending battle."""

import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from module.config import server
from module.config.config import TaskEnd
from module.exception import SessionInterrupted, SessionRecoveryFailed
from module.session import recover_session, session_recovery_scope
from tests.support.arena import ArenaReplay
from tests.support.interaction import scene
from tests.support.offline import ControlledClock


class NpcCombatReplayTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_cn')
        self.clock = ControlledClock()
        self.clock.__enter__()
        self.addCleanup(self.clock.__exit__, None, None, None)

    def disconnect_replay(self, frames, count):
        replay = ArenaReplay(frames, self.clock)
        replay.task.config.Arena_NPCCombatCount = count

        def network_error():
            if replay.frame.get("disconnect"):
                raise SessionInterrupted("network")
            return False

        def enter_arena(skip_first_screenshot):
            self.assertFalse(skip_first_screenshot)
            replay.screenshot()
            self.assertTrue(replay.home_ready())
            return "entered"

        replay.task.handle_network_error = network_error
        replay.task.arena_goto = Mock(side_effect=enter_arena)
        return replay

    @patch("tasks.arena.npc_combat.recover_session")
    def test_disconnect_after_start_stops_unconfirmed_batch(self, recover):
        prepare = scene("BATTLE_START", "FAST_BATTLE_ON", fresh_flags=(3, 5))
        for failed_login in (False, True):
            with self.subTest(failed_login=failed_login):
                r = self.disconnect_replay([
                    prepare, prepare, scene(disconnect=True, home_ready=True),
                    scene(home_ready=True, fresh_flags=(2, 5)),
                ], count=3)
                r.task.config.Arena_NPCCombat = True
                r.task._update_arena_dashboard_snapshot = Mock()
                recover.reset_mock()
                if failed_login:
                    recover.side_effect = SessionRecoveryFailed("login failed")
                    with self.assertRaises(SessionRecoveryFailed):
                        r.task.run()
                else:
                    self.assertFalse(r.task.run())
                recover.assert_called_once_with(r.task.config, r)
                self.assertEqual(r.actions, [(1, "BATTLE_START")])
                self.assertEqual(r.task._arena_npc_completed_rounds, 0)
                self.assertEqual(r.flags.value, 3 if failed_login else 2)
                r.task._consume_stored_arena_flags.assert_not_called()
                r.task.config.task_delay.assert_called_once_with(server_update=True)

        # A completed first round would normally wake MissionReward. The next
        # start loses the session and login postpones both tasks for maintenance.
        r = self.disconnect_replay([
            prepare, prepare, scene("FAST_BATTLE_RESULT_CONFIRM"), scene(home_ready=True),
            prepare, prepare, scene(disconnect=True),
        ], count=3)
        config = r.task.config
        config.Arena_NPCCombat = True
        r.task._update_arena_dashboard_snapshot = Mock()
        next_arena = datetime.now() + timedelta(hours=2)
        next_reward = next_arena + timedelta(seconds=1)

        def maintenance():
            config.cross_set("Arena.Scheduler.NextRun", next_arena)
            config.cross_set("MissionReward.Scheduler.NextRun", next_reward)
            raise TaskEnd("server under maintenance")

        recover.side_effect = recover_session
        with patch("tasks.login.login.Login") as login, session_recovery_scope(), patch(
            "tasks.arena.arena.should_schedule_mission_reward", return_value=True,
        ):
            login.return_value.handle_app_login.side_effect = maintenance
            with self.assertRaises(SessionRecoveryFailed) as error:
                r.task.run()
        self.assertIsInstance(error.exception.__cause__, TaskEnd)
        self.assertEqual(r.clicks("BATTLE_START"), [1, 5])
        self.assertEqual(r.task._arena_npc_completed_rounds, 1)
        config.task_delay.assert_not_called()
        config.task_call.assert_not_called()
        self.assertEqual(config.cross_get("Arena.Scheduler.NextRun"), next_arena)
        self.assertEqual(config.cross_get("MissionReward.Scheduler.NextRun"), next_reward)

    @patch("tasks.arena.npc_combat.recover_session")
    def test_disconnect_after_result_preserves_completed_rounds_and_live_balance(self, recover):
        prepare = scene("BATTLE_START", "FAST_BATTLE_ON", fresh_flags=(5, 5))
        result, home = scene("FAST_BATTLE_RESULT_CONFIRM"), scene(home_ready=True)
        r = self.disconnect_replay([
            prepare, prepare, result, home, prepare, prepare, result,
            scene(disconnect=True), scene(home_ready=True, fresh_flags=(3, 5)),
            prepare, prepare, result, home,
        ], count=3)
        self.assertTrue(r.task._run_npc_combat())
        recover.assert_called_once_with(r.task.config, r)
        self.assertEqual(r.clicks("BATTLE_START"), [1, 5, 10])
        self.assertEqual(r.task._arena_npc_completed_rounds, 3)
        self.assertEqual(r.task._consume_stored_arena_flags.call_count, 2)
        self.assertEqual(r.flags.value, 2)

    @patch("tasks.arena.npc_combat.recover_session")
    def test_disconnect_before_start_resumes_from_verified_arena(self, recover):
        prepare = scene("BATTLE_START", "FAST_BATTLE_ON", fresh_flags=(3, 5))
        result, home = scene("FAST_BATTLE_RESULT_CONFIRM"), scene(home_ready=True)
        r = self.disconnect_replay([
            prepare, prepare, result, home, scene(disconnect=True),
            scene(home_ready=True, fresh_flags=(1, 5)), prepare, prepare, result, home,
        ], count=3)
        self.assertTrue(r.task._run_npc_combat())
        recover.assert_called_once_with(r.task.config, r)
        self.assertEqual(r.clicks("BATTLE_START"), [1, 7])
        self.assertEqual(r.task._arena_npc_completed_rounds, 2)
        self.assertEqual(r.flags.value, 0)

    def test_captured_zero_flags_override_stale_positive_at_task_start(self):
        for mode in ('Daily', 'Burnout'):
            with self.subTest(mode=mode):
                r = ArenaReplay([
                    scene(fixture='20261021-001015-030', flags=(9, 5)),
                ], self.clock)
                r.task.config.Arena_BurnoutMode = mode
                r.task.config.Arena_NPCCombatCount = 5
                self.assertTrue(r.task._run_npc_combat())
                self.assertEqual((r.flags.value, r.flags.total), (0, 5))
                self.assertEqual(r.task._ocr_arena_flag_status.call_count, 1)
                self.assertEqual(r.actions, [])
                self.assertEqual(r.task._arena_npc_completed_rounds, 0)
                r.task._consume_stored_arena_flags.assert_not_called()

    def test_first_preparation_zero_flags_never_start_battle(self):
        home = scene('NPC_OPPONENT', 'CHALLENGE', challenge_ready=True,
                     flags=(9, 5), fresh_flags=(2, 5))
        empty = scene(fixture='20261021-001015-030')
        r = ArenaReplay([home, home, empty, empty], self.clock)
        r.task.config.Arena_NPCCombatCount = 5
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.actions, [(1, 'CHALLENGE')])
        self.assertEqual(r.task._ocr_arena_flag_status.call_count, 2)
        self.assertEqual(r.flags.value, 0)
        self.assertEqual(r.task._arena_npc_completed_rounds, 0)
        r.task._consume_stored_arena_flags.assert_not_called()

    def test_unknown_flag_checks_do_not_reuse_cached_balance(self):
        for fail_at_entry in (True, False):
            with self.subTest(fail_at_entry=fail_at_entry):
                home = scene('NPC_OPPONENT', 'CHALLENGE', challenge_ready=True,
                             flags=(9, 5), fresh_flags=None if fail_at_entry else (2, 5))
                unknown = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=None)
                r = ArenaReplay([home, home, unknown, unknown], self.clock)
                self.assertFalse(r.task._run_npc_combat())
                self.assertEqual(r.clicks('BATTLE_START'), [])
                self.assertEqual(r.task._ocr_arena_flag_status.call_count, 1 if fail_at_entry else 2)
                self.assertEqual(r.flags.value, 9 if fail_at_entry else 2)
                self.assertEqual(r.task._arena_npc_completed_rounds, 0)
                r.task._consume_stored_arena_flags.assert_not_called()

    def test_fresh_positive_flags_override_stale_zero(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON', flags=(0, 5), fresh_flags=(2, 5))
        r = ArenaReplay([prepare, prepare, scene('FAST_BATTLE_RESULT_CONFIRM'),
                         scene(home_ready=True)], self.clock)
        r.task.config.Arena_NPCCombatCount = 1
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.actions, [(1, 'BATTLE_START'), (2, 'FAST_BATTLE_RESULT_CONFIRM')])
        self.assertEqual(r.task._ocr_arena_flag_status.call_count, 2)
        self.assertEqual(r.task._arena_npc_completed_rounds, 1)
        self.assertEqual(r.flags.value, 1)

    def test_only_first_preparation_reads_flags_during_toggles_and_later_rounds(self):
        off = scene('BATTLE_START', 'FAST_BATTLE_OFF', fresh_flags=(3, 5))
        on = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=(3, 5))
        later = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=None)
        result, home = scene('FAST_BATTLE_RESULT_CONFIRM'), scene(home_ready=True)
        r = ArenaReplay([off] * 5 + [on, result, home, later, later, result, home], self.clock)
        r.task.config.Arena_NPCCombatCount = 2
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.task._ocr_arena_flag_status.call_count, 2)
        self.assertEqual(r.clicks('BATTLE_START'), [5, 9])
        self.assertEqual(r.task._arena_npc_completed_rounds, 2)
        self.assertEqual(r.task._consume_stored_arena_flags.call_count, 2)
        self.assertEqual(r.flags.value, 1)

    def test_first_preparation_lower_balance_limits_remaining_rounds(self):
        for mode in ('Daily', 'Burnout'):
            with self.subTest(mode=mode):
                initial = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=(3, 5))
                prepare = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=(1, 5))
                r = ArenaReplay([initial, prepare, scene('FAST_BATTLE_RESULT_CONFIRM'),
                                 scene(home_ready=True)], self.clock)
                r.task.config.Arena_BurnoutMode = mode
                r.task.config.Arena_NPCCombatCount = 3
                self.assertTrue(r.task._run_npc_combat())
                self.assertEqual(r.clicks('BATTLE_START'), [1])
                self.assertEqual(r.task._ocr_arena_flag_status.call_count, 2)
                self.assertEqual(r.task._arena_npc_completed_rounds, 1)
                self.assertEqual(r.flags.value, 0)

    def test_each_task_invocation_rechecks_first_preparation(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=(1, 5))
        home = scene('NPC_OPPONENT', 'CHALLENGE', home_ready=True,
                     challenge_ready=True, fresh_flags=(2, 5))
        next_prepare = scene('BATTLE_START', 'FAST_BATTLE_ON', fresh_flags=(2, 5))
        result = scene('FAST_BATTLE_RESULT_CONFIRM')
        r = ArenaReplay([prepare, prepare, result, home, home,
                         next_prepare, next_prepare, result, scene(home_ready=True)], self.clock)
        r.task.config.Arena_NPCCombatCount = 1
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.flags.value, 0)
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.task._ocr_arena_flag_status.call_count, 4)
        self.assertEqual(r.task._arena_npc_completed_rounds, 1)
        self.assertEqual(r.flags.value, 1)
        self.assertEqual(r.clicks('BATTLE_START'), [1, 6])

    def test_captured_fast_round_survives_start_timeout_and_repeated_result(self):
        # The user captures supply all recognition pixels. Repeated observations
        # and the seven-second start delay deliberately reproduce the log's race;
        # they do not claim the manual screenshot timestamps are an input trace.
        r = ArenaReplay([
            scene(fixture='20261015-165556-841'),
            scene(fixture='20261015-165556-841'),
            scene(fixture='20261015-165601-001'),
            scene(fixture='20261015-165601-001'),
            scene(fixture='20261015-165606-908'),
            scene(fixture='20261015-165606-908'),
            scene(fixture='20261015-165612-396', seconds=7),
            scene(fixture='20261015-165612-968'),
            scene(fixture='20261015-165613-439'),
            *[scene(fixture='20261015-165615-527')] * 4,
            *[scene(fixture='20261015-165616-798')] * 2,
            scene(fixture='20261015-165618-643'),
        ], self.clock)
        r.task.config.Arena_NPCCombatCount = 1
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.clicks('NPC_OPPONENT'), [1])
        self.assertEqual(r.clicks('CHALLENGE'), [2])
        self.assertEqual(r.clicks('BATTLE_START'), [5, 6])
        self.assertEqual(r.clicks('FAST_BATTLE_RESULT_CONFIRM'), [9, 11, 13])
        self.assertEqual(len(r.actions), 7)
        self.assertEqual(r.task._arena_npc_completed_rounds, 1)
        r.task._consume_stored_arena_flags.assert_called_once_with(1)
        self.assertEqual(r.index, 15)

    def test_start_retry_keeps_result_handling_when_challenge_appears_next(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        r = ArenaReplay([
            prepare, prepare,
            scene('BATTLE_START', 'FAST_BATTLE_ON', seconds=7),
            scene('CHALLENGE'), scene('CHALLENGE'),
            scene('FAST_BATTLE_RESULT_CONFIRM'),
            scene(home_ready=True),
        ], self.clock)
        self.assertEqual(r.task._npc_combat_once(True), 'completed')
        self.assertEqual(r.clicks('BATTLE_START'), [1, 2])
        self.assertEqual(r.clicks('FAST_BATTLE_RESULT_CONFIRM'), [5])
        self.assertEqual(r.clicks('CHALLENGE'), [])
        self.assertEqual(r.index, 6)

    def test_background_npc_and_challenge_never_select_another_opponent(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        background = scene('NPC_OPPONENT', 'CHALLENGE', challenge_ready=True)
        r = ArenaReplay([prepare, prepare] + [background] * 14 + [
            scene('FAST_BATTLE_RESULT_CONFIRM'), scene(home_ready=True),
        ], self.clock)
        self.assertEqual(r.task._npc_combat_once(True), 'completed')
        self.assertEqual(r.actions, [(1, 'BATTLE_START'), (16, 'FAST_BATTLE_RESULT_CONFIRM')])
        self.assertEqual(r.index, 17)

    def test_start_click_retries_only_after_pending_interval(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        r = ArenaReplay([prepare] * 20 + [scene('FAST_BATTLE_RESULT_CONFIRM'),
                                       scene(home_ready=True)], self.clock)
        self.assertEqual(r.task._npc_combat_once(True), 'completed')
        r.assert_retried(self, 'BATTLE_START', 6)
        self.assertEqual(len(r.clicks('BATTLE_START')), 2)
        self.assertEqual(r.clicks('FAST_BATTLE_RESULT_CONFIRM'), [20])

    def test_result_retries_until_home_without_starting_again(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        result = scene('FAST_BATTLE_RESULT_CONFIRM')
        r = ArenaReplay([prepare, prepare] + [result] * 10 + [
            scene('BATTLE_START', 'FAST_BATTLE_ON', seconds=8),
            scene('CHALLENGE'), scene(home_ready=True),
        ], self.clock)
        self.assertEqual(r.task._npc_combat_once(True), 'completed')
        r.assert_retried(self, 'FAST_BATTLE_RESULT_CONFIRM', 0.8)
        self.assertEqual(r.clicks('BATTLE_START'), [1])
        self.assertEqual(r.clicks('CHALLENGE'), [])
        self.assertEqual(r.index, 14)

    def test_return_home_can_complete_when_result_frame_was_missed(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        r = ArenaReplay([prepare, prepare, scene('CHALLENGE'), scene(home_ready=True)], self.clock)
        self.assertEqual(r.task._npc_combat_once(True), 'completed')
        self.assertEqual(r.actions, [(1, 'BATTLE_START')])
        self.assertEqual(r.index, 3)

    def test_normal_battle_auto_toggle_and_result_keep_round_state(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_OFF')
        fighting = scene('OPPONENT', 'AUTO_FIGHT_EXIST')
        r = ArenaReplay([prepare, prepare] + [fighting] * 12 + [
            scene('AUTO_FIGHT_EXIST'), scene('AUTO_BATTLE_RESULT_CONFIRM'),
            scene(home_ready=True),
        ], self.clock)
        self.assertEqual(r.task._npc_combat_once(False), 'completed')
        r.assert_retried(self, 'AUTO_FIGHT', 2)
        self.assertEqual(r.clicks('BATTLE_START'), [1])
        self.assertEqual(r.clicks('AUTO_BATTLE_RESULT_CONFIRM'), [15])
        self.assertEqual(r.clicks('FAST_BATTLE_ON'), [])

    def test_fast_lock_and_zero_remaining_fall_back_to_normal(self):
        for button, counter in [('FAST_BATTLE_LOCKED', (0, 10, 10)),
                                ('FAST_BATTLE_OFF', (0, 10, 10))]:
            with self.subTest(button=button):
                prepare = scene('BATTLE_START', button, fast_times=counter)
                r = ArenaReplay([prepare, prepare, scene('AUTO_BATTLE_RESULT_CONFIRM'),
                                 scene(home_ready=True)], self.clock)
                self.assertEqual(r.task._npc_combat_once(True), 'completed')
                self.assertEqual(r.actions, [(1, 'BATTLE_START'), (2, 'AUTO_BATTLE_RESULT_CONFIRM')])

    def test_repeated_result_counts_and_consumes_one_round(self):
        prepare = scene('BATTLE_START', 'FAST_BATTLE_ON')
        r = ArenaReplay([prepare, prepare] + [scene('FAST_BATTLE_RESULT_CONFIRM')] * 8
                        + [scene(home_ready=True)], self.clock)
        r.task.config.Arena_NPCCombatCount = 1
        self.assertTrue(r.task._run_npc_combat())
        self.assertEqual(r.task._arena_npc_completed_rounds, 1)
        r.task._consume_stored_arena_flags.assert_called_once_with(1)
        self.assertEqual(r.clicks('BATTLE_START'), [1])
        self.assertEqual(r.index, 10)
