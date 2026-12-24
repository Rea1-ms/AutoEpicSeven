"""Royal Maid point rewards, using the observed one-tap claim transition."""

from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.config import server
from module.game_info.catalog import load_info
from tasks.activity import calendar, scheduling
from tasks.activity.common_activity import CommonActivityBatch
from tasks.activity.royal_maid import RoyalMaid
from tests.support.activity_replay import (
    ATTENDANCE,
    MANIFEST,
    ActivityReplay,
    ActivityReplayCase,
    capture,
)
from tests.support.offline import fixture_image, record_frame

EVENT_ID = "royal_maid_2026_11_26"
AVAILABLE = "royal-maid-claim-ready"
RECEIVED = "royal-maid-claim-received"
NOTICE = "royal-maid-reward-notice"
SHOP = "royal-maid-exchange-page"


class RoyalMaidReplay(ActivityReplay):
    def __init__(self, frames, clock):
        super().__init__(RoyalMaid, frames, clock)
        self.task.activity_id = EVENT_ID

    def screenshot(self):
        super().screenshot()
        if "settled" in self.frame:
            # Use the real green checks for a partially claimed first round.
            # Progress below 400 is injected separately as an OCR observation.
            received = fixture_image(MANIFEST, RECEIVED)
            for index in self.frame["settled"]:
                _, x, y = RoyalMaid.REWARDS[index]
                self.image[y - 55:y + 20, x - 57:x + 20] = received[y - 55:y + 20, x - 57:x + 20]
            record_frame("synthetic:royal-maid-partial-receipts")


