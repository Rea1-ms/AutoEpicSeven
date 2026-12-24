"""Scheduler progress counts successful work instead of attempts or cancellations."""

import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from aes import AutoEpicSeven
from module.alas import AzurLaneAutoScript
from module.config.config import TaskDeferred, TaskEnd
from module.config.watcher import ConfigWatcher
from module.exception import (
    GameNotRunningError,
    HandledError,
    ScriptError,
    SessionInterrupted,
    SessionRecoveryFailed,
)
from module.execution_progress import (
    ExecutionProgress,
    report_task_progress,
    run_tool_with_progress,
)
from module.idle import IdleTask
from module.runtime_events import RuntimeEvents
from module.session import (
    recover_session,
    run_with_session_recovery,
    session_recovery_scope,
)


class ExecutionProgressTests(unittest.TestCase):
    def setUp(self):
        self.events = Mock(spec=RuntimeEvents)
        self.progress = ExecutionProgress('offline-test', events=self.events)

    def assert_progress(self, state, completed, total, task=''):
        self.events.publish_progress.assert_called_with(
            'offline-test', state, completed=completed, total=total, task=task,
        )

    def test_failed_attempts_and_duplicate_success_do_not_inflate_completion(self):
        self.assertFalse(self.progress.update_pending(['Mail', 'Gacha']))
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', False)
        self.assert_progress('running', 0, 2, 'Mail')
        self.assertFalse(self.progress.update_pending(['Mail', 'Gacha']))
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', True)
        self.progress.finish_task('Mail', True)
        self.assert_progress('running', 1, 2, 'Mail')
        self.assertFalse(self.progress.update_pending(['Gacha']))
        self.progress.start_task('Gacha')
        self.progress.finish_task('Gacha', True)
        self.assert_progress('running', 2, 2, 'Gacha')
        self.assertTrue(self.progress.update_pending([]))
        self.assertFalse(self.progress.update_pending([]))

    def test_tasks_added_mid_batch_expand_total_without_losing_completed_work(self):
        self.progress.update_pending(['Mail'])
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', True)
        self.assertFalse(self.progress.update_pending(['Gacha', 'Shop']))
        self.assert_progress('running', 1, 3)
        for command in ('Gacha', 'Shop'):
            self.progress.start_task(command)
            self.progress.finish_task(command, True)
        self.assert_progress('running', 3, 3, 'Shop')
        self.assertTrue(self.progress.update_pending([]))

    def test_initial_restart_skip_does_not_count_phantom_work(self):
        self.progress.update_pending(['Restart', 'Mail'], skip_restart=True)
        self.assert_progress('running', 0, 1)
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', True)
        self.assertTrue(self.progress.update_pending(['Restart'], skip_restart=True))
        self.progress.update_pending(['Restart'])
        self.assert_progress('running', 0, 1)
        self.progress.start_task('Restart')
        self.progress.finish_task('Restart', True)
        self.assertTrue(self.progress.update_pending([]))

    def test_disabled_pending_task_cannot_turn_partial_success_into_batch_completion(self):
        self.progress.update_pending(['Mail', 'Gacha'])
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', True)
        self.assertFalse(self.progress.update_pending([]))
        self.assert_progress('waiting', 0, None)
        self.progress.update_pending(['Arena'])
        self.assert_progress('running', 0, 1)
        self.assertEqual(self.progress.completed, 0)
        self.assertEqual(self.progress.total, 1)

    def test_waiting_and_stop_report_explicit_state_without_claiming_success(self):
        self.assertFalse(self.progress.update_pending([]))
        self.assert_progress('waiting', 0, None)
        self.progress.update_pending(['Mail'])
        self.progress.start_task('Mail')
        self.progress.finish_task('Mail', False)
        self.progress.waiting()
        self.assert_progress('waiting', 0, 1)
        self.progress.stop('error')
        self.assert_progress('error', 0, 1)
        self.progress.stop()
        self.assert_progress('stopped', 0, 1)
        self.assertEqual(self.progress.completed, 0)

    def test_requeued_successful_task_requires_a_new_success_before_batch_completion(self):
        for discover_in_queue in (False, True):
            with self.subTest(discover_in_queue=discover_in_queue):
                progress = ExecutionProgress('offline-test', events=self.events)
                progress.update_pending(['Mail'])
                progress.start_task('Mail')
                progress.finish_task('Mail', True)
                if discover_in_queue:
                    progress.update_pending(['Mail'])
                progress.start_task('Mail')
                self.assert_progress('running', 1, 2, 'Mail')
                progress.finish_task('Mail', False)
                self.assert_progress('running', 1, 2, 'Mail')
                self.assertFalse(progress.update_pending([]))
                self.assert_progress('waiting', 0, None)


class SchedulerProgressIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.events = Mock(spec=RuntimeEvents)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('module.alas.logger'))
        self.stack.enter_context(patch('module.alas.del_cached_property'))
        self.stack.enter_context(patch('module.base.resource.release_resources'))
        self.notify = self.stack.enter_context(patch('module.alas.handle_notify'))
        self.stack.enter_context(patch(
            'module.alas.ExecutionProgress',
            side_effect=lambda name: ExecutionProgress(name, events=self.events),
        ))

    def runner(self, script=AzurLaneAutoScript):
        runner = object.__new__(script)
        runner.config_name = 'offline-test'
        runner.config = SimpleNamespace(
            Error_OnePushConfig='provider: telegram',
            Error_SystemNotification=True,
            Optimization_WhenTaskQueueEmpty='stay_there',
            task_call=Mock(), task_delay=Mock(), bind=Mock(),
            cross_get=Mock(return_value=False), pending_task=[], get_next=Mock(),
        )
        runner.device = SimpleNamespace(
            screenshot=Mock(), screenshot_tracking=[], package='offline', sleep=Mock(),
            stuck_record_clear=Mock(), click_record_clear=Mock(), release_during_wait=Mock(),
        )
        runner.checker = SimpleNamespace(
            wait_until_available=Mock(), is_recovered=Mock(return_value=False), check_now=Mock(),
        )
        runner.execution_progress = ExecutionProgress('offline-test', events=self.events)
        runner._scheduler_active = False
        runner.failure_record = {}
        runner.is_first_task = True
        runner.stop_event = None
        runner.save_error_log = Mock()
        runner.error_postprocess = Mock()
        return runner

    def idle_runner(self):
        runner = self.runner()
        runner._scheduler_active = True
        self.stack.enter_context(patch('module.alas.AzurLaneConfig.is_hoarding_task', False))
        runner.idle_tasks = (IdleTask("SpecialActivity", "sample_idle", lambda c: c.opt_in),)
        c = runner.config
        c.is_task_enabled = Mock(return_value=True)
        c.opt_in = True
        c.start_watching = Mock()
        c.load = Mock()
        c.get_next_task = Mock()
        c.should_reload = Mock(return_value=False)
        c.waiting_task = [SimpleNamespace(command='Mail', next_run=datetime.now() + timedelta(hours=1))]
        return runner

    def test_idle_rechecks_queue_after_interrupt_and_resumes(self):
        runner = self.idle_runner()
        c = runner.config
        future = c.waiting_task[0]
        new_job = SimpleNamespace(command='Gacha', next_run=datetime.now() - timedelta(seconds=1))

        def work():
            self.assertEqual(c.task.command, 'SpecialActivity')
            self.assertEqual(runner.idle_window.deadline, future.next_run)
            self.assertFalse(runner.idle_window.should_yield())
            c.should_reload.return_value = True
            self.assertTrue(runner.idle_window.should_yield())
            c.pending_task = [new_job]

        runner.sample_idle = Mock(side_effect=work)
        for run in (1, 2):
            c.pending_task = []
            c.should_reload.return_value = False
            c.get_next.side_effect = [future, new_job]
            self.assertEqual(runner.get_next_task(), 'Gacha')
            self.assertIsNone(runner.idle_window)
            self.assertEqual(runner.sample_idle.call_count, run)
        c.task_delay.assert_not_called()
        c.task_call.assert_not_called()
        self.notify.assert_not_called()

    def test_idle_respects_disabled_owner_due_work_combat_and_failure(self):
        runner = self.idle_runner()
        c = runner.config
        runner.sample_idle = Mock(return_value=False)
        c.is_task_enabled.return_value = False
        self.assertFalse(runner.run_idle_task())
        c.is_task_enabled.return_value = True
        c.opt_in = False
        self.assertFalse(runner.run_idle_task())
        c.opt_in = True
        c.pending_task = [SimpleNamespace(command="Mail")]
        self.assertTrue(runner.run_idle_task())
        c.pending_task = []
        runner.wait_until = Mock(side_effect=KeyboardInterrupt)
        c.get_next.return_value = c.waiting_task[0]
        with (patch("tasks.dungeon.runtime.background_repeat_combat_requires_game_client", return_value=True),
              self.assertRaises(KeyboardInterrupt)):
            runner.get_next_task()
        runner.sample_idle.assert_not_called()
        runner.wait_until = Mock()
        self.assertTrue(runner.run_idle_task())
        self.assertTrue(runner.run_idle_task())
        runner.wait_until.assert_called_once_with(runner._idle_retry_at, idle=True)
        runner.sample_idle.assert_called_once()
        c.task_delay.assert_not_called()
        c.task_call.assert_not_called()

    def test_idle_status_does_not_count_as_batch_work(self):
        runner = self.idle_runner()
        job = IdleTask("SpecialActivity", "sample_idle", lambda c: c.opt_in,
                       describe=lambda _: {"mode": "smart", "check_at": 200, "full_at": 250})
        runner.idle_tasks = (job,)
        progress = runner.execution_progress
        progress.idle_tasks = runner._idle_status(busy=False)
        progress.waiting()

        def snapshot():
            return self.events.publish_progress.call_args.kwargs["task_detail"]["idle_tasks"][job.command]

        self.assertEqual(snapshot()["state"], "waiting")
        self.assertEqual(snapshot()["check_at"], 200)
        self.assertEqual(snapshot()["full_at"], 250)

        def active():
            self.assertEqual(snapshot()["state"], "starting")
            self.assertIsNone(snapshot()["check_at"])
            started = snapshot()["started_at"]
            self.assertGreater(started, 0)
            runner.idle_window.report("running", storage=(20, 35))
            self.assertEqual(snapshot()["started_at"], started)
            self.assertEqual(snapshot()["storage"], (20, 35))
            self.assertEqual(self.events.publish_progress.call_args.args[1], "waiting")
            runner.idle_window.report("yielding")
            self.assertEqual(snapshot()["state"], "yielding")

        runner.sample_idle = active
        self.assertTrue(runner.run_idle_task())
        self.assertEqual((progress.completed, progress.total), (0, 0))
        progress.idle_tasks = runner._idle_status(busy=True)
        progress.update_pending(["Mail"])
        self.assertEqual(snapshot()["state"], "paused")
        self.assertEqual((progress.completed, progress.total), (0, 1))
        runner.config.opt_in = False
        self.assertEqual(runner._idle_status(busy=False), {})
        progress.stop()
        self.assertNotIn("task_detail", self.events.publish_progress.call_args.kwargs)

    def test_idle_deadline_and_subsecond_config_edits(self):
        runner = self.idle_runner()
        deadline = datetime.now() + timedelta(seconds=6)
        runner.config.waiting_task[0].next_run = deadline
        runner.wait_until = Mock()
        self.assertTrue(runner.run_idle_task())
        runner.wait_until.assert_called_once_with(deadline, idle=True)
        # Time spent in the configured wait policy must end at the earlier
        # idle wake, without returning the scheduled job before its deadline.
        runner = self.idle_runner()
        wake = datetime.now() + timedelta(minutes=3)
        runner.idle_tasks = (IdleTask("SpecialActivity", "deferred", lambda c: True, ready_at=lambda _: wake),)
        self.assertFalse(runner.run_idle_task())
        from module.idle import IdleRun, scheduled_queue

        regular = runner.config.waiting_task[0]
        check = IdleRun("SpecialActivity", "deferred", wake)
        self.assertEqual(runner._scheduled_checks, [check])
        self.assertEqual(scheduled_queue([regular], runner._scheduled_checks), [check, regular])
        self.assertEqual(scheduled_queue([regular], [IdleRun("Mail", "helper", regular.next_run)]), [regular])
        with patch('module.alas.datetime', wraps=datetime) as clock:
            clock.now.return_value = wake + timedelta(seconds=1)
            self.assertFalse(runner._wait_for_task(check))
            self.assertTrue(runner._wait_for_task(SimpleNamespace(next_run=wake - timedelta(seconds=5))))
        runner.config.task_call.assert_not_called()
        runner.config.task_delay.assert_not_called()
        # A check wakes the scheduler, but work that becomes due in the
        # meantime still wins. Never execute the daily batch for a check.
        c = runner.config
        due = SimpleNamespace(command="Gacha", next_run=datetime.now() - timedelta(seconds=2))
        c.get_next.side_effect = [regular, due]
        runner.deferred = Mock()
        runner.wait_until = Mock(return_value=True)
        self.assertEqual(runner.get_next_task(), "Gacha")
        runner.wait_until.assert_called_once_with(wake, idle=True)
        runner.deferred.assert_not_called()
        c.task_call.assert_not_called()
        c.task_delay.assert_not_called()
        watcher = ConfigWatcher()
        # Only fake the watched config, not filesystem access by the log writer.
        with patch("module.config.watcher.os") as watcher_os:
            watcher_os.stat.side_effect = [SimpleNamespace(st_mtime=10.1), SimpleNamespace(st_mtime=10.9)]
            watcher.start_watching()
            self.assertTrue(watcher.should_reload())

    def test_standalone_success_and_taskend_publish_completed(self):
        for ending in (None, TaskEnd()):
            with self.subTest(ending=ending):
                self.events.reset_mock()
                runner = self.runner()
                runner.mail = Mock(return_value=None, side_effect=ending)
                self.assertTrue(runner.run('mail'))
                runner.mail.assert_called_once_with()
                runner.device.screenshot.assert_called_once_with()
                self.events.publish_progress.assert_called_with(
                    'offline-test', 'completed', completed=1, total=1, task='',
                )
                self.assertEqual(
                    [args[1] for args, _ in self.events.publish_progress.call_args_list],
                    ['running', 'running', 'completed'],
                )
        self.notify.assert_not_called()

    def test_maintenance_deferral_waits_without_incrementing_success_or_failure(self):
        for recovery in (False, True):
            with self.subTest(recovery=recovery), patch('tasks.login.login.Login') as login:
                self.events.reset_mock()
                runner = self.runner()
                runner.device.app_is_running = Mock(return_value=True)
                deferred = TaskDeferred('maintenance')
                runner.mail = Mock(
                    side_effect=SessionInterrupted('title') if recovery else deferred
                )
                login.return_value.handle_app_login.side_effect = deferred
                due = datetime.now() - timedelta(minutes=5)
                future = datetime.now() + timedelta(minutes=30)
                mail = SimpleNamespace(command='Mail', next_run=due)
                gacha = SimpleNamespace(command='Gacha', next_run=due)
                next_mail = SimpleNamespace(command='Mail', next_run=future)
                queue = iter(((mail, [mail, gacha]), (next_mail, [])))

                def get_next():
                    task, runner.config.pending_task = next(queue)
                    return task

                runner.config.get_next.side_effect = get_next
                runner.wait_until = Mock(side_effect=KeyboardInterrupt())
                with self.assertRaises(KeyboardInterrupt):
                    runner.loop()
                self.assertEqual(runner.failure_record, {})
                runner.config.task_delay.assert_not_called()
                runner.checker.check_now.assert_not_called()
                runner.wait_until.assert_called_once_with(future)
                self.assertEqual(
                    [(args[1], data['completed'], data['total']) for args, data
                     in self.events.publish_progress.call_args_list],
                    [('waiting', 0, None), ('running', 0, 2), ('running', 0, 2),
                     ('waiting', 0, None), ('stopped', 0, None)],
                )
        self.notify.assert_not_called()

    def test_standalone_commands_preserve_false_and_zero(self):
        for command, implementation, result, success in (
            ('redeem_code', 'tasks.redeem_code.redeem_code.RedeemCode', False, False),
            ('buy_penguins', 'tasks.sanctuary.buy_penguins.BuyPenguins', 0, True),
        ):
            with self.subTest(command=command), patch(implementation) as constructor:
                runner = self.runner(AutoEpicSeven)
                constructor.return_value.run.return_value = result
                self.assertIs(runner.run(command), success)
                runner.config.task_delay.assert_not_called()
                self.events.publish_progress.assert_called_with(
                    'offline-test', 'completed' if success else 'error',
                    completed=int(success), total=1, task='',
                )

    def test_pet_failure_delays_an_overdue_retry_and_preserves_a_future_target(self):
        from tasks.pets.pets import Pets

        now = datetime.now()
        for failed_step in ('_enter_adoption', '_adopt_one_free', '_wait_adoption_result'):
            for next_run in (None, now - timedelta(days=1), now + timedelta(days=1)):
                with self.subTest(failed_step=failed_step, next_run=next_run):
                    runner = self.runner(AutoEpicSeven)
                    runner._scheduler_active = True
                    runner.config.cross_get.return_value = next_run
                    pet = Mock(spec=Pets, config=runner.config, device=runner.device)
                    runner.device.app_is_running = Mock(return_value=True)
                    getattr(pet, failed_step).return_value = False
                    pet.run.side_effect = partial(Pets.run, pet)
                    with patch('tasks.pets.pets.Pets', return_value=pet):
                        self.assertFalse(runner.run('pets'))
                    runner.config.cross_get.assert_called_once_with('Pets.Scheduler.NextRun')
                    if next_run and next_run > now:
                        runner.config.task_delay.assert_not_called()
                    else:
                        runner.config.task_delay.assert_called_once_with(success=False, task='Pets')

    def test_dashboard_deferrals_preserve_real_failures_and_batch_across_reentry(self):
        from tasks.base.resource_scheduling import ResourceCoordinator
        from tasks.item.data_update import DataUpdate
        from tests.support.resources import ResourceConfig, resource_values

        runner = self.runner(AutoEpicSeven)
        config = ResourceConfig()
        config.task.command = 'DataUpdate'
        sync = ResourceCoordinator(config)
        runner.config.cross_get.side_effect = config.cross_get
        updater = object.__new__(DataUpdate)
        updater.config = config
        updater.device = SimpleNamespace(image=object(), app_is_running=lambda: True)
        updater.is_in_main = Mock(return_value=True)
        updater.ui_goto = Mock()
        self.stack.enter_context(patch('tasks.item.data_update.dismiss_store_purchase', return_value=True))
        runner.data_update = updater.run
        runner.mail = Mock(return_value=True)
        now = datetime.now().replace(microsecond=0)

        def next_task():
            nonlocal now
            # A store read, a mail read after another task cleared the first
            # request, and two retries of that same mail request.
            for attempt, source in zip((1, 1, 2, 3), ('Store', 'Mail', None, None), strict=True):
                if source:
                    sync.request(source, keys=('arena_flag',))
                else:
                    now = config.cross_get('DataUpdate.Scheduler.NextRun')
                yield 'DataUpdate'
                self.assertNotIn('DataUpdate', runner.failure_record)
                pending = sync._load()[1]
                self.assertEqual(set(pending['pending']), {'arena_flag'})
                self.assertEqual(pending['pending']['arena_flag']['source'], source or 'Mail')
                self.assertEqual(pending['refresh_attempts'], attempt)
                if attempt == 3:
                    self.assertEqual(pending['refresh_run'], pending['full_due'])
                self.assertEqual(runner.execution_progress.completed, int(source != 'Store'))
                self.assertEqual(runner.execution_progress.total, 1 if source == 'Store' else 2)
                if source == 'Store':
                    sync.observe(resource_values(arena_flag=(0, 5)), 'Arena')
                    self.assertFalse(sync.pending)
                    self.assertNotIn('refresh_attempts', sync._load()[1])
                    yield 'Mail'
            self.assertFalse(runner.execution_progress.update_pending([]))
            self.assertEqual(runner.execution_progress.completed, 0)

            # CN: a missing stamina field, a real navigation failure, and
            # another incomplete frame after a different task refreshed it.
            sync.observe(resource_values(arena_flag=(1, 5)), 'Arena')
            sync.request('Knights', keys=('stamina',))
            yield 'DataUpdate'
            self.assertNotIn('DataUpdate', runner.failure_record)
            sync.observe(resource_values(stamina=(1, 350)), 'Main')
            sync.request('Store', keys=('stamina',))
            updater.is_in_main.return_value = False
            yield 'DataUpdate'
            self.assertEqual(runner.failure_record['DataUpdate'], 1)
            self.assertNotIn('refresh_attempts', sync._load()[1])
            updater.is_in_main.return_value = True
            yield 'DataUpdate'
            self.assertEqual(runner.failure_record['DataUpdate'], 1)
            self.assertEqual(runner.execution_progress.completed, 0)
            updater.is_in_main.return_value = False
            for count in (1, 2):
                now = config.cross_get('DataUpdate.Scheduler.NextRun')
                self.assertEqual(runner.failure_record['DataUpdate'], count)
                yield 'DataUpdate'

        runner.get_next_task = Mock(side_effect=next_task())
        with (
            patch('tasks.base.resource_scheduling.local_now', side_effect=lambda: now),
            self.assertRaises(SystemExit) as error,
        ):
            runner.loop()
        self.assertEqual(error.exception.code, 1)
        self.assertEqual(runner.failure_record, {'Mail': 0, 'DataUpdate': 3})
        self.assertEqual(sync.pending, {'stamina'})
        self.assertEqual(sync._load()[1]['pending']['stamina']['source'], 'Store')
        self.assertEqual(sync._load()[1]['refresh_attempts'], 1)
        self.notify.assert_called_once()
        self.assertEqual(runner.checker.check_now.call_count, 2)
        self.assertEqual(updater.ui_goto.call_count, 9)

    def test_three_explicit_failures_reach_the_scheduler_takeover_limit(self):
        for disconnected in (False, True):
            with self.subTest(disconnected=disconnected), patch('tasks.login.login.Login') as login:
                self.notify.reset_mock()
                runner = self.runner(AutoEpicSeven)
                runner.get_next_task = Mock(side_effect=['RedeemCode'] * 3)
                runner.config.cross_get.return_value = datetime.now() - timedelta(minutes=1)
                runner.device.app_is_running = Mock(return_value=True)
                with patch('tasks.redeem_code.redeem_code.RedeemCode') as constructor:
                    action = constructor.return_value.run
                    action.return_value = False
                    if disconnected:
                        action.side_effect = SessionInterrupted('disconnect')
                        login.return_value.handle_app_login.side_effect = GameNotRunningError('10001')
                    with self.assertRaises(SystemExit) as error:
                        runner.loop()
                self.assertEqual(error.exception.code, 1)
                self.assertEqual(runner.failure_record, {'RedeemCode': 3})
                self.assertEqual(action.call_count, 3)
                self.assertEqual(login.return_value.handle_app_login.call_count, 3 if disconnected else 0)
                self.assertEqual(runner.execution_progress.completed, 0)
                self.notify.assert_called_once()

    def test_session_loss_restarts_safe_command_from_a_fresh_screenshot(self):
        for scheduled in (False, True):
            with self.subTest(scheduled=scheduled), patch('tasks.login.login.Login') as login:
                runner = self.runner()
                runner._scheduler_active = scheduled
                runner.device.app_is_running = Mock(return_value=True)
                order = []
                runner.device.screenshot.side_effect = partial(order.append, 'screenshot')
                login.return_value.handle_app_login.side_effect = partial(order.append, 'login')

                def read_data(order=order):
                    if 'login' not in order:
                        order.append('old task')
                        try:
                            raise SessionInterrupted('disconnected')
                        finally:
                            order.append('old task exited')
                    order.append('new task')
                    return True

                runner.data_update = read_data
                self.assertTrue(runner.run('data_update'))
                self.assertEqual(order, ['screenshot', 'old task', 'old task exited', 'login',
                                         'screenshot', 'new task'])
                login.return_value.app_start.assert_not_called()
                runner.device.click_record_clear.assert_called_once_with()
                runner.device.stuck_record_clear.assert_called_once_with()
                runner.config.task_call.assert_not_called()
                runner.config.task_delay.assert_not_called()

    def test_session_loss_requires_permission_to_replay_an_unconfirmed_action(self):
        for command, custom, retry, expected_calls in (
            ('store', False, None, 1),
            ('data_update', True, None, 1),
            ('gacha', False, None, 2),
            ('store', False, True, 2),
            ('mission_reward', False, False, 1),
        ):
            with self.subTest(command=command, custom=custom, retry=retry), patch('tasks.login.login.Login') as login:
                runner = self.runner()
                runner.device.app_is_running = Mock(return_value=False)
                action = Mock(side_effect=[SessionInterrupted('disconnected', retry_task=retry), True])
                if custom:
                    result = run_with_session_recovery(runner, command, action)
                else:
                    setattr(runner, command, action)
                    result = runner.run(command)
                self.assertIs(result, expected_calls == 2)
                self.assertEqual(action.call_count, expected_calls)
                login.return_value.app_start.assert_called_once_with()
                login.return_value.handle_app_login.assert_not_called()
                runner.config.task_call.assert_not_called()
                runner.config.task_delay.assert_not_called()

    def test_session_recovery_failure_keeps_maintenance_schedule_and_never_queues_another_restart(self):
        for login_error in (TaskEnd('maintenance'), GameNotRunningError('10001'), SessionInterrupted('title')):
            with self.subTest(login_error=type(login_error)), patch('tasks.login.login.Login') as login:
                runner = self.runner()
                runner._scheduler_active = True
                runner.device.app_is_running = Mock(return_value=True)
                runner.data_update = Mock(side_effect=SessionInterrupted('disconnect'))
                next_run = datetime.now() + timedelta(minutes=30) if isinstance(login_error, TaskEnd) else None
                runner.config.cross_get.return_value = next_run
                login.return_value.handle_app_login.side_effect = login_error
                self.assertFalse(runner.run('data_update'))
                runner.data_update.assert_called_once_with()
                login.return_value.handle_app_login.assert_called_once_with()
                runner.config.task_call.assert_not_called()
                if next_run is None:
                    runner.config.task_delay.assert_called_once_with(success=False, task='DataUpdate')
                else:
                    runner.config.task_delay.assert_not_called()

    def test_nested_payment_and_reentered_command_share_one_login_attempt(self):
        for local_recovery in (False, True):
            with self.subTest(local_recovery=local_recovery), patch('tasks.login.login.Login') as login:
                runner = self.runner()
                runner.device.app_is_running = Mock(return_value=True)

                def disconnect(local_recovery=local_recovery, runner=runner):
                    if local_recovery:
                        with session_recovery_scope():
                            recover_session(runner.config, runner.device)
                    raise SessionInterrupted('again')

                runner.data_update = Mock(side_effect=disconnect)
                self.assertFalse(runner.run('data_update'))
                self.assertEqual(runner.data_update.call_count, 1 if local_recovery else 2)
                login.return_value.handle_app_login.assert_called_once_with()
                runner.config.task_call.assert_not_called()
                self.events.publish_progress.assert_called_with(
                    'offline-test', 'error', completed=0, total=1, task='',
                )
                # A later dispatch has its own budget. A bare helper call must
                # not allocate one, or a direct transaction loop could spin.
                with self.assertRaises(SessionRecoveryFailed):
                    recover_session(runner.config, runner.device)
                runner.data_update.side_effect = [SessionInterrupted('new dispatch'), True]
                self.assertTrue(runner.run('data_update'))
                self.assertEqual(login.return_value.handle_app_login.call_count, 2)

    def test_task_details_are_scoped_to_the_current_command(self):
        runner = self.runner()
        runner._scheduler_active = True
        runner.execution_progress.update_pending(['SecretShop', 'Mail'])
        runner.execution_progress.start_task('SecretShop')

        def shop():
            report_task_progress('Episode', stages=(3, None))
            report_task_progress('SecretShop', refreshes=(2, 10))
            report_task_progress('SecretShop', refreshes=(2, 10))

        runner.secret_shop = shop
        self.assertTrue(runner.run('secret_shop'))
        report_task_progress('SecretShop', refreshes=(3, 10))
        details = [kwargs['task_detail'] for _, kwargs in self.events.publish_progress.call_args_list
                   if 'task_detail' in kwargs]
        self.assertEqual(details, [{'standalone': False, 'metrics': {'refreshes': (2, 10)}}])
        runner.execution_progress.start_task('Mail')
        self.events.publish_progress.assert_called_with('offline-test', 'running', completed=0, total=2, task='Mail')

    def test_custom_tool_keeps_last_detail_when_it_stops_early(self):
        def tower(_config_name):
            report_task_progress('AutomatonTower', floor=(18, None))
            return False

        with patch('module.execution_progress.runtime_events', self.events):
            self.assertFalse(run_tool_with_progress('offline-test', 'AutomatonTower', tower))
        self.events.publish_progress.assert_called_with(
            'offline-test', 'stopped', completed=0, total=1, task='AutomatonTower',
            task_detail={'standalone': True, 'metrics': {'floor': (18, None)}},
        )

    def test_registered_game_tools_recover_without_replaying_a_manual_batch(self):
        from module.webui.submodule.utils import get_tool_runner

        for name, module_path in (
            ('BuyPenguins', 'tasks.sanctuary.buy_penguins'),
            ('DimensionalExploration', 'tasks.dimensional_exploration.dimensional_exploration'),
            ('AutomatonTower', 'tasks.automaton_tower.automaton_tower'),
        ):
            with self.subTest(tool=name):
                run_tool = get_tool_runner(name)
                with (
                    patch(f'{run_tool.__module__}.AzurLaneConfig') as config,
                    patch('module.device.device.Device') as device,
                    patch(f'{module_path}.{name}') as implementation,
                    patch('tasks.login.login.Login') as login,
                ):
                    device.return_value.app_is_running.return_value = True
                    task = implementation.return_value
                    task.config, task.device = config.return_value, device.return_value
                    task.run.side_effect = SessionInterrupted('server connection lost')
                    self.assertIs(run_tool('offline-test'), False)
                    task.run.assert_called_once_with()
                    device.assert_called_once_with(config=config.return_value)
                    login.assert_called_once_with(config.return_value, device=device.return_value)
                    login.return_value.handle_app_login.assert_called_once_with()
                    config.return_value.task_delay.assert_not_called()

    def test_standalone_fatal_error_and_keyboard_interrupt_do_not_claim_completion(self):
        for ending, propagated, state in (
            (ScriptError('offline failure'), SystemExit, 'error'),
            (KeyboardInterrupt(), KeyboardInterrupt, 'stopped'),
        ):
            with self.subTest(state=state):
                self.events.reset_mock()
                self.notify.reset_mock()
                runner = self.runner()
                runner.mail = Mock(side_effect=ending)
                with self.assertRaises(propagated) as error:
                    runner.run('mail')
                self.events.publish_progress.assert_called_with(
                    'offline-test', state, completed=0, total=1, task='',
                )
                states = [args[1] for args, _ in self.events.publish_progress.call_args_list]
                self.assertNotIn('completed', states)
                if state == 'error':
                    self.assertEqual(error.exception.code, 1)
                    self.notify.assert_called_once()
                    self.assertTrue(self.notify.call_args.kwargs['system_notification'])
                    runner.save_error_log.assert_called_once_with()
                else:
                    self.notify.assert_not_called()
                    runner.save_error_log.assert_not_called()

    def test_scheduler_skips_initial_restart_retries_then_announces_completed_batch(self):
        runner = self.runner()
        runner.restart = Mock()
        runner.mail = Mock(side_effect=[HandledError('offline retry'), None])
        runner.wait_until = Mock(side_effect=KeyboardInterrupt())
        now = datetime(2026, 10, 15, tzinfo=timezone.utc)
        scheduler_clock = self.stack.enter_context(patch('module.alas.datetime'))
        scheduler_clock.now.return_value = now
        due = now - timedelta(days=1)
        restart = SimpleNamespace(command='Restart', next_run=due)
        mail = SimpleNamespace(command='Mail', next_run=due)
        future_mail = SimpleNamespace(command='Mail', next_run=due + timedelta(days=2))
        schedule = iter((
            (restart, [restart, mail]),
            (mail, [mail]),
            (mail, [mail]),
            (future_mail, []),
        ))

        def next_task():
            task, pending = next(schedule)
            runner.config.pending_task = pending
            return task

        runner.config.get_next.side_effect = next_task
        with self.assertRaises(KeyboardInterrupt):
            runner.loop()
        runner.restart.assert_not_called()
        runner.config.task_delay.assert_called_once_with(server_update=True)
        self.assertEqual(runner.mail.call_count, 2)
        self.assertEqual(runner.device.screenshot.call_count, 2)
        runner.checker.check_now.assert_called_once_with()
        self.assertEqual(runner.failure_record, {'Mail': 0})
        self.assertFalse(runner._scheduler_active)
        self.assertFalse(runner.is_first_task)
        self.notify.assert_not_called()
        runner.wait_until.assert_called_once_with(future_mail.next_run)
        calls = self.events.publish_progress.call_args_list
        self.assertTrue(all(kwargs['task'] != 'Restart' for _, kwargs in calls))
        self.assertTrue(all(kwargs['total'] in (None, 1) for _, kwargs in calls))
        self.assertIn(call('offline-test', 'running', completed=0, total=1, task='Mail'), calls)
        self.assertIn(call('offline-test', 'running', completed=1, total=1, task='Mail'), calls)
        self.assertIn(call('offline-test', 'waiting', completed=0, total=None, task=''), calls)
        self.events.publish_progress.assert_called_with(
            'offline-test', 'stopped', completed=0, total=None, task='',
        )

    def test_completed_batch_with_system_switch_off_does_not_send_remote_completion(self):
        runner = self.runner()
        runner.config.Error_SystemNotification = False
        runner.execution_progress.update_pending(['Mail'])
        runner.execution_progress.start_task('Mail')
        runner.execution_progress.finish_task('Mail', True)
        now = datetime(2026, 10, 18, tzinfo=timezone.utc)
        scheduler_clock = self.stack.enter_context(patch('module.alas.datetime'))
        scheduler_clock.now.return_value = now
        runner.config.get_next.return_value = SimpleNamespace(
            command='Mail', next_run=now - timedelta(days=1),
        )
        runner.get_next_task()
        self.notify.assert_not_called()
