"""Session delivery regressions using mocked browser and runtime event boundaries."""

import os
import queue
import unittest
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timedelta
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pywebio.exceptions import SessionClosedException

from module.game_info.catalog import GamePeriod
from module.webui import activity_calendar
from module.webui.runtime_ui import RuntimeUI, put_system_notification_settings
from tests.support.control_harness import ControlHarness


class RuntimeUITests(unittest.TestCase):
    def setUp(self):
        self.start_patch('lang.LANG', new='zh-CN')
        self.gui = SimpleNamespace(alas_name="test-aes", alive=True)
        self.ui = RuntimeUI(self.gui)
        self.events = self.start_patch("runtime_events")
        self.events.register_client.return_value = True
        self.events.get_progress.return_value = {
            "config_name": "test-aes", "state": "running", "completed": 1,
            "total": 3, "task": "Mail", "updated_at": 1,
        }
        self.events.poll_notifications.return_value = [{"id": "1", "title": "Test", "content": "Body"}]
        self.evaluate = self.start_patch("eval_js", return_value="browser")
        self.run_script = self.start_patch("run_js")
        output = patch("pywebio.output.send_msg")
        self.addCleanup(output.stop)
        self.toast = output.start()

    def start_patch(self, name, **kwargs):
        patcher = patch(f"module.webui.runtime_ui.{name}", **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_poll_registers_live_receiver_and_delivers_progress_and_notifications(self):
        self.ui.poll()
        self.events.register_client.assert_called_once_with(self.ui.client_id, kind="browser")
        self.events.poll_notifications.assert_called_once_with(self.ui.client_id)
        payload = self.run_script.call_args.kwargs
        self.assertEqual(payload["progress"]["completed"], 1)
        self.assertEqual(payload["progress"]["total"], 3)
        self.assertEqual(payload["notifications"][0]["id"], "1")

    def test_revoked_permission_unregisters_and_does_not_consume_notifications(self):
        self.ui.poll()
        self.events.reset_mock()
        self.evaluate.return_value = None
        self.ui.poll()
        self.events.unregister_client.assert_called_once_with(self.ui.client_id)
        self.events.poll_notifications.assert_not_called()
        self.assertFalse(self.ui.registered)
        self.assertEqual(self.run_script.call_args.kwargs["notifications"], [])

    def test_home_page_preserves_selected_config_but_explicit_instance_switch_updates_it(self):
        self.ui.poll()
        self.gui.alas_name = ""
        self.ui.poll()
        self.events.get_progress.assert_called_with("test-aes")
        self.gui.alas_name = "second-test-aes"
        self.ui.poll()
        self.events.get_progress.assert_called_with("second-test-aes")

    def test_disconnect_releases_receiver_and_subsequent_polls_are_inactive(self):
        self.ui.poll()
        self.events.reset_mock()
        self.evaluate.side_effect = SessionClosedException()
        self.ui.poll()
        self.events.unregister_client.assert_called_once_with(self.ui.client_id)
        self.assertTrue(self.ui.closed)
        self.events.reset_mock()
        self.ui.poll()
        self.events.register_client.assert_not_called()
        self.events.get_progress.assert_not_called()

    def test_runtime_task_is_not_removed_by_page_navigation(self):
        self.gui.task_handler = Mock()
        with patch("module.webui.runtime_ui.defer_call") as defer:
            self.ui.start()
        self.gui.task_handler.add.assert_called_once_with(self.ui.poll, 2, pending_delete=False)
        defer.assert_called_once_with(self.ui.stop)
        self.run_script.assert_called_once()

    def test_test_notification_refreshes_permission_and_only_reports_queueing(self):
        self.events.notify.return_value = True
        self.assertTrue(self.ui.send_test_notification())
        self.evaluate.assert_called_once()
        self.events.register_client.assert_called_once_with(self.ui.client_id, kind="browser")
        self.events.notify.assert_called_once()
        message = self.toast.call_args.kwargs
        self.assertEqual(message["cmd"], "toast")
        self.assertEqual(message["spec"]["position"], "right")
        self.assertIn("已排队", message["spec"]["content"])
        self.assertNotIn("已显示", message["spec"]["content"])

    def test_test_notification_without_permission_does_not_queue_or_request_permission(self):
        self.evaluate.return_value = None
        self.assertFalse(self.ui.send_test_notification())
        self.events.register_client.assert_not_called()
        self.events.notify.assert_not_called()
        spec = self.toast.call_args.kwargs["spec"]
        self.assertEqual(spec["position"], "right")
        self.assertIn("尚未启用", spec["content"])

    def test_test_notification_queue_failure_does_not_claim_success(self):
        self.events.notify.return_value = False
        self.assertFalse(self.ui.send_test_notification())
        spec = self.toast.call_args.kwargs["spec"]
        self.assertEqual(spec["position"], "right")
        self.assertEqual(spec["color"], "warning")
        self.assertNotIn("已排队", spec["content"])

    def test_idle_panel_is_scoped_to_the_owner_and_config(self):
        from module.webui.runtime_ui import put_idle_helpers

        now = datetime.now().replace(microsecond=0)
        daily = SimpleNamespace(command="SpecialActivity", next_run=now + timedelta(hours=6))
        mail = SimpleNamespace(command="Mail", next_run=now + timedelta(minutes=15))
        jobs = [mail, daily]
        check = now + timedelta(minutes=2)
        item = {"owner": daily.command, "state": "waiting", "mode": "smart", "check_at": check.timestamp()}
        detail = {"idle_tasks": {"idle_artena_forge": item}}
        progress = {"config_name": "one", "state": "waiting", "task_detail": detail}
        self.ui._update_schedule(progress)
        queue, active = self.ui.overview_tasks("one", jobs, [])
        self.assertEqual([(job.command, job.next_run) for job in queue], [(daily.command, check), ("Mail", mail.next_run)])
        self.assertEqual(active, [])
        self.assertEqual(self.ui.overview_tasks("other", jobs, []), (jobs, []))
        self.assertEqual(daily.next_run, now + timedelta(hours=6))
        item["check_at"] = (daily.next_run + timedelta(minutes=1)).timestamp()
        self.ui._update_schedule(progress)
        self.assertEqual(self.ui.overview_tasks("one", jobs, []), (jobs, []))
        item["state"] = "forging"
        self.ui._update_schedule(progress)
        self.assertEqual(self.ui.overview_tasks("one", jobs, []), ([mail], [daily]))
        item["started_at"] = now.timestamp()
        self.ui._update_schedule(progress)
        queue, running = self.ui.overview_tasks("one", jobs, [])
        self.assertEqual(queue, [mail])
        self.assertEqual([(job.command, job.next_run) for job in running], [(daily.command, now)])
        self.assertEqual(self.ui.overview_tasks("other", jobs, []), (jobs, []))
        item["state"] = "yielding"
        self.ui._update_schedule(progress)
        self.assertEqual(self.ui.overview_tasks("one", jobs, []), (queue, running))
        progress["state"] = "stopped"
        self.ui._update_schedule(progress)
        self.assertEqual(self.ui.overview_tasks("one", jobs, []), (jobs, []))
        with patch("module.webui.runtime_ui.put_html") as mount:
            put_idle_helpers("one", "Mail")
            mount.assert_not_called()
            put_idle_helpers('one"two', "SpecialActivity")
            mount.assert_called_once()
            panel = mount.call_args.args[0]
            self.assertIn('data-config="one&quot;two"', panel)
            self.assertIn('data-aes-idle="idle_artena_forge"', panel)
            self.assertIn('data-label="铁匠铺"', panel)

    def test_missing_progress_clears_previous_runtime_display(self):
        self.events.get_progress.return_value = None
        self.ui.poll()
        progress = self.run_script.call_args.kwargs["progress"]
        self.assertEqual(progress["state"], "stopped")
        self.assertIsNone(progress["total"])

    def test_system_settings_never_overwrite_remote_config_or_select_a_provider(self):
        self.gui._save_config = Mock()
        self.gui.runtime_ui = Mock()
        with patch('module.webui.runtime_ui.put_scope') as scope, \
                patch('module.webui.runtime_ui.put_html') as mount, \
                patch('module.webui.runtime_ui.put_button') as button:
            put_system_notification_settings(self.gui, 'Alas')
        self.gui._save_config.assert_not_called()
        scope.assert_called_once_with('system-notification-controls', [mount.return_value, button.return_value])
        self.assertIn('data-aes-notification-control', mount.call_args.args[0])
        button.assert_called_once()
        self.assertEqual(button.call_args.args[0], '发送测试通知')
        button.call_args.kwargs['onclick']()
        self.gui.runtime_ui.send_test_notification.assert_called_once_with()


class OverviewNavigationUITests(unittest.TestCase):
    def setUp(self):
        from module.webui.utils import WebIOTaskHandler

        with (patch('module.webui.config.DeployConfig.read'),
              patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui import app

        self.app = app
        self.gui = app.AlasGUI.__new__(app.AlasGUI)
        self.handler = self.gui.task_handler = WebIOTaskHandler()
        self.gui.page = 'Overview'
        self.gui.scope = {}
        self.gui.alive = True
        self.gui.visible = True
        self.gui.alas_name = 'first'
        self.gui.alas = Mock(alive=False)
        self.gui.alas_config = Mock(pending_task=[], waiting_task=[])
        self.gui.ALAS_STORED = {}
        self.gui.runtime_ui = RuntimeUI(self.gui)
        self.gui.set_title = Mock()
        self.gui.active_button = Mock()
        self.gui.collapse_menu = Mock()

    def test_session_poll_waits_until_overview_controls_are_mounted(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        waiting = Event()
        events = []
        lock = self.handler.render_lock

        class ObservedLock:
            def __enter__(self):
                # Signal actual contention, not just the start of a worker
                # that might not run until after mounting has completed.
                if not lock.acquire(blocking=False):
                    waiting.set()
                    lock.acquire()

            def __exit__(self, *exc):
                lock.release()

        def poll():
            self.gui.runtime_ui._update_schedule({'config_name': 'first', 'state': 'stopped'})

        self.handler.render_lock = ObservedLock()
        self.handler.add(poll, 2)
        self.gui.alas_config.load.side_effect = lambda: events.append('refresh')
        self.gui._start_log_updates = lambda log: events.append('mounted')
        refresh = None

        def clear_content(**kwargs):
            # init_menu has cleared the previous page, but no child scope exists yet.
            nonlocal refresh
            refresh = pool.submit(self.handler._run_task, self.handler.get_task('poll'))
            self.assertTrue(waiting.wait(3))

        self.gui.init_menu = clear_content
        with (patch('pywebio.output.set_scope'), patch('pywebio.output.send_msg'),
              patch('pywebio.output.get_current_session') as session,
              patch.multiple(self.app, clear=Mock(), put_scope=Mock(), put_text=Mock(), put_html=Mock(),
                             RichLog=Mock(), t=str),
              ThreadPoolExecutor(max_workers=1) as pool):
            session.return_value.pop_scope.return_value = 'content'
            self.gui.alas_overview()
            refresh.result(timeout=3)
        self.assertEqual(events, ['mounted', 'refresh'])
        self.assertIn('pending_task', self.gui.scope)

    def test_pending_browser_reply_does_not_block_navigation_or_revive_overview(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        requested = Event()
        reply = Event()

        def wait_for_browser(_script):
            requested.set()
            reply.wait(5)

        self.handler.add(self.gui.runtime_ui.poll, 2)
        with (patch('module.webui.runtime_ui.eval_js', side_effect=wait_for_browser),
              patch('module.webui.runtime_ui.run_js') as update,
              patch('module.webui.runtime_ui.runtime_events') as runtime,
              patch('module.webui.base.clear'),
              patch.multiple(self.app, t=str, use_scope=nullcontext, put_activity_calendar=Mock()),
              ThreadPoolExecutor(max_workers=2) as pool):
            runtime.get_progress.return_value = None
            poll = pool.submit(self.handler._run_task, self.handler.get_task('poll'))
            try:
                self.assertTrue(requested.wait(3))
                pool.submit(self.gui.dev_activity_calendar).result(timeout=3)
                self.assertEqual(self.gui.page, self.app.ACTIVITY_CALENDAR_PAGE)
            finally:
                reply.set()
            poll.result(timeout=3)
            update.assert_called_once()
        self.gui.alas_config.load.assert_not_called()
        self.assertNotIn('pending_task', self.gui.scope)

    def scheduler_click(self, task=None):
        with (patch.object(self.app, 't', str), patch('module.webui.widgets.clear'),
              patch('module.webui.widgets.put_button') as button):
            self.gui._scheduler_button(task).switch()
        return button.call_args.kwargs['onclick']

    def select_second_profile(self):
        with self.handler.render_lock:
            self.handler.remove_pending_task()
            self.gui.alas_name = 'second'
            self.gui.alas = Mock(alive=False)

    def test_queued_scheduler_and_tool_clicks_cannot_control_another_profile(self):
        first = self.gui.alas
        clicks = [self.scheduler_click(), self.scheduler_click('Mail')]
        first.alive = True
        clicks.extend([self.scheduler_click(), self.scheduler_click('Mail')])
        self.select_second_profile()
        with patch.object(self.app, 'alas_instance', return_value=['first', 'second']):
            for click in clicks:
                click()
            for manager in (first, self.gui.alas):
                manager.start.assert_not_called()
                manager.stop.assert_not_called()
            self.scheduler_click()()
            self.gui.alas.start.assert_called_once_with(None, self.app.updater.event)
            self.gui.alas.alive = True
            self.scheduler_click()()
            self.gui.alas.stop.assert_called_once_with()

    def test_profile_switch_during_start_validation_cancels_old_click(self):
        from concurrent.futures import ThreadPoolExecutor

        first = self.gui.alas

        def check_profiles(**kwargs):
            pool.submit(self.select_second_profile).result(timeout=3)
            return ['first', 'second']

        with (ThreadPoolExecutor(max_workers=1) as pool,
              patch.object(self.app, 'alas_instance', side_effect=check_profiles)):
            self.scheduler_click()()
        self.assertEqual(self.gui.alas_name, 'second')
        first.start.assert_not_called()
        self.gui.alas.start.assert_not_called()

    def test_retired_button_tasks_cannot_update_reopened_overview(self):
        calls = []

        def register_buttons(owner):
            for name in ('scheduler_btn', 'log_scroll_btn'):
                def update(name=name):
                    calls.append((owner, name))
                self.handler.add(update, 1, pending_delete=True)

        register_buttons('old')
        selected = self.handler.tasks[:]
        self.handler.remove_pending_task()
        register_buttons('new')
        for task in selected + self.handler.tasks:
            self.handler._run_task(task)
        self.assertEqual(calls, [('new', 'scheduler_btn'), ('new', 'log_scroll_btn')])

    def test_slow_poll_does_not_delay_new_page_buttons(self):
        def refresh():
            pass

        def poll():
            clock.time.return_value = 101
            self.handler.remove_pending_task()
            self.handler.add(refresh, 1, pending_delete=True)
            clock.time.return_value = 102

        with patch('module.webui.utils.time') as clock:
            clock.time.return_value = 100
            self.handler.add(poll, 2)
            self.handler.add(refresh, 15)
            self.handler.add(refresh, 1, pending_delete=True)
            selected, persistent, retired = self.handler.tasks
            self.handler._run_task(selected)

        self.assertEqual(selected.next_run, 104)
        self.assertEqual(persistent.next_run, 102)
        self.assertNotIn(retired, self.handler.tasks)
        self.assertEqual(self.handler.pending_remove_tasks[0].next_run, 101)

    def test_overview_refresh_after_navigation_does_not_recreate_task_lists(self):
        self.gui.page = 'Mail'
        self.gui.alas_update_overview_task()
        self.gui.alas_config.load.assert_not_called()


class ActivityCalendarUITests(unittest.TestCase):
    def test_shows_each_server_and_moves_events_to_history_at_exact_end(self):
        now = datetime.fromisoformat("2026-12-04T12:00:00+08:00")
        hour = timedelta(hours=1)
        upcoming_end = now + timedelta(days=14)
        periods = (
            GamePeriod("ending", "activity", "结束活动", "OVERSEA", now - hour, now, {}, "test"),
            GamePeriod("starting", "activity", "<开放活动>", "CN", now, now + hour, {}, "test"),
            GamePeriod("upcoming", "activity", "预告活动", "OVERSEA", now + hour, upcoming_end, {}, "test", inferred=True),
        )
        with (patch.object(activity_calendar, "aware_time", return_value=now),
              patch.object(activity_calendar, "load_info", return_value=SimpleNamespace(periods=periods)),
              patch.object(activity_calendar, "put_html") as render,
              patch.object(activity_calendar, "t", side_effect=lambda key: key.rsplit(".", 1)[-1])):
            activity_calendar.put_activity_calendar()

        chart, history = render.call_args.args[0].split("<details>")
        self.assertIn("<h3>CN</h3>", chart)
        self.assertIn("<h3>OVERSEA</h3>", chart)
        self.assertIn("&lt;开放活动&gt;", chart)
        self.assertIn('class="aes-calendar-bar ongoing"', chart)
        self.assertIn('class="aes-calendar-bar upcoming"', chart)
        self.assertIn("预告活动", chart)
        self.assertIn("Estimated", chart)
        self.assertIn("<span>12/18</span></span></div>", chart)
        self.assertNotIn("结束活动", chart)
        self.assertIn("结束活动", history)
        self.assertIn('datetime="2026-12-04T12:00:00+08:00"', history)

        end = now + timedelta(days=10)
        target = GamePeriod("forge", "artena_idle_forge", "铁匠铺", "CN", now, end, {"grace_days": 7}, "test")
        cutoff = now + timedelta(days=3)
        with patch.object(activity_calendar, "t", side_effect=lambda key: key.rsplit(".", 1)[-1]):
            before = activity_calendar._timeline([target], now)
            self.assertIn('class="aes-calendar-bar ongoing before-grace"', before)
            self.assertIn('class="aes-calendar-bar grace"', before)
            self.assertIn("GraceForge", before)
            self.assertIn("Ongoing", before)
            self.assertIn(f'datetime="{cutoff.isoformat()}"', before)
            boundary = activity_calendar._timeline([target], cutoff)
            self.assertIn(" · Grace</span>", boundary)
            self.assertNotIn("Ongoing", boundary)
            tail = activity_calendar._timeline([target], cutoff + timedelta(days=1))
            self.assertNotIn("before-grace", tail)
            self.assertIn('class="aes-calendar-bar grace" style="left:0.000%;', tail)
            self.assertNotIn("width:-", tail)

    def test_unreadable_calendar_shows_warning(self):
        with (patch.object(activity_calendar, "load_info", side_effect=ValueError("Invalid event data")),
              patch.object(activity_calendar, "put_warning") as warning,
              patch.object(activity_calendar, "put_html") as render):
            activity_calendar.put_activity_calendar()

        warning.assert_called_once_with(activity_calendar.t("Gui.ActivityCalendar.Unavailable"))
        render.assert_not_called()


class MaterialSelectUITests(unittest.TestCase):
    MATERIAL_PATH = 'Combat.Combat.Episode4Material'
    MATERIAL_PIN = 'Combat_Combat_Episode4Material'
    GROWTH_MATERIALS = frozenset({'HEART_OF_THE_WOODS', 'BREATH_OF_KARMA', 'FROZEN_SEED', 'TRACES_OF_BRILLIANCE'})

    def setUp(self):
        from module.config.config_updater import ConfigUpdater

        # Import the production GUI without loading deployment settings or
        # installing browser executors. Profiles and sessions stay synthetic.
        with (patch('module.webui.config.DeployConfig.read'),
              patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui.app import AlasGUI

        self.gui_type = AlasGUI
        self.gui = AlasGUI.__new__(AlasGUI)
        self.updater = ConfigUpdater()
        self.gui.ALAS_ARGS = deepcopy(self.updater.args)
        self.gui.alas_config = self.updater
        self.gui.alas_name = 'synthetic'
        self.config = {'Combat': {'Combat': {
            'Domain': 'Episode4', 'EpisodeNumber': 4,
            'Episode4Material': 'BREATH_OF_KARMA', 'FastCombatCount': 10,
        }}}
        self.gui.alas_config_hidden = self.updater.get_hidden_args(self.config)
        self.gui.alas_select_options = self.updater.get_select_options(self.config)
        for name in ('pin_remove_invalid_mark', 'pin_set_invalid_mark',
                     'pin_set_hidden_arg', 'pin_remove_hidden_arg'):
            setattr(self.gui, name, Mock())
        self.updater.read_file = Mock(side_effect=lambda name, **kwargs: deepcopy(self.config))
        self.updater.write_file = Mock(side_effect=self.store_config)
        self.start_patch('module.config.config_updater.config_file_lock', return_value=nullcontext())
        self.start_patch('module.webui.app.t', side_effect=self.translate)
        self.start_patch('module.webui.app.pin', new={})
        self.start_patch('module.webui.app.toast')
        self.start_patch('module.webui.app.filepath_config', return_value='synthetic-profile.json')
        self.pin_update = self.start_patch('module.webui.app.pin_update')
        self.errors = self.start_patch('module.webui.app.logger.exception')

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    @staticmethod
    def translate(key, *args):
        if key == 'Gui.Text.SelectUnavailable':
            return '当前篇章不支持，请重新选择'
        return key

    def store_config(self, name, config, mod_name='alas'):
        self.config = deepcopy(config)

    def render_material(self):
        output = Mock(spec=['spec', 'style', 'show'])
        output.spec = {}
        output.style.return_value = output
        group = {name: deepcopy(self.gui.ALAS_ARGS['Combat']['Combat'][name])
                 for name in ('Domain', 'EpisodeNumber', 'Episode4Material')}
        # set_group is shared by ordinary settings and daemon settings. Call
        # its real body and widget builder; only the browser boundary is mocked.
        with (patch('module.webui.app.use_scope', side_effect=lambda *args, **kwargs: nullcontext()),
              patch('module.webui.app.put_text'), patch('module.webui.app.put_html'),
              patch('module.webui.widgets.get_title_help'),
              patch('module.webui.widgets.put_scope', return_value=output),
              patch('module.webui.widgets.put_select', return_value=output) as select):
            self.assertEqual(unwrap(self.gui_type.set_group)(self.gui, ['Combat'], group, self.config, 'Combat'), 3)
        calls = {call.kwargs['name']: call.kwargs for call in select.call_args_list}
        return calls[self.MATERIAL_PIN]

    def save(self, changes):
        self.gui._save_config(changes, 'synthetic', self.updater)
        self.errors.assert_not_called()
        self.updater.write_file.assert_called()

    @staticmethod
    def selected(options):
        return [option for option in options if option.get('selected')]

    def test_first_render_filters_material_candidates_for_selected_episode(self):
        all_options = deepcopy(self.gui.ALAS_ARGS['Combat']['Combat']['Episode4Material']['option'])
        for episode, expected_count in ((1, 6), (2, 12), (3, 12), (4, 16), (5, 12)):
            with self.subTest(episode=episode):
                self.config['Combat']['Combat'].update(EpisodeNumber=episode, Episode4Material='CATALYST_RARE_OATH')
                rendered = self.render_material()
                choices = rendered['options']
                values = [item['value'] for item in choices]
                self.assertEqual(len(values), expected_count)
                self.assertFalse(any(item.get('disabled') for item in choices))
                self.assertEqual([item['value'] for item in self.selected(choices)], ['CATALYST_RARE_OATH'])
                if episode == 1:
                    self.assertTrue(all(value.startswith('CATALYST_RARE_') for value in values))
                elif episode != 4:
                    self.assertFalse(self.GROWTH_MATERIALS.intersection(values))
                else:
                    self.assertEqual(set(values[-4:]), self.GROWTH_MATERIALS)
                self.assertEqual(self.gui.ALAS_ARGS['Combat']['Combat']['Episode4Material']['option'], all_options)
        self.updater.write_file.assert_not_called()

    def test_first_render_preserves_unavailable_material_as_disabled_selection(self):
        self.config['Combat']['Combat']['EpisodeNumber'] = 2
        before = deepcopy(self.config)
        rendered = self.render_material()
        selected = self.selected(rendered['options'])
        self.assertEqual(selected, [{
            'label': '当前篇章不支持，请重新选择', 'value': 'BREATH_OF_KARMA',
            'selected': True, 'disabled': True,
        }])
        self.assertEqual(rendered['value'], 'BREATH_OF_KARMA')
        enabled = [item['value'] for item in rendered['options'] if not item.get('disabled')]
        self.assertEqual(len(enabled), 12)
        self.assertFalse(self.GROWTH_MATERIALS.intersection(enabled))
        self.assertEqual(self.config, before)
        self.updater.write_file.assert_not_called()

    def test_saving_episode_refreshes_candidates_and_restores_fourth_episode(self):
        self.save({'Combat.Combat.EpisodeNumber': 2})
        self.pin_update.assert_called_once()
        self.assertEqual(self.pin_update.call_args.args, (self.MATERIAL_PIN,))
        update = self.pin_update.call_args.kwargs
        self.assertEqual(update['value'], 'BREATH_OF_KARMA')
        self.assertEqual([item['value'] for item in self.selected(update['options'])], ['BREATH_OF_KARMA'])
        self.assertTrue(self.selected(update['options'])[0]['disabled'])
        enabled = [item for item in update['options'] if not item.get('disabled')]
        self.assertEqual(len(enabled), 12)
        self.assertEqual(self.config['Combat']['Combat']['Episode4Material'], 'BREATH_OF_KARMA')

        self.pin_update.reset_mock()
        self.save({'Combat.Combat.EpisodeNumber': 4})
        self.pin_update.assert_called_once()
        update = self.pin_update.call_args.kwargs
        self.assertEqual(len(update['options']), 16)
        self.assertFalse(any(item.get('disabled') for item in update['options']))
        self.assertEqual([item['value'] for item in self.selected(update['options'])], ['BREATH_OF_KARMA'])
        self.assertEqual(update['value'], 'BREATH_OF_KARMA')
        self.assertEqual(self.config['Combat']['Combat']['Episode4Material'], 'BREATH_OF_KARMA')

    def test_saving_material_clears_placeholder_and_unrelated_save_does_not_refresh(self):
        self.config['Combat']['Combat']['EpisodeNumber'] = 2
        self.save({self.MATERIAL_PATH: 'CATALYST_RARE_OATH'})
        self.pin_update.assert_called_once()
        update = self.pin_update.call_args.kwargs
        self.assertEqual(update['value'], 'CATALYST_RARE_OATH')
        self.assertEqual(len(update['options']), 12)
        self.assertFalse(any(item.get('disabled') for item in update['options']))
        self.assertEqual([item['value'] for item in self.selected(update['options'])], ['CATALYST_RARE_OATH'])

        self.pin_update.reset_mock()
        self.save({'Combat.Combat.FastCombatCount': 3})
        self.pin_update.assert_not_called()
        self.assertEqual(self.config['Combat']['Combat']['Episode4Material'], 'CATALYST_RARE_OATH')
        self.assertEqual(self.config['Combat']['Combat']['FastCombatCount'], 3)

    def test_pending_edits_keep_the_profile_that_registered_the_pin(self):
        from module.config.config_updater import ConfigUpdater

        field = 'Combat.Combat.FastCombatCount'
        self.updater.config_name = self.gui.alas_name
        self.gui.modified_config_queue = queue.Queue()
        listen = self.start_patch('module.webui.app.pin_on_change')
        self.start_patch('module.webui.app.get_alas_config_listen_path', return_value=[field.split('.')])
        self.gui._init_alas_config_watcher()
        first_edit = listen.call_args.kwargs['onchange']

        second = ConfigUpdater()
        second.config_name = 'other'
        second.read_file = Mock(return_value=deepcopy(self.config))
        second.write_file = Mock()
        self.gui.alas_config = second
        self.gui.alas_name = second.config_name
        self.gui._init_alas_config_watcher()
        self.assertTrue(all(call.kwargs['clear'] for call in listen.call_args_list))
        second_edit = listen.call_args.kwargs['onchange']
        first_edit(1)
        second_edit(2)
        first_edit(3)  # A delayed event from the original form, after switching.
        self.gui.alive = True
        get_nowait = self.gui.modified_config_queue.get

        def get_event(timeout):
            try:
                return get_nowait(block=False)
            except queue.Empty:
                self.gui.alive = False
                raise

        with (patch.object(self.gui.modified_config_queue, 'get', side_effect=get_event),
              patch('module.webui.app.toast') as toast):
            self.gui._alas_thread_update_config()

        self.errors.assert_not_called()
        self.assertEqual(self.config['Combat']['Combat']['FastCombatCount'], 3)
        second.write_file.assert_called_once()
        self.assertEqual(second.write_file.call_args.args[0], 'other')
        self.assertEqual(second.write_file.call_args.args[1]['Combat']['Combat']['FastCombatCount'], 2)
        toast.assert_called_once()
        self.gui.pin_remove_invalid_mark.assert_called_once_with([field])

    def test_normal_select_options_and_disabled_values_remain_unchanged(self):
        from module.webui.widgets import build_select_options, put_arg_select

        choices = build_select_options(['Hunt', 'SpiritAltar'], ['讨伐', '精灵祭坛'], 'SpiritAltar')
        self.assertEqual(choices, [
            {'label': '讨伐', 'value': 'Hunt', 'selected': False},
            {'label': '精灵祭坛', 'value': 'SpiritAltar', 'selected': True},
        ])
        self.assertEqual(len(build_select_options(['Hunt'], ['讨伐'], 'UNKNOWN')), 1)
        with (patch('module.webui.widgets.get_title_help'), patch('module.webui.widgets.put_scope'),
              patch('module.webui.widgets.put_select') as select):
            put_arg_select({'name': 'ordinary', 'value': 'SpiritAltar', 'disabled': True,
                            'options': ['Hunt', 'SpiritAltar'], 'options_label': ['讨伐', '精灵祭坛']})
        self.assertEqual(select.call_args.kwargs['options'], [
            {'label': '精灵祭坛', 'value': 'SpiritAltar', 'selected': True},
        ])


class ActivityVisibilityUITests(unittest.TestCase):
    def setUp(self):
        from module.config.config_updater import ConfigUpdater

        with (patch('module.webui.config.DeployConfig.read'),
              patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui.app import AlasGUI

        clock = self.start_patch('tasks.activity.calendar.datetime', wraps=datetime)
        clock.now.return_value = datetime.fromisoformat('2026-10-29T22:26:00+08:00')
        self.activity_clock = clock
        self.gui_type = AlasGUI
        self.gui = AlasGUI.__new__(AlasGUI)
        self.updater = ConfigUpdater()
        self.gui.ALAS_ARGS = deepcopy(self.updater.args)
        self.gui.alas_config = self.updater
        self.gui.alas_name = 'synthetic'
        self.config = {
            'Alas': {'Emulator': {'PackageName': 'OVERSEA-Play', 'GameLanguage': 'cn'}},
            'LimitedActivity': {'Scheduler': {'Enable': False}, 'LimitedActivity': {
                'GetFreeGacha': False, 'GetSupportReward': True, 'GetCompletionRecord': False,
                'GetDetectiveSearch': True, 'GetEpicPathDailyReward': False,
                'GetCarrotReward': False, 'GetRoyalMaidReward': False, 'GetNilWinterReward': False}},
            'SpecialActivity': {'Scheduler': {'Enable': False},
                                'SpecialActivity': {'BuyHucheMysticMedals': True}},
        }
        self.gui.alas_config_hidden = self.updater.get_hidden_args(self.config)
        self.gui.alas_select_options = self.updater.get_select_options(self.config)
        for name in ('pin_remove_invalid_mark', 'pin_set_invalid_mark',
                     'pin_set_hidden_arg', 'pin_remove_hidden_arg'):
            setattr(self.gui, name, Mock())
        self.updater.read_file = Mock(side_effect=lambda name, **kwargs: deepcopy(self.config))
        self.updater.write_file = Mock(side_effect=self.store_config)
        self.start_patch('module.config.config_updater.config_file_lock', return_value=nullcontext())
        self.start_patch('module.webui.app.t', side_effect=lambda key, *args: key)
        self.start_patch('module.webui.app.pin', new={})
        self.start_patch('module.webui.app.toast')
        self.start_patch('module.webui.app.filepath_config', return_value='synthetic-profile.json')
        self.start_patch('module.webui.app.pin_update')
        self.errors = self.start_patch('module.webui.app.logger.exception')

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def store_config(self, name, config, mod_name='alas'):
        self.config = deepcopy(config)

    def render_options(self, task):
        rendered = {}

        def build(kwargs):
            output = Mock(spec=['spec', 'style', 'show'])
            output.spec = {}
            output.style.return_value = output
            rendered[kwargs['name']] = (kwargs, output)
            return output

        self.gui.alas_config_hidden = self.updater.get_hidden_args(self.config)
        with (patch('module.webui.app.use_scope', side_effect=lambda *args, **kwargs: nullcontext()),
              patch('module.webui.app.put_text'), patch('module.webui.app.put_html'),
              patch('module.webui.app.put_output', side_effect=build)):
            unwrap(self.gui_type.set_group)(self.gui, [task], self.gui.ALAS_ARGS[task][task], self.config, task)
        self.updater.write_file.assert_not_called()
        return rendered

    def test_shared_settings_renderer_hides_inactive_options_and_preserves_saved_values(self):
        before = deepcopy(self.config)
        for stamp, package, visible in (
            ('2026-10-29T22:26:00+08:00', 'OVERSEA-Play',
             {'GetSupportReward', 'GetCompletionRecord', 'GetEpicPathDailyReward'}),
            ('2026-10-29T22:26:00+08:00', 'CN-Official', set()),
            ('2026-11-12T20:20:00+08:00', 'OVERSEA-Play',
             {'GetSupportReward', 'GetCompletionRecord', 'GetEpicPathDailyReward'}),
            ('2026-11-12T20:20:00+08:00', 'CN-Official', set()),
            ('2026-11-26T16:00:00+08:00', 'OVERSEA-Play',
             {'GetSupportReward', 'GetCompletionRecord', 'GetEpicPathDailyReward', 'GetRoyalMaidReward'}),
            ('2026-12-17T10:59:59+08:00', 'CN-Official', set()),
            ('2026-12-17T10:59:59+08:00', 'OVERSEA-Play',
             {'GetCompletionRecord', 'GetEpicPathDailyReward', 'GetRoyalMaidReward'}),
            ('2026-12-17T11:00:00+08:00', 'CN-Official', {'GetNilWinterReward'}),
            ('2026-12-17T11:00:00+08:00', 'OVERSEA-Play',
             {'GetCompletionRecord', 'GetEpicPathDailyReward', 'GetNilWinterReward'}),
            ('2026-12-31T10:59:59+08:00', 'CN-Official', {'GetNilWinterReward'}),
            ('2026-12-31T10:59:59+08:00', 'OVERSEA-Play', {'GetNilWinterReward'}),
            ('2026-12-31T11:00:00+08:00', 'CN-Official', set()),
            ('2026-12-31T11:00:00+08:00', 'OVERSEA-Play', set()),
        ):
            self.activity_clock.now.return_value = datetime.fromisoformat(stamp)
            self.config['Alas']['Emulator']['PackageName'] = package
            rendered = self.render_options('LimitedActivity')
            self.assertNotIn('LimitedActivity_LimitedActivity_GetMeirinReward', rendered)
            self.assertEqual({pin.rsplit('_', 1)[1] for pin, (_, output) in rendered.items()
                              if not output.style.called}, visible, (stamp, package))
            for pin_name, (kwargs, output) in rendered.items():
                name = pin_name.rsplit('_', 1)[1]
                self.assertEqual(kwargs['value'], self.config['LimitedActivity']['LimitedActivity'][name])
                output.show.assert_called_once()
        self.assertEqual(self.config['LimitedActivity'], before['LimitedActivity'])
        self.assertEqual(self.config['SpecialActivity'], before['SpecialActivity'])

    def test_saved_server_and_language_changes_refresh_visibility_without_resetting_flags(self):
        before = deepcopy(self.config)
        self.gui._save_config({'Alas.Emulator.PackageName': 'CN-Official'}, 'synthetic', self.updater)
        self.errors.assert_not_called()
        hidden = {call.args[0] for call in self.gui.pin_set_hidden_arg.call_args_list}
        shown = {call.args[0] for call in self.gui.pin_remove_hidden_arg.call_args_list}
        self.assertEqual(shown, set())
        self.assertEqual(hidden, {f'LimitedActivity.LimitedActivity.{name}' for name in (
            'GetSupportReward', 'GetCompletionRecord', 'GetEpicPathDailyReward')})
        for package, language in (('OVERSEA-Play', 'cn'), ('OVERSEA-Play', 'en'), ('OVERSEA-Play', 'auto')):
            self.gui.pin_set_hidden_arg.reset_mock()
            self.gui.pin_remove_hidden_arg.reset_mock()
            self.gui._save_config({'Alas.Emulator.PackageName': package, 'Alas.Emulator.GameLanguage': language},
                                  'synthetic', self.updater)
            self.errors.assert_not_called()
            self.assertEqual(self.config['LimitedActivity'], before['LimitedActivity'])
            self.assertEqual(self.config['SpecialActivity'], before['SpecialActivity'])
        self.assertEqual({path for path in self.gui.alas_config_hidden
                          if path.startswith('LimitedActivity.')}, {
            'LimitedActivity.LimitedActivity.GetFreeGacha',
            'LimitedActivity.LimitedActivity.GetDetectiveSearch',
            'LimitedActivity.LimitedActivity.GetCarrotReward',
            'LimitedActivity.LimitedActivity.GetRoyalMaidReward',
            'LimitedActivity.LimitedActivity.GetNilWinterReward',
        })
        self.gui.pin_set_hidden_arg.reset_mock()
        self.gui.pin_remove_hidden_arg.reset_mock()
        self.gui._save_config({'LimitedActivity.Scheduler.Enable': True}, 'synthetic', self.updater)
        self.errors.assert_not_called()
        self.gui.pin_set_hidden_arg.assert_not_called()
        self.gui.pin_remove_hidden_arg.assert_not_called()

        self.activity_clock.now.return_value = datetime.fromisoformat('2026-12-24T12:00:00+08:00')
        path = 'LimitedActivity.LimitedActivity.GetNilWinterReward'
        for package, language, visible in (
            ('OVERSEA-Play', 'cn', True),
            ('OVERSEA-Play', 'en', False),
            ('CN-Official', 'cn', True),
            ('auto', 'cn', False),
        ):
            with self.subTest(package=package, language=language):
                self.gui.pin_set_hidden_arg.reset_mock()
                self.gui.pin_remove_hidden_arg.reset_mock()
                self.gui._save_config({'Alas.Emulator.PackageName': package, 'Alas.Emulator.GameLanguage': language},
                                      'synthetic', self.updater)
                self.errors.assert_not_called()
                change = self.gui.pin_remove_hidden_arg if visible else self.gui.pin_set_hidden_arg
                self.assertIn(path, {call.args[0] for call in change.call_args_list})
                self.assertEqual(self.config['LimitedActivity']['LimitedActivity'],
                                 before['LimitedActivity']['LimitedActivity'])

    def test_artena_window_uses_saved_server(self):
        self.config['SpecialActivity']['SpecialActivity']['RunArtenaForge'] = False
        for package, stamp, visible in (
            ('CN-Official', '2026-12-10T22:24:48+08:00', False),
            ('CN-Official', '2026-12-10T22:24:49+08:00', True),
            ('OVERSEA-Play', '2026-12-12T00:00:00+08:00', True),
            ('auto', '2026-12-12T00:00:00+08:00', False),
            ('CN-Official', '2027-02-04T11:00:00+08:00', False),
        ):
            with self.subTest(package=package, stamp=stamp):
                self.activity_clock.now.return_value = datetime.fromisoformat(stamp)
                self.config['Alas']['Emulator']['PackageName'] = package
                options = self.render_options('SpecialActivity')
                kwargs, output = options['SpecialActivity_SpecialActivity_RunArtenaForge']
                self.assertEqual(output.style.called, not visible)
                self.assertFalse(kwargs['value'])
                idle = 'SpecialActivity_SpecialActivity_ArtenaMode'
                self.assertTrue(options[idle][1].style.called)
                self.config['SpecialActivity']['SpecialActivity']['RunArtenaForge'] = True
                enabled = self.render_options('SpecialActivity')
                self.assertEqual(enabled[idle][1].style.called, not visible)
                self.assertEqual(enabled[idle][0]['value'], 'smart')
                self.config['SpecialActivity']['SpecialActivity']['RunArtenaForge'] = False

    def test_archived_special_purchase_stays_hidden_and_preserves_saved_choice(self):
        self.config['SpecialActivity']['SpecialActivity']['GetAlenciaDailyReward'] = False
        before = deepcopy(self.config['SpecialActivity'])
        for package, language, stamp, visible in (
            ('CN-Official', 'cn', '2026-11-01T00:10:00+08:00', False),
            ('OVERSEA-Play', 'en', '2026-11-01T00:10:00+08:00', False),
            ('OVERSEA-Play', 'cn', '2026-10-29T22:26:00+08:00', False),
            ('OVERSEA-Play', 'cn', '2026-11-01T00:10:00+08:00', True),
            ('OVERSEA-Play', 'cn', '2026-11-19T03:00:00+08:00', True),
            ('OVERSEA-Play', 'cn', '2026-12-10T11:00:00+08:00', False),
        ):
            with self.subTest(package=package, language=language, stamp=stamp), \
                    patch('tasks.activity.calendar.datetime', wraps=datetime) as clock:
                clock.now.return_value = datetime.fromisoformat(stamp)
                self.config['Alas']['Emulator'].update(PackageName=package, GameLanguage=language)
                rendered = self.render_options('SpecialActivity')
                purchase, hidden = rendered['SpecialActivity_SpecialActivity_BuyHucheMysticMedals']
                self.assertTrue(hidden.style.called)
                self.assertTrue(purchase['value'])
                hidden.show.assert_called_once()
                kwargs, output = rendered['SpecialActivity_SpecialActivity_GetAlenciaDailyReward']
                self.assertEqual(output.style.called, not visible)
                self.assertFalse(kwargs['value'])
                output.show.assert_called_once()
                self.assertEqual(self.config['SpecialActivity'], before)


class ConfigSelectionUITests(unittest.TestCase):
    def setUp(self):
        from threading import RLock

        with (patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui import app

        self.app = app
        self.gui = app.AlasGUI.__new__(app.AlasGUI)
        self.gui.is_mobile = False
        self.gui.show = Mock()
        self.gui.ui_alas = Mock()
        self.gui._init_alas_config_watcher = Mock()
        self.gui.task_handler = Mock(render_lock=RLock())
        self.gui.alas = Mock()

        self.files = {'aes.json', 'template.json'}
        self.directories = set()
        config_os = self.start_patch(patch('module.config.utils.os', wraps=os))
        config_os.listdir.side_effect = lambda _: sorted(self.files | self.directories)
        config_os.path.isfile.side_effect = lambda path: os.path.basename(path) in self.files

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def open_page(self, saved_config):
        for name in ('set_env', 'add_css', 'run_js', 'output_register_callback', 'threading',
                     'register_thread', 'Switch', 'RuntimeUI'):
            self.start_patch(patch.object(self.app, name))
        self.start_patch(patch.object(self.app, 'get_localstorage', return_value=saved_config))
        self.gui.run()

    def test_first_visit_ignores_config_saved_by_another_worktree(self):
        self.open_page('global_cn')

        self.gui.show.assert_called_once_with()
        self.gui.ui_alas.assert_not_called()

    def test_first_visit_restores_existing_config(self):
        self.open_page('aes')

        self.gui.ui_alas.assert_called_once_with('aes')

    def test_first_visit_does_not_restore_default_without_config_file(self):
        self.files.remove('aes.json')
        self.directories.add('aes.json')

        self.assertEqual(self.app.alas_instance(), ['aes'])
        self.open_page('aes')

        self.gui.show.assert_called_once_with()
        self.gui.ui_alas.assert_not_called()

    def test_start_rejects_config_removed_after_selection(self):
        self.gui.alas_name = 'aes'
        self.files.remove('aes.json')
        with (patch.object(self.app, 'toast') as toast,
              patch.object(self.app, 'get_task_start') as tool_start):
            self.gui._start_alas()
            self.gui._start_alas('CommunityAuth')

        self.gui.alas.start.assert_not_called()
        tool_start.assert_not_called()
        self.assertEqual(self.gui.show.call_count, 2)
        self.assertEqual(toast.call_count, 2)
        self.assertEqual(toast.call_args.kwargs['color'], 'warning')

    def test_start_with_existing_config_keeps_scheduler_and_tool_actions(self):
        self.gui.alas_name = 'aes'
        with (patch.object(self.app, 'toast') as toast,
              patch.object(self.app, 'get_task_start', side_effect=lambda _, task, start: start) as tool_start):
            self.gui._start_alas()
            self.gui.alas.start.assert_called_once_with(None, self.app.updater.event)
            self.gui.alas.start.reset_mock()
            self.gui._start_alas('CommunityAuth')

        self.gui.alas.start.assert_called_once_with('CommunityAuth')
        self.assertEqual(tool_start.call_args.args[:2], (self.gui, 'CommunityAuth'))
        self.gui.show.assert_not_called()
        toast.assert_not_called()


class ConfigCreationUITests(unittest.TestCase):
    def test_case_variants_share_one_creation(self):
        from concurrent.futures import ThreadPoolExecutor
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Barrier

        from module.config.config_updater import ConfigUpdater
        from module.config.utils import read_file

        with (patch('module.webui.config.DeployConfig.read'),
              patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui import app

        barrier = Barrier(2)

        def create(name):
            barrier.wait(timeout=10)
            return app.AlasGUI._create_instance(name, name + '-source')

        original_cwd = Path.cwd()
        with TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                Path('config').mkdir()
                with (patch.object(ConfigUpdater, 'read_file', side_effect=lambda name: {'source': name}),
                      ThreadPoolExecutor(max_workers=2) as pool):
                    names = ['Alpha', 'alpha']
                    results = list(pool.map(create, names))
                self.assertCountEqual(results, [None, 'Gui.AddAlas.FileExist'])
                winner = names[results.index(None)]
                configs = list(Path('config').glob('*.json'))
                self.assertEqual([path.stem for path in configs], [winner])
                self.assertEqual(read_file(str(configs[0])), {'source': winner + '-source'})
                self.assertEqual(app.AlasGUI._create_instance('ALPHA', 'another'), 'Gui.AddAlas.FileExist')
            finally:
                os.chdir(original_cwd)


class RichLogUITests(unittest.TestCase):
    def setUp(self):
        from module.webui.process_manager import ProcessManager, State
        from module.webui.widgets import RichLog

        with patch.object(State, 'manager'):
            self.manager = ProcessManager('log-test')
        self.log = RichLog('log')
        self.log.render = Mock(side_effect=str)
        script = patch('module.webui.widgets.run_js')
        self.addCleanup(script.stop)
        self.send = script.start()
        self.updates = self.log.put_log(self.manager)
        next(self.updates)

    def append_logs(self, start, stop):
        for index in range(start, stop):
            self.manager._append_log(str(index))

    def test_log_cursor_survives_trimming_and_limits_catch_up(self):
        self.append_logs(0, 800)
        self.assertEqual(len(self.manager.renderables), 400)
        start, batch = self.manager.get_logs(0, batch_size=40, catch_up_limit=120)
        self.assertEqual((start, batch), (680, list(map(str, range(680, 720)))))
        self.append_logs(800, 803)
        start, batch = self.manager.get_logs(799, batch_size=40, catch_up_limit=120)
        self.assertEqual((start, batch), (799, ['799', '800', '801', '802']))

    def test_hidden_view_resumes_in_bounded_batches_without_rendering_ahead(self):
        self.append_logs(0, 10)
        next(self.updates)
        self.log.render.assert_not_called()
        self.log.request_batch(1, 0)
        next(self.updates)
        self.assertEqual(self.send.call_args.kwargs['entries'], list(map(str, range(10))))

        self.log.request_batch(2, None)
        self.append_logs(10, 150)
        self.log.render.reset_mock()
        next(self.updates)
        self.log.render.assert_not_called()
        self.log.request_batch(3, 10)
        next(self.updates)
        first = self.send.call_args.kwargs
        self.assertEqual((first['generation'], first['start'], len(first['entries'])), (3, 30, 40))
        next(self.updates)
        self.assertEqual(self.send.call_count, 2)
        self.log.request_batch(3, 70)
        next(self.updates)
        self.assertEqual(self.send.call_args.kwargs['start'], 70)

    def test_pause_during_render_discards_the_batch_and_retries_from_displayed_cursor(self):
        self.append_logs(0, 1)
        self.log.request_batch(1, 0)

        def pause(entry):
            self.log.request_batch(2, None)
            return entry

        self.log.render.side_effect = pause
        next(self.updates)
        self.send.assert_not_called()
        self.log.render.side_effect = str
        self.log.request_batch(3, 0)
        next(self.updates)
        self.assertEqual(self.send.call_args.kwargs['entries'], ['0'])

    def test_foreground_burst_drains_every_retained_entry_after_an_idle_poll(self):
        self.log.request_batch(1, 0)
        next(self.updates)
        self.send.assert_not_called()
        self.append_logs(0, 150)
        entries = []
        for cursor in (0, 40, 80, 120):
            self.log.request_batch(1, cursor)
            next(self.updates)
            batch = self.send.call_args.kwargs
            self.assertEqual(batch['start'], cursor)
            entries.extend(batch['entries'])
        self.assertEqual(entries, list(map(str, range(150))))


class LocalControlTests(ControlHarness, unittest.TestCase):
    def check_handoff(self, *, query, revert):
        self.peer.start(None)
        peer = self.peer._process
        request, barrier = self.pending_restore("recv")
        child = self.manager._process
        self.assertFalse(barrier.ran.is_set())
        self.profile("cn-test", self.cn["serial"], changed=True)
        if revert:
            self.profile("cn-test", self.cn["serial"])
        pending = self.call("status", request) if query else None
        self.assertFalse(self.manager.ready.value)
        barrier.release.set()
        self.assertTrue(barrier.ran.wait(6))
        self.assertTrue(barrier.adopted.value)
        self.assertTrue(barrier.original.value)
        final = self.call("status", request)
        current = self.call("status", self.cn)
        self.assertIs(self.manager._process, child)
        self.assertTrue(child.is_alive())
        self.assertTrue(peer.is_alive())
        self.assertIs(self.peer._process, peer)
        self.assertEqual(current["state"], "running")
        self.assertEqual(current["device"], "target")
        self.assertNotEqual(current["instance"], request["instance"])
        self.assertEqual(final["state"], "restored", (pending, final))
        self.assertEqual(final["device"], "target")
        for field in ("granted", "ready", "alive", "current", "profile_changed"):
            self.assertTrue(final[field], final)
        self.assertEqual(self.call("restore", request), final)
        self.assertIs(self.manager._process, child)
        if query:
            self.assertEqual(pending["state"], "starting")
            self.assertTrue(pending["granted"])
            self.assertTrue(pending["profile_changed"])
            self.assertFalse(pending["ready"])

    def test_handoff_save_with_query(self):
        self.check_handoff(query=True, revert=False)

    def test_handoff_save_without_query(self):
        self.check_handoff(query=False, revert=False)

    def test_handoff_revert_with_query(self):
        self.check_handoff(query=True, revert=True)

    def test_handoff_revert_without_query(self):
        self.check_handoff(query=False, revert=True)

    def test_handoff_before_permission(self):
        request, barrier = self.pending_restore("send")
        self.profile("cn-test", self.cn["serial"], changed=True)
        self.profile("cn-test", self.cn["serial"])
        self.assert_pending_rejected(request, barrier, "profile_changed")

    def test_handoff_send_failure(self):
        from multiprocessing import Pipe

        parent, child = Pipe()
        with (patch("module.webui.script_control.Pipe", return_value=(parent, child)),
              patch.object(parent, "send", side_effect=BrokenPipeError) as send):
            request, barrier = self.pending_restore("send")
            self.assert_pending_rejected(request, barrier, "grant_failed")
            send.assert_called_once_with(True)
        self.assertFalse(self.call("status", request)["granted"])
        self.assertFalse(self.manager.ready.value)

    def test_handoff_peer(self):
        request, barrier = self.pending_restore("recv")
        self.profile("other-test", self.cn["serial"])
        self.peer.start(None)
        pending = self.call("status", request, expect=409)
        self.assertTrue(pending["granted"])
        self.assertFalse(pending["ready"])
        self.assertEqual(pending["device"], "busy")
        barrier.release.set()
        self.assertTrue(barrier.ran.wait(6))
        conflict = self.call("restore", request, expect=409)
        self.assertTrue(conflict["ready"])
        self.assertTrue(conflict["alive"])
        self.assertEqual(conflict["reason"], "device_unavailable")
        self.peer.stop()
        self.peer._process.join(timeout=3)
        self.assertEqual(self.call("status", request, expect=200)["state"], "restored")

    def test_handoff_intervention(self):
        request, barrier = self.pending_restore("recv")
        child = self.manager._process
        self.manager.start(None, self.event)
        pending = self.call("status", request, expect=409)
        self.assertEqual(pending["reason"], "user_intervened")
        self.assertFalse(pending["ready"])
        barrier.release.set()
        self.assertTrue(barrier.ran.wait(6))
        self.assertTrue(self.call("restore", request, expect=409)["ready"])
        self.manager.stop()
        child.join(timeout=3)
        self.launch()
        facts = self.call("status", request, expect=409)
        self.assertEqual(facts["reason"], "instance_changed")
        self.assertTrue(facts["ready"])
        self.assertFalse(facts["alive"])
        self.assertFalse(facts["current"])
        self.assertTrue(self.manager.alive)

    def test_handoff_binding(self):
        request, barrier = self.pending_restore("recv")
        self.profile("cn-test", self.other["serial"])
        self.assertEqual(self.call("status", request, expect=409)["reason"], "device_mismatch")
        barrier.release.set()
        self.assertTrue(barrier.ran.wait(6))
        facts = self.call("status", request, expect=409)
        self.assertTrue(facts["granted"])
        self.assertTrue(facts["ready"])
        self.assertTrue(facts["profile_changed"])
        self.assertEqual(facts["device"], "unknown")

    def test_handoff_exit(self):
        request, barrier = self.pending_restore("recv")
        self.server.control.receipts["cn-test"].expires = 0
        pending = self.call("status", request, expect=409)
        self.assertEqual(pending["reason"], "start_timeout")
        self.assertTrue(pending["granted"])
        self.assertFalse(pending["ready"])
        child = self.manager._process
        child.kill()
        child.join(timeout=3)
        facts = self.call("restore", request, expect=409)
        self.assertEqual(facts["reason"], "restart_exited")
        self.assertTrue(facts["granted"])
        self.assertFalse(facts["ready"])
        self.assertFalse(facts["alive"])
        self.assertFalse(barrier.ran.is_set())

    def test_adjacent_hosts(self):
        from module.base.utils import SelectedGrids
        from module.device.connection import Connection

        self.cn = self.profile("cn-test", "127.0.0.1:16384")
        self.other = self.profile("other-test", "192.0.2.1:16385")
        available = SelectedGrids([SimpleNamespace(
            serial=self.cn["serial"], port=16384, status="device", may_mumu12_family=True
        )])
        for target in (self.cn, self.other):
            simulated = SimpleNamespace(
                serial=target["serial"], port=int(target["serial"].split(":")[1]),
                config=SimpleNamespace(Emulator_Serial=target["serial"]),
                is_mumu12_family=True, list_device=lambda: available,
            )
            Connection.detect_device(simulated)
            self.assertEqual(simulated.serial, self.cn["serial"])
        request = self.launch()
        self.peer.start(None)
        self.assertEqual(self.call("status", self.cn)["device"], "busy")
        self.assertEqual(self.call("stop", request, expect=409)["device"], "busy")
        self.assertTrue(self.manager.alive)
        self.peer.stop()
        self.peer._process.join(timeout=3)
        self.call("stop", request, expect=202)
        self.peer.start(None)
        self.assertEqual(self.until(request, "stopped")["device"], "busy")
        self.assertEqual(self.call("restore", request, expect=409)["device"], "busy")
        self.assertFalse(self.manager.alive)
        self.assertTrue(self.peer.alive)
        self.peer.stop()
        self.peer._process.join(timeout=3)
        self.profile("other-test", "192.0.2.1:16416")
        self.peer.start(None)
        self.assertEqual(self.call("status", self.cn)["device"], "free")

    def assert_pending_rejected(self, request, barrier, reason):
        barrier.release.set()
        # Config loading and the permission exchange precede process teardown.
        # Check return from the real entry separately from the OS exit deadline.
        self.assertTrue(barrier.returned.wait(12), "child did not return from the process entry")
        self.manager._process.join(timeout=4)
        self.assertEqual(self.manager._process.exitcode, 0)
        response = self.call("status", request)
        self.assertEqual(response.get("reason"), reason, response)
        self.assertFalse(barrier.ran.is_set())
        self.assertFalse(self.manager.alive)
        self.call("restore", request, expect=409)

    def test_pending_save(self):
        request, barrier = self.pending_restore()
        self.profile("cn-test", self.cn["serial"], changed=True)
        self.assert_pending_rejected(request, barrier, "profile_changed")

    def test_pending_revert(self):
        request, barrier = self.pending_restore()
        self.profile("cn-test", self.cn["serial"], changed=True)
        self.profile("cn-test", self.cn["serial"])
        self.assert_pending_rejected(request, barrier, "profile_changed")

    def test_pending_binding(self):
        request, barrier = self.pending_restore()
        self.profile("cn-test", self.other["serial"])
        self.assert_pending_rejected(request, barrier, "device_mismatch")
        self.call("restore", {**request, "serial": self.other["serial"]}, expect=409)

    def test_pending_manual_intent(self):
        request, barrier = self.pending_restore()
        self.manager.start(None, self.event)
        self.assert_pending_rejected(request, barrier, "user_intervened")

    def test_pending_unchanged(self):
        request, barrier = self.pending_restore()
        self.assertEqual(self.call("restore", request, expect=202)["state"], "starting")
        barrier.release.set()
        self.assertTrue(barrier.ran.wait(6))
        self.assertTrue(barrier.adopted.value)
        self.profile("cn-test", self.cn["serial"], changed=True)
        confirmed = self.until(request, "restored")
        self.assertEqual(confirmed["device"], "target")
        self.assertTrue(confirmed["profile_changed"])

    def test_pending_peer(self):
        request, barrier = self.pending_restore()
        self.profile("other-test", self.cn["serial"])
        self.peer.start(None)
        self.assert_pending_rejected(request, barrier, "device_unavailable")
        self.assertTrue(self.peer.alive)

    def test_pending_replaced(self):
        request, barrier = self.pending_restore()
        self.manager.stop()
        self.manager._process.join(timeout=3)
        self.launch()
        replacement = self.manager._process
        self.assertEqual(self.call("restore", request, expect=409)["state"], "conflict")
        self.assertTrue(replacement.is_alive())
        self.assertIs(replacement, self.manager._process)
        self.assertFalse(barrier.ran.is_set())

    def test_concurrent_restore(self):
        from concurrent.futures import ThreadPoolExecutor

        self.peer.start(None)
        peer_process = self.peer._process
        original = self.launch()
        old_process = self.manager._process
        self.assertEqual(self.call("stop", original, expect=202)["state"], "stopping")
        self.assertEqual(self.until(original, "stopped")["device"], "free")
        self.assertIsNotNone(old_process.exitcode)
        with patch.object(self.manager, "start", wraps=self.manager.start) as start, ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: self.call("restore", original), range(4)))
            self.assertTrue(all(item["state"] in ("starting", "restored") for item in replies))
            start.assert_called_once()
            self.assertEqual(start.call_args.args, ("alas", self.event))
            self.assertIsNotNone(start.call_args.kwargs["restore"])
        self.assertEqual(self.until(original, "restored")["device"], "target")
        self.assertNotEqual(self.call("status", self.cn)["instance"], original["instance"])
        self.assertTrue(self.manager.alive)
        self.assertTrue(self.peer.alive)
        self.assertIs(self.peer._process, peer_process)

    def test_disconnect(self):
        request = self.launch()
        self.call("stop", request, disconnect=True)
        self.manager._process.join(timeout=4)
        self.until(request, "stopped")
        self.assertEqual(self.call("stop", request)["state"], "stopped")
        with patch.object(self.manager, "start", wraps=self.manager.start) as start:
            self.call("restore", request, disconnect=True)
            # A second request may overtake the disconnected client.
            self.assertIn(self.call("restore", request)["state"], ("starting", "restored"))
            self.until(request, "restored")
            self.assertEqual(self.call("stop", request)["state"], "restored")
            start.assert_called_once()

    def test_authorization(self):
        from module.webui.control_server import start_control

        with patch.dict(os.environ, AES_CONTROL_PORT=""):
            self.assertIsNone(start_control())
        with patch.dict(os.environ, AES_CONTROL_TOKEN=""):
            self.assertIsNone(start_control())
        request = self.launch()
        for headers in ({"Authorization": ""}, {"Origin": "https://example.org"}, {"Host": "example.org"},
                        {"Sec-Fetch-Site": "same-site"}, {"X-Forwarded-For": "127.0.0.1"}):
            self.call("stop", request, headers=headers, expect=403)
        self.call("stop", request, headers={"Content-Type": "text/plain"}, expect=400)
        self.call("stop", self.cn, expect=400)
        self.call("stop", {**request, "config": "../escape"}, expect=400)
        self.call("stop", {**request, "mode": "alas"}, expect=400)
        self.call("stop", {**request, "serial": self.other["serial"]}, expect=409)
        self.call("status", {**self.cn, "config": "missing"}, expect=409)
        self.assertTrue(self.manager.alive)

    def test_manual(self):
        request = self.pause()
        self.manager.stop()
        self.assertEqual(self.call("restore", request)["reason"], "user_intervened")
        request = self.pause()
        self.launch()
        self.manager.stop()
        self.assertEqual(self.call("restore", request)["reason"], "instance_changed")
        self.assertFalse(self.manager.alive)

    def test_modified(self):
        request = self.launch()
        self.profile("cn-test", self.cn["serial"], changed=True)
        self.assertEqual(self.call("stop", request)["reason"], "instance_changed")
        self.assertTrue(self.manager.alive)
        request = self.pause()
        self.profile("cn-test", self.cn["serial"])
        self.assertEqual(self.call("restore", request)["reason"], "profile_changed")
        self.profile("cn-test", self.cn["serial"], changed=True)
        self.call("restore", request, expect=409)
        self.profile("cn-test", self.other["serial"])
        self.assertEqual(self.call("restore", request)["reason"], "device_mismatch")
        self.assertFalse(self.manager.alive)

    def test_peers(self):
        request = self.launch()
        self.profile("other-test", "emulator-5554")
        self.peer.start(None)
        self.assertEqual(self.call("stop", request, expect=409)["device"], "busy")
        self.assertTrue(self.manager.alive)
        self.peer.stop()
        self.peer._process.join(timeout=3)
        self.call("stop", request, expect=202)
        self.peer.start(None)
        self.assertEqual(self.until(request, "stopped")["device"], "busy")
        self.assertEqual(self.call("restore", request, expect=409)["device"], "busy")
        self.profile("other-test", "auto")
        self.assertEqual(self.call("status", request)["device"], "unknown")
        self.assertEqual(self.call("restore", request, expect=409)["device"], "unknown")
        self.assertFalse(self.manager.alive)
        self.assertTrue(self.peer.alive)

    def test_stale(self):
        from module.webui.control_server import ControlServer

        self.assertEqual(self.call("status", self.cn)["state"], "idle")
        request = {**self.cn, "instance": "0" * 32, "operation": "1" * 32}
        self.assertEqual(self.call("stop", request)["reason"], "not_running")
        self.assertEqual(self.call("restore", request)["reason"], "receipt_missing")
        tool = self.launch("Mail")
        self.assertEqual(self.call("stop", tool)["reason"], "one_shot")
        self.assertTrue(self.manager.alive)
        self.manager.stop()
        self.manager._process.join(timeout=3)
        target = self.launch()
        self.assertEqual(self.call("stop", tool)["reason"], "instance_changed")
        self.call("stop", target, expect=202)
        self.until(target, "stopped")
        self.call("restore", {**target, "operation": request["operation"]}, expect=409)
        self.server.stop()
        self.server = ControlServer(0, self.token)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.assertEqual(self.call("restore", target)["reason"], "receipt_missing")
        self.assertFalse(self.manager.alive)

    def test_lifecycle(self):
        import asyncio
        from pathlib import Path

        with (patch('module.webui.config.DeployConfig.read'),
              patch('module.webui.patch.patch_executor'),
              patch('module.webui.patch.patch_mimetype')):
            from module.webui import app

        self.server.stop()
        css = Path(__file__).resolve().parents[2] / "assets/gui/css/toast.css"
        with (patch.dict(os.environ, AES_CONTROL_TOKEN=self.token),
              patch.object(app, "_control_server", None),
              patch.object(app, "RemoteAccess"), patch.object(app, "State"),
              patch.object(app, "task_handler"), patch.object(app, "lang"),
              patch.object(app, "startup") as init, patch.object(app, "updater"),
              patch.object(app.ProcessManager, "restart_processes") as restart,
              patch.object(app.AlasGUI, "set_theme"), patch.object(app, "filepath_css", return_value=css),
              patch("deploy.Windows.atomic.atomic_failure_cleanup"),
              patch("sys.argv", ["gui.py"])):
            app.State.deploy_config = SimpleNamespace(
                Theme="default", Language="zh-CN", Password=None, CDN=False, Run=None
            )
            application = app.app()
            asyncio.run(application.router.startup())
            init.assert_called_once()
            restart.assert_called_once()
            self.server = app._control_server
            self.assertIsNotNone(self.server)
            self.addCleanup(self.server.stop)
            self.assertEqual(self.server.server_address[0], "127.0.0.1")
            self.assertEqual(self.call("status", self.cn)["state"], "idle")
            asyncio.run(application.router.shutdown())
            self.assertIsNone(app._control_server)
            self.assertTrue(self.server.control.closed)
            self.assertEqual(self.server.fileno(), -1)

    def test_guards(self):
        from module.config.utils import config_file_lock

        request = self.launch()
        self.event.set()
        self.assertEqual(self.call("stop", request)["reason"], "scheduler_not_ready")
        self.event.clear()
        with config_file_lock("cn-test"):
            self.assertEqual(self.call("stop", request)["reason"], "profile_unavailable")
        self.call("stop", request, expect=202)
        self.until(request, "stopped")
        self.server.control.receipts["cn-test"].expires = 0
        self.assertEqual(self.call("restore", request)["reason"], "expired")
        self.assertFalse(self.manager.alive)
        request = self.pause()
        self.call("restore", request, expect=202)
        self.server.control.receipts["cn-test"].expires = 0
        with patch.object(self.manager, "start") as start:
            self.assertEqual(self.call("restore", request)["reason"], "start_timeout")
            self.assertEqual(self.call("restore", request)["reason"], "start_timeout")
            start.assert_not_called()

    def test_timeout(self):
        request = self.launch()
        proc = self.manager._process
        with patch.object(proc, "kill") as kill:
            self.call("stop", request, expect=202)
            self.assertEqual(self.call("stop", request, expect=202)["state"], "stopping")
            self.server.control.receipts["cn-test"].expires = 0
            self.assertEqual(self.call("restore", request)["reason"], "stop_timeout")
            kill.assert_called_once()
        self.manager.stop()
        proc.join(timeout=3)
        self.assertEqual(self.call("restore", request)["reason"], "stop_timeout")
        request = self.launch()
        self.call("stop", request, expect=202)
        self.manager._process.join(timeout=3)
        with patch.object(self.manager._process._popen, "returncode", 0):
            self.assertEqual(self.call("restore", request)["reason"], "exit_unconfirmed")
        self.assertFalse(self.manager.alive)

    def test_spawn_failure(self):
        request = self.pause()
        with patch.object(self.manager, "start", side_effect=OSError) as start:
            self.call("restore", request, expect=503)
            self.assertEqual(self.call("restore", request)["reason"], "restart_failed")
            start.assert_called_once()
        request = self.pause()
        self.call("restore", request, expect=202)
        self.manager._process.kill()
        self.manager._process.join(timeout=3)
        self.assertEqual(self.call("restore", request)["reason"], "restart_exited")
        self.assertFalse(self.manager.alive)


if __name__ == "__main__":
    unittest.main()