class RoyalMaidScheduleTests(ActivityReplayCase):
    """Run the scheduler with only time, device, external effects and sidebar OCR simulated."""

    def setUp(self):
        super().setUp()
        from aes import AutoEpicSeven
        from module.config.config_updater import ConfigUpdater
        from tests.activity.test_activity_task_split import MemoryConfig, old_config

        data = ConfigUpdater().config_update(old_config())
        data["LimitedActivity"]["LimitedActivity"].update(
            GetSupportReward=False, GetEpicPathDailyReward=False, GetCompletionRecord=False,
            GetRoyalMaidReward=True,
        )
        self.config = MemoryConfig(data)
        self.config.auto_update = True
        self.at = datetime.fromisoformat("2026-12-17T02:00:00+08:00")

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return self.at.astimezone(tz) if tz else self.at.astimezone().replace(tzinfo=None)

        for module in ("tasks.activity.calendar", "module.game_info.catalog", "module.config.config",
                       "module.config.utils", "module.alas", "tasks.activity.scheduling"):
            self.stack.enter_context(patch(module + ".datetime", Clock))
        self.routes = []
        self.stack.enter_context(patch("tasks.base.ui.UI.ui_goto",
                                       side_effect=lambda page, **kw: self.routes.append(page.name)))
        self.stack.enter_context(patch.object(CommonActivityBatch, "ui_page_appear", return_value=True))
        self.ocr = self.stack.enter_context(patch("tasks.activity.common_activity.ActivityListOcr")).return_value
        self.rows = [SimpleNamespace(ocr_text=text, box=(10, y, 150, y + 40))
                     for text, y in (("交易所", 150), ("招领处", 220))]
        self.ocr.read.return_value = self.rows
        log = self.stack.enter_context(patch("module.alas.logger"))
        # Keep unexpected exceptions visible instead of testing the crash reporter.
        def propagate(error):
            raise error

        log.exception.side_effect = propagate
        self.stack.enter_context(patch("module.alas.del_cached_property"))
        self.stack.enter_context(patch("module.alas.ExecutionProgress"))
        self.notify = self.stack.enter_context(patch("module.alas.handle_notify"))
        self.exit = self.stack.enter_context(patch("module.alas.exit", create=True, side_effect=SystemExit(1)))
        runner = self.runner = object.__new__(AutoEpicSeven)
        runner.config_name = "offline-maid"
        runner.config = self.config
        runner.checker = Mock()
        runner.checker.is_recovered.return_value = False
        runner.failure_record = {}
        runner.is_first_task = True
        runner.save_error_log = runner.error_postprocess = Mock()
        runner.get_next_task = Mock(return_value="LimitedActivity")

    def wake(self, frames):
        device = self.replay(CommonActivityBatch, frames)
        device.screenshot_tracking = []
        self.runner.device = device
        self.runner.stop_event = Mock()
        self.runner.stop_event.is_set.side_effect = [False, True]
        self.routes.clear()
        try:
            self.runner.loop()
        except SystemExit:
            self.exit.assert_called_once_with(1)
        self.runner.save_error_log.assert_not_called()
        return device

    def test_three_scheduler_wakes_after_asia_reset(self):
        self.assert_three_wakes(seconds=3)

    def assert_three_wakes(self, seconds, first_rows=None):
        history = []
        swipes = []
        for _ in range(3):
            if first_rows is not None:
                self.ocr.read.side_effect = [first_rows] + [self.rows] * 29
            device = self.wake([capture(SHOP, seconds=seconds)] * 30)
            swipes.extend(device.clicks("swipe"))
            due = self.config.cross_get("LimitedActivity.Scheduler.NextRun")
            minutes = (due - self.at.astimezone().replace(tzinfo=None)).total_seconds() / 60
            with patch.object(self.config, "task_call") as wake:
                scheduling.schedule_activity_after_battle(self.config, arena=True)
            history.append((self.at.strftime("%H:%M"), [a for _, a in device.actions], list(self.routes),
                            minutes, self.runner.failure_record["LimitedActivity"], wake.called,
                            self.notify.call_count, self.exit.call_count))
            self.at += timedelta(minutes=30)
        self.maxDiff = None
        self.assertEqual(history,
                         [("02:00", ["swipe", "swipe"], ["page_common_activity", "page_main"], 540, 0, False, 0, 0),
                          ("02:30", [], [], 510, 0, False, 0, 0),
                          ("03:00", [], [], 480, 0, False, 0, 0)], history)
        if first_rows is not None:
            # The first usable view appears at frame 2. Do not move until
            # the next sample confirms it, even at slow screenshot rates.
            self.assertEqual(swipes[0], 3)
        self.assertFalse(scheduling.is_activity_checked_today(self.config, EVENT_ID))
        self.assertFalse(scheduling.is_activity_completed(self.config, EVENT_ID))
        self.assertIsNone(self.config.cross_get(scheduling._checked_path(self.config, EVENT_ID)))

    def check_recovered_list(self, initial_count):
        self.rows = [SimpleNamespace(ocr_text=text, box=(10, y, 210, y + 40))
                     for text, y in (("完成记录", 110), ("派对失物招领处", 180), ("赛姬的启示", 250))]
        initial = self.config
        for seconds in (0.25, 0.5, 1, 3):
            with self.subTest(seconds=seconds):
                self.config = self.runner.config = deepcopy(initial)
                self.runner.failure_record.clear()
                self.notify.reset_mock()
                self.exit.reset_mock()
                self.at = datetime.fromisoformat("2026-12-17T02:00:00+08:00")
                self.assert_three_wakes(seconds, self.rows[:initial_count])

    def test_empty_first_read_recovers_before_sweep(self):
        self.check_recovered_list(0)

    def test_single_first_row_recovers_before_sweep(self):
        self.check_recovered_list(1)

    def test_missing_overlap_keeps_failure_retry(self):
        first = [SimpleNamespace(ocr_text=text, box=(10, y, 150, y + 40))
                 for text, y in (("完成记录", 110), ("赛姬的启示", 180))]
        self.ocr.read.side_effect = [first] * 2 + [self.rows] * 4 + [first] * 4
        device = self.wake([capture(SHOP, seconds=3)] * 12)
        self.assertEqual([a for _, a in device.actions], ["swipe"] * 4)
        self.assertEqual(self.routes, ["page_common_activity"])
        self.assertEqual(self.runner.failure_record["LimitedActivity"], 1)
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))

    def test_incomplete_cached_sidebar_is_read_again(self):
        from tasks.activity.navigation import ActivityListOcr

        with patch("tasks.activity.common_activity.ActivityListOcr", ActivityListOcr), \
                patch.object(ActivityListOcr, "detect_and_ocr", side_effect=[[], self.rows, self.rows, self.rows]):
            device = self.wake([capture(SHOP, seconds=3)] * 10)
        self.assertEqual(device.actions, [(3, "swipe"), (5, "swipe")])
        self.assertEqual(self.routes, ["page_common_activity", "page_main"])
        self.assertFalse(scheduling.should_schedule_after_battle(self.config))

    def test_multi_page_sweep_survives_reload_and_does_not_affect_another_profile(self):
        from tests.activity.test_reward_scheduling import ActivityConfigReloadTests

        first = [SimpleNamespace(ocr_text="完成记录", box=(10, 110, 150, 140)), self.rows[0]]
        # Scroll down, verify the bottom, reverse and verify the top.
        self.ocr.read.side_effect = [first] * 2 + [self.rows] * 4 + [first] * 4
        with ActivityConfigReloadTests().memory_config() as config:
            # The helper starts as a template to prevent account I/O. Binding
            # only becomes available once its in-memory store is installed.
            config.is_template_config = False
            config.init_task("LimitedActivity")
            for option in ("GetEpicPathDailyReward", "GetCompletionRecord", "GetSupportReward"):
                config.cross_set(f"LimitedActivity.LimitedActivity.{option}", False)
            config.cross_set("LimitedActivity.LimitedActivity.GetRoyalMaidReward", True)
            config.init_task("LimitedActivity")
            self.assertFalse(config.LimitedActivity_GetEpicPathDailyReward)
            self.runner.config = config
            device = self.wake([capture(SHOP, seconds=3)] * 12)
            self.assertEqual([a for _, a in device.actions], ["swipe"] * 4)
            self.assertEqual(self.routes, ["page_common_activity", "page_main"])
            config.load()
            config.init_task("Combat")
            self.assertFalse(scheduling.should_schedule_after_battle(config))
            self.assertIsNone(config.cross_get(scheduling._checked_path(config, EVENT_ID)))
            self.assertFalse(scheduling.is_activity_completed(config, EVENT_ID))
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))

    def test_europe_final_second_collects_and_confirms_then_closes(self):
        self.at = datetime.fromisoformat("2026-12-17T10:59:59+08:00")
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))
        device = self.wake([capture(AVAILABLE)] * 5 + [capture(RECEIVED)])
        self.assertEqual(device.actions, [(1, "MAID_CLAIM_ALL")])
        self.assertEqual(device.index, 5)
        self.assertEqual(self.routes, ["page_common_activity", "page_main"])
        self.assertEqual(self.runner.failure_record["LimitedActivity"], 0)
        self.assertFalse(scheduling.is_activity_completed(self.config, EVENT_ID))
        self.assertFalse(scheduling.is_activity_checked_today(self.config, EVENT_ID))

        self.at += timedelta(seconds=1)
        # Winter opens at the exact maid cutoff. Only its own switch may
        # keep the shared task awake after the maid tab retires.
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))
        self.config.cross_set("LimitedActivity.LimitedActivity.GetNilWinterReward", False)
        self.assertFalse(scheduling.should_schedule_after_battle(self.config))
        device = self.wake([capture(AVAILABLE)] * 2)
        self.assertFalse(device.actions)
        self.assertFalse(self.routes)
        self.notify.assert_not_called()
        self.exit.assert_not_called()

    def test_transient_ocr_loss_then_actual_maid_page(self):
        self.ocr.read.side_effect = [[], self.rows]
        device = self.wake([capture(SHOP, seconds=3)] * 3 + [capture(RECEIVED)])
        self.assertEqual(self.routes, ["page_common_activity", "page_main"])
        self.assertFalse(device.actions)
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))

        self.ocr.read.side_effect = [[], self.rows, self.rows]
        device = self.wake([capture(SHOP, seconds=3)] * 4 + [capture(RECEIVED)])
        self.assertEqual(self.routes, ["page_common_activity", "page_main"])
        self.assertEqual(device.actions, [(3, "swipe")])
        self.assertTrue(scheduling.should_schedule_after_battle(self.config))
        self.assertFalse(scheduling.is_activity_checked_today(self.config, EVENT_ID))

    def test_before_first_closure_missing_page_still_reaches_takeover(self):
        self.at = datetime.fromisoformat("2026-12-16T16:00:00+08:00")
        for failure in (1, 2, 3):
            device = self.wake([capture(SHOP, seconds=3)] * 10)
            self.assertEqual([a for _, a in device.actions], ["swipe", "swipe"])
            self.assertEqual(self.routes, ["page_common_activity"])
            self.assertEqual(self.runner.failure_record["LimitedActivity"], failure)
            self.at += timedelta(minutes=30)
            self.assertEqual(self.config.cross_get("LimitedActivity.Scheduler.NextRun"),
                             self.at.astimezone().replace(tzinfo=None))
            self.assertTrue(scheduling.should_schedule_after_battle(self.config))
        self.notify.assert_called_once()
        self.assertIn("RequestHumanTakeover", self.notify.call_args.kwargs["content"])
        self.exit.assert_called_once_with(1)

    def test_unreadable_or_unrelated_sidebar_cannot_defer(self):
        for rows in ([], self.rows[1:], [self.rows[0], SimpleNamespace(ocr_text="其他", box=(10, 230, 150, 265))]):
            self.ocr.read.return_value = rows
            device = self.wake([capture(SHOP, seconds=3)] * 34)
            self.assertFalse(device.click_areas)
            if len(rows) < 2:
                self.assertFalse(device.actions)
            self.assertEqual(self.routes, ["page_common_activity"])
            self.assertTrue(scheduling.should_schedule_after_battle(self.config))
        self.assertEqual(self.runner.failure_record["LimitedActivity"], 3)
        self.notify.assert_called_once()
        self.exit.assert_called_once_with(1)

    def test_other_reward_still_processed_and_can_wake_after_missing_maid(self):
        self.config.cross_set("LimitedActivity.LimitedActivity.GetCompletionRecord", True)
        device = self.wake([capture(ATTENDANCE)] * 2 + [capture(SHOP, seconds=3)] * 10)
        self.assertEqual(self.routes, ["page_common_activity", "page_main"])
        self.assertEqual([a for _, a in device.actions], ["swipe", "swipe"])
        self.assertIsNotNone(self.config.cross_get(scheduling._checked_path(
            self.config, "completion_record_2026_10_29")))
        self.assertFalse(scheduling.should_schedule_after_battle(self.config))
        self.config.cross_set("LimitedActivity.LimitedActivity.GetEpicPathDailyReward", True)
        with patch.object(self.config, "task_call") as wake:
            scheduling.schedule_activity_after_battle(self.config)
            wake.assert_called_once_with("LimitedActivity", force_call=False)


class RoyalMaidTests(ActivityReplayCase):
    def test_after_asia_reset_missing_sidebar_exits_without_claim_while_europe_remains_open(self):
        info = load_info()
        asia_end = datetime.fromisoformat("2026-12-17T02:00:00+08:00")
        europe_last = datetime.fromisoformat("2026-12-17T10:59:59+08:00")
        europe_end = datetime.fromisoformat("2026-12-17T11:00:00+08:00")
        self.assertIsNone(info.current("royal_maid_missions_kr_asia_jp", "OVERSEA", asia_end))
        self.assertIsNotNone(info.current("royal_maid_missions_europe", "OVERSEA", europe_last))
        replay = self.replay(CommonActivityBatch, [capture(SHOP, seconds=3)] * 8)
        config = replay.task.config
        config.LimitedActivity_GetRoyalMaidReward = True

        def active(at):
            events = calendar.active_activities(config, at, task="LimitedActivity", assets_lang="global_cn")
            return any(event.event_id == EVENT_ID for event in events)

        self.assertTrue(active(asia_end))
        self.assertTrue(active(europe_last))
        self.assertFalse(active(europe_end))
        # A real exchange page with a simulated stable list lacking the mission.
        rows = [SimpleNamespace(ocr_text=text, box=(10, y, 150, y + 40))
                for text, y in (("交易所", 150), ("其他", 220))]
        keyword, marker, _ = replay.task.ACTIVITIES["royal_maid"]
        worker = RoyalMaidReplay([capture(AVAILABLE)], self.clock)
        pending = {EVENT_ID: (keyword, marker, worker.task)}
        # Two unrelated labels cannot prove absence, even after a regional reset.
        with patch("tasks.activity.common_activity.ActivityListOcr") as ocr, patch.object(
            scheduling, "aware_time", return_value=asia_end
        ):
            ocr.return_value.read.return_value = rows
            self.assertFalse(replay.task._run_pending(pending))
        self.assertIn(EVENT_ID, pending)
        self.assertEqual([action for _, action in replay.actions], ["swipe", "swipe"])
        self.assertFalse(worker.actions)
        self.assertFalse(config.values)

    def test_claim_once_and_confirm_all_eleven_receipts(self):
        replay = RoyalMaidReplay([capture(AVAILABLE)] * 4 + [capture(RECEIVED)], self.clock)
        self.assertTrue(replay.task.run_claim(navigate=False))
        self.assertEqual(replay.actions, [(0, "MAID_CLAIM_ALL")])
        self.assertEqual(replay.index, 4)
        self.assertFalse(replay.task.config.values)

    def test_already_received_finishes_without_clicking(self):
        replay = RoyalMaidReplay([capture(RECEIVED)], self.clock)
        self.assertTrue(replay.task.run_claim(navigate=False))
        self.assertFalse(replay.actions)
        self.assertFalse(replay.task.config.values)

    def test_partial_rewards_skip_received_and_leave_unearned_slots_alone(self):
        replay = RoyalMaidReplay([
            capture(AVAILABLE, settled=(0,)),
            capture(AVAILABLE, settled=(0, 1)),
        ], self.clock)
        with patch("tasks.activity.royal_maid.Ocr") as ocr:
            ocr.return_value.ocr_single_line.return_value = "127/400"
            self.assertTrue(replay.task.run_claim(navigate=False))
        self.assertEqual(replay.actions, [(0, "MAID_CLAIM_ALL")])
        _, _, (left, top, right, bottom) = replay.click_areas[0]
        self.assertTrue(left <= 470 < right and top <= 444 < bottom)
        self.assertFalse(replay.task.config.values)

    def test_missing_earned_receipt_never_clicks_a_second_slot(self):
        replay = RoyalMaidReplay(
            [capture(AVAILABLE)] + [capture(AVAILABLE, settled=(0,), seconds=5)] * 8,
            self.clock,
        )
        self.assertFalse(replay.task.run_claim(navigate=False))
        self.assertEqual(replay.actions, [(0, "MAID_CLAIM_ALL")])

    def test_dropped_claim_can_retry_same_slot(self):
        replay = RoyalMaidReplay([capture(AVAILABLE)] * 6 + [capture(RECEIVED)], self.clock)
        self.assertTrue(replay.task.run_claim(navigate=False))
        replay.assert_retried(self, "MAID_CLAIM_ALL", 2)
        self.assertEqual(len(replay.actions), 2)
        self.assertEqual(replay.click_areas[0][2], replay.click_areas[1][2])

    def test_already_received_notice_then_verify(self):
        replay = RoyalMaidReplay([capture(NOTICE), capture(RECEIVED)], self.clock)
        self.assertTrue(replay.task.run_claim(navigate=False))
        self.assertEqual(replay.actions, [(0, "MAID_REWARD_NOTICE")])

    def test_exchange_page_is_never_clicked(self):
        replay = RoyalMaidReplay([capture(SHOP, seconds=5)] * 9, self.clock)
        self.assertFalse(replay.task.run_claim(navigate=False))
        self.assertFalse(replay.actions)

    def test_calendar_scope_and_battle_recheck_use_the_saved_option(self):
        config = RoyalMaidReplay([capture(RECEIVED)], self.clock).task.config
        config.LimitedActivity_GetRoyalMaidReward = True
        now = datetime.fromisoformat("2026-11-26T15:30:00+08:00")
        windows = calendar.active_activities(config, now, task="LimitedActivity", assets_lang="global_cn")
        event = next(window for window in windows if window.event_id == EVENT_ID)
        self.assertFalse(calendar.active_activities(config, now, task="LimitedActivity", assets_lang="global_en"))
        config.Emulator_PackageName = server.VALID_SERVER["CN-Official"]
        cn_windows = calendar.active_activities(config, now, task="LimitedActivity", assets_lang="cn")
        self.assertNotIn(EVENT_ID, [window.event_id for window in cn_windows])
        config.Emulator_PackageName = server.VALID_SERVER["OVERSEA-Play"]
        with patch.object(scheduling, "active_activities", return_value=(event,)):
            self.assertTrue(scheduling.should_schedule_after_battle(config))
            config.cross_set("LimitedActivity.LimitedActivity.GetRoyalMaidReward", False)
            self.assertFalse(scheduling.should_schedule_after_battle(config, arena=True))
