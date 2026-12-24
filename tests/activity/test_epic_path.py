"""Epic-path daily task recognition, receipts and bounded claim replays."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from module.base.utils import area_in_area, area_offset
from module.config import server
from tests.support.offline import ROOT, fixture_image

server.set_lang("global_cn")

from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_common import (
    COMMON_ACTIVITY_CHECK,
    COMMON_ACTIVITY_LIST,
)
from tasks.activity.assets.assets_activity_epic_path import (
    EPIC_PATH_CHECK,
    EPIC_PATH_DAILY_TASK_CHECK,
    EPIC_PATH_REWARD_POPUP_CHECK,
    EPIC_PATH_TASK_LIST,
    EPIC_PATH_TASK_RECEIVED,
    OCR_EPIC_PATH_TASK,
)
from tasks.activity.calendar import active_activities, load_calendar
from tasks.activity.common_activity import CommonActivityBatch
from tasks.activity.epic_path import EpicPath
from tasks.activity.limited_activity import LimitedActivityEntry
from tasks.activity.navigation import ActivityListOcr
from tasks.activity.scheduling import (
    is_activity_checked_in_window,
    is_activity_checked_today,
    is_activity_completed,
    should_schedule_after_battle,
)
from tests.support.activity_replay import (
    ATTENDANCE,
    AVAILABLE,
    DAILY,
    EPIC_DAILY_AFTER,
    EPIC_DAILY_READY,
    EPIC_HOME_CLAIMED,
    EPIC_HOME_READY,
    EPIC_REWARD,
    HOME,
    HOME_AFTER,
    ActivityReplayCase,
    capture,
)

MANIFEST = ROOT / "tests/fixtures/historical/manifest.json"
NEUTRAL_EPIC_REWARD = "20261102-225549-949"
EPIC_REWARD_ONLY = "epic-path-reward-only-20261211"


class EpicPathRecognitionTests(ActivityReplayCase):
    def test_epic_reward_background_variant_is_a_popup_not_daily_navigation(self):
        image = fixture_image(MANIFEST, NEUTRAL_EPIC_REWARD)
        self.assertTrue(EPIC_PATH_REWARD_POPUP_CHECK.match_template_color(image))
        self.assertFalse(EPIC_PATH_DAILY_TASK_CHECK.match_template_color(image))
        self.assertFalse(EPIC_PATH_CHECK.match_template_color(image))
        self.assertFalse(EPIC_PATH_REWARD_POPUP_CHECK.match_template_color(image // 2))
        daily = fixture_image(MANIFEST, EPIC_DAILY_READY)
        self.assertFalse(EPIC_PATH_REWARD_POPUP_CHECK.match_template_color(daily))

    def test_real_ocr_reads_four_daily_task_rows(self):
        replay = self.replay(EpicPath, [capture(DAILY)])
        results = Ocr(EPIC_PATH_TASK_LIST, lang='cn').detect_and_ocr(replay.image)
        rows = replay.task._daily_rows(results)
        self.assertIsNotNone(rows, [(r.ocr_text, r.box) for r in results])
        self.assertEqual(set(rows), EpicPath.DAILY_TASKS)
        self.assertTrue(all(state == 'incomplete' for (state, _) in rows.values()))


class EpicPathReplayTests(ActivityReplayCase):
    def setUp(self):
        super().setUp()
        self.set_activity_time(datetime.fromisoformat("2026-10-29T21:33:19+08:00"))

    def replay(self, task, frames):
        r = super().replay(task, frames)
        if task is CommonActivityBatch:
            # These expiry captures exercise the October tabs only. The winter
            # tab has a later deadline and would still warrant a visit.
            r.task.config.LimitedActivity_GetNilWinterReward = False
        if task is EpicPath:
            r.task.activity_id = "epic_path_2026_10_29"
            if frames[0].get("fixture") == EPIC_REWARD_ONLY:
                self.set_activity_time(datetime.fromisoformat("2026-12-11T08:49:00+08:00"))
        return r

    def _run_final_second(self, frames, *, attendance=False):
        # Use the production calendar and entry, not a manually built pending
        # list. Wall time advances with the same clock as the real UI timers.
        r = self.replay(CommonActivityBatch, frames)
        self.set_activity_time(datetime.fromisoformat("2026-12-18T01:59:59+08:00"))
        r.task.config.LimitedActivity_GetCompletionRecord = attendance

        with ExitStack() as stack:
            if attendance:
                # Both real events expire together. Extend only the companion
                # window in memory to exercise an independently valid visit.
                periods = tuple(replace(e, end=e.end + timedelta(hours=1)) if e.mode == "completion_record"
                                else e for e in load_calendar())
                stack.enter_context(patch("tasks.activity.calendar.load_calendar", return_value=periods))
            route = stack.enter_context(patch.object(CommonActivityBatch, "ui_goto"))
            stack.enter_context(patch.object(CommonActivityBatch, "ui_page_appear", return_value=True))
            check = stack.enter_context(patch("tasks.activity.entry.is_activity_checked_in_window",
                                              wraps=is_activity_checked_in_window))
            delay = stack.enter_context(patch("tasks.activity.entry.delay_next_activity_check"))
            self.assertTrue(LimitedActivityEntry(r.task.config, device=r).run())
            self.assertIn("epic_path_2026_10_29", [c.args[1].event_id for c in check.call_args_list])
            self.assertEqual([c.args[0].name for c in route.call_args_list], ["page_common_activity", "page_main"])
            delay.assert_called_once_with(r.task.config, task="LimitedActivity")
            self.assertFalse(r.task.config.delays)
        return r

    def test_epic_expiry_during_login(self):
        # The batch is admitted before checking the app. A probe or a login
        # can each finish after the only reason to navigate has expired.
        for stage in ("admission", "probe", "running", "login", "direct"):
            for elapsed in (0.75, 1, 1.25):
                with self.subTest(stage=stage, seconds=elapsed):
                    self._check_login_cutoff(stage, elapsed)

        # Login is shared. A later deadline still authorizes the other tab.
        with (
            patch("tests.support.activity_replay.ActivityReplay.app_is_running", return_value=False),
            patch("tasks.login.login.Login.app_start", side_effect=lambda: self.clock.advance(1)) as login,
        ):
            r = self._run_final_second([capture(ATTENDANCE)], attendance=True)
        login.assert_called_once()
        self.assertFalse(r.actions)
        self.assertEqual(len(r.task.config.values), 1)
        self.assertIn("completion_record_2026_10_29", next(iter(r.task.config.values)))

    def _check_login_cutoff(self, stage, elapsed):
        direct = stage == "direct"
        cls = EpicPath if direct else CommonActivityBatch
        r = self.replay(cls, [capture(EPIC_REWARD_ONLY)])
        self.set_activity_time(datetime.fromisoformat("2026-12-18T01:59:59+08:00"))
        r.task.config.LimitedActivity_GetCompletionRecord = False

        def checked(config, event):
            result = is_activity_checked_in_window(config, event)
            if stage == "admission" and event.mode == "epic_path":
                self.clock.advance(elapsed)
            return result

        def probe():
            if stage in ("probe", "running"):
                self.clock.advance(elapsed)
            return stage == "running"

        def start():
            if stage == "login":
                self.clock.advance(elapsed)

        def admitted(*args, **kwargs):
            events = active_activities(*args, **kwargs)
            self.clock.advance(elapsed)
            return events

        with (
            patch.object(r, "app_is_running", side_effect=probe) as running,
            patch("tasks.login.login.Login.app_start", side_effect=start) as login,
            patch("tasks.activity.entry.is_activity_checked_in_window", side_effect=checked),
            patch("tasks.activity.epic_path.active_activities", side_effect=admitted),
            patch("tasks.activity.entry.delay_next_activity_check"),
            patch.object(cls, "ui_goto") as route,
            patch.object(CommonActivityBatch, "ui_page_appear", return_value=True),
        ):
            if direct:
                self.assertTrue(r.task.run_claim())
            else:
                self.assertTrue(LimitedActivityEntry(r.task.config, device=r).run())
        live = elapsed < 1
        pages = ["page_common_activity"] if direct else ["page_common_activity", "page_main"]
        expected_login = stage == "login" or (live and stage in ("admission", "probe"))
        self.assertEqual((login.call_count, [c.args[0].name for c in route.call_args_list]),
                         (int(expected_login), pages if live else []))
        self.assertEqual(running.call_count, int(not direct and (live or stage != "admission")))
        self.assertEqual(bool(r.task.config.values), live)
        self.assertFalse(r.actions)

    def test_epic_expiry_during_gesture_interval(self):
        # Advance time after the real interval allows the action, not during
        # OCR. The third frame lets an erroneous gesture be observed.
        for direct in (False, True):
            for visible in (True, False):
                for delay in (0.25, 0.5, 0.75):
                    with self.subTest(direct=direct, visible=visible, seconds=delay):
                        self._check_gesture_cutoff(direct, visible, delay)

    def _check_gesture_cutoff(self, direct, visible, delay):
        cls = EpicPath if direct else CommonActivityBatch
        original = cls.interval_is_reached
        button = EPIC_PATH_CHECK if visible else COMMON_ACTIVITY_LIST
        attempts = []

        def interval(task, control, interval=5):
            allowed = original(task, control, interval=interval)
            if control is button and allowed:
                attempts.append((task.device.index, interval))
                self.clock.advance(delay)
            return allowed

        frames = ([capture(AVAILABLE)] * 3 if visible else
                  [capture("royal-maid-claim-ready"), capture("royal-maid-exchange-page"),
                   capture("royal-maid-exchange-page")])
        with patch.object(cls, "interval_is_reached", interval):
            if direct:
                r = self.replay(EpicPath, frames)
                self.set_activity_time(datetime.fromisoformat("2026-12-18T01:59:59+08:00"))
                with patch.object(r.task, "ui_goto"):
                    self.assertTrue(r.task.run_claim())
            else:
                r = self._run_final_second(frames)
        self.assertEqual(attempts, [(1, 2)])
        self.assertEqual(r.actions, [(1, "史诗之路" if visible else "swipe")] if delay < 0.5 else [])
        self.assertEqual(r.index, 2 if delay < 0.5 else 1)
        self.assertFalse(r.task.config.values)

    def test_epic_expiry_during_scroll_search(self):
        # These two real sidebars have different pixels but neither shows
        # Epic Path. Exercise both OCR passes, including the production cache.
        detect = ActivityListOcr.detect_and_ocr
        reads = []

        def delayed_detect(ocr, image):
            rows = detect(ocr, image)
            reads.append(self.clock.now)
            if len(reads) <= 2:
                self.assertTrue(rows)
                self.assertFalse(any("史诗之路" in row.ocr_text for row in rows))
            if len(reads) == 2:
                self.clock.advance(delay)
            return rows

        with patch.object(ActivityListOcr, "detect_and_ocr", delayed_detect):
            for direct in (False, True):
                for delay in (0.25, 0.5, 0.75):
                    with self.subTest(direct=direct, ocr_seconds=delay):
                        reads.clear()
                        frames = [capture("royal-maid-claim-ready"), capture("royal-maid-exchange-page"),
                                  capture("royal-maid-exchange-page")]
                        if direct:
                            r = self.replay(EpicPath, frames)
                            self.set_activity_time(datetime.fromisoformat("2026-12-18T01:59:59+08:00"))
                            with patch.object(r.task, "ui_goto") as route:
                                self.assertTrue(r.task.run_claim())
                            route.assert_called_once()
                        else:
                            r = self._run_final_second(frames)
                        self.assertEqual(len(reads), 2)
                        self.assertEqual(reads[1] - reads[0], 0.5)
                        # A third frame allows the pre-fix request to be
                        # observed even though the next loop retires the tab.
                        self.assertEqual(r.actions, [(1, "swipe")] if delay < 0.5 else [])
                        self.assertEqual(r.index, 2 if delay < 0.5 else 1)
                        self.assertFalse(r.task.config.values)

            # Only the companion is still valid. Keep its first scroll
            # and require a stable current title before the visit.
            reads.clear()
            delay = 0.5
            r = self._run_final_second([capture("royal-maid-claim-ready"), capture("royal-maid-exchange-page"),
                                        capture(AVAILABLE), capture(AVAILABLE), capture(ATTENDANCE)], attendance=True)
            self.assertEqual(r.actions, [(1, "swipe"), (3, "完成记录")])
            self.assertEqual(r.index, 4)
            self.assertEqual(len(r.task.config.values), 1)
            self.assertIn("completion_record_2026_10_29", next(iter(r.task.config.values)))

    def test_epic_expiry_during_sidebar(self):
        # The same unselected sidebar is stable only on the second frame.
        for elapsed in (0.5, 1, 2):
            with self.subTest(elapsed=elapsed):
                r = self._run_final_second([capture(AVAILABLE), capture(AVAILABLE, seconds=elapsed),
                                            capture(EPIC_REWARD_ONLY, seconds=0.25)])
                self.assertEqual(r.actions, [(1, "史诗之路")] if elapsed < 1 else [])
                self.assertEqual(is_activity_completed(r.task.config, "epic_path_2026_10_29"), elapsed < 1)
                if elapsed >= 1:
                    self.assertFalse(r.task.config.values)
        read = ActivityListOcr.read

        def delayed_read(ocr, image, *, consecutive):
            rows = read(ocr, image, consecutive=consecutive)
            if consecutive:
                self.clock.advance(0.5)
            return rows

        with patch.object(ActivityListOcr, "read", delayed_read):
            r = self._run_final_second([capture(AVAILABLE), capture(AVAILABLE)])
            direct = self.replay(EpicPath, [capture(AVAILABLE), capture(AVAILABLE)])
            self.set_activity_time(datetime.fromisoformat("2026-12-18T01:59:59+08:00"))
            with patch.object(direct.task, "ui_goto"):
                self.assertTrue(direct.task.run_claim())
            self.assertEqual((direct.index, direct.actions, direct.task.config.values), (1, [], {}))
        self.assertEqual((r.index, r.actions, r.task.config.values), (1, [], {}))
        countdown = EpicPath._daily_tasks_closed

        def delayed_countdown(task, lang):
            closed = countdown(task, lang)
            self.assertTrue(closed)
            self.clock.advance(1)
            return closed

        with patch.object(EpicPath, "_daily_tasks_closed", delayed_countdown):
            r = self._run_final_second([capture(EPIC_REWARD_ONLY)])
        self.assertFalse(r.actions)
        self.assertFalse(r.task.config.values)
        # A request sent in time must not block another active sidebar
        # destination if the old tab never acknowledges the transition.
        r = self._run_final_second([capture(AVAILABLE)] * 5 + [capture(ATTENDANCE)], attendance=True)
        self.assertEqual([name for _, name in r.actions], ["史诗之路", "完成记录"])
        self.assertGreaterEqual(r.actions[1][0], 3)
        self.assertEqual(len(r.task.config.values), 1)
        self.assertIn("completion_record_2026_10_29", next(iter(r.task.config.values)))
        for navigate in (True, False):
            with self.subTest(direct=True, navigate=navigate):
                r = self.replay(EpicPath, [capture(AVAILABLE)])
                self.set_activity_time(datetime.fromisoformat("2026-12-18T02:00:00+08:00"))
                with patch.object(r.task, "ui_goto") as route:
                    self.assertTrue(r.task.run_claim(navigate=navigate))
                route.assert_not_called()
                self.assertFalse(r.actions)
                self.assertFalse(r.task.config.values)

    def test_epic_expiry_between_requests(self):
        for elapsed in (1, 2):
            with self.subTest(stage="open", elapsed=elapsed):
                r = self._run_final_second([capture(AVAILABLE), capture(AVAILABLE, seconds=0.25),
                                            capture(EPIC_HOME_READY, seconds=elapsed - 0.25),
                                            capture(DAILY), capture(EPIC_HOME_CLAIMED)])
                self.assertEqual(r.actions, [(1, "史诗之路")])
                self.assertFalse(r.task.config.values)
            with self.subTest(stage="claim", elapsed=elapsed):
                r = self._run_final_second([capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY, seconds=elapsed),
                                            capture(EPIC_REWARD), capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
                self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_PATH_TASK_CLOSE")])
                self.assertFalse(r.task.config.values)
        read = EpicPath._daily_rows

        def delayed_rows(task, results, offset):
            rows = read(task, results, offset)
            self.assertEqual(rows["stamina", 100][0], "pending")
            self.clock.advance(0.5)
            return rows

        with patch.object(EpicPath, "_daily_rows", delayed_rows):
            r = self._run_final_second([capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY),
                                        capture(EPIC_HOME_CLAIMED)])
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_PATH_TASK_CLOSE")])
        self.assertFalse(r.task.config.values)
        # Closing the dialog before the deadline is not a confirmed daily
        # visit. The same all-received list can only be recorded on return.
        for delay in (0.25, 0.5):
            with self.subTest(return_after=delay), patch.object(Ocr, "detect_and_ocr", return_value=daily_ocr("received")):
                r = self._run_final_second([capture(EPIC_HOME_READY), capture(DAILY, epic_receipts=(0, 1, 2, 3)),
                                            capture(EPIC_HOME_CLAIMED, seconds=delay)])
                self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_PATH_TASK_CLOSE")])
                self.assertEqual(len(r.task.config.values), int(delay < 0.5))
        # The original in-time request owns its popup and receipt even
        # beyond expiry. A stale claimable row cannot cause a second claim.
        r = self._run_final_second([capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY),
                                    capture(EPIC_REWARD), capture(EPIC_DAILY_READY, seconds=3),
                                    capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_CLAIM_stamina_100"),
                                     (2, "TOUCH_TO_CLOSE"), (4, "EPIC_PATH_TASK_CLOSE")])
        self.assertEqual(r.index, 5)
        self.assertFalse(r.task.config.values)

    def test_epic_calendar_scope(self):
        event = "epic_path_2026_10_29"
        for package, lang, when, expected in (
            ("OVERSEA-Play", "global_cn", "01:59:59", True),
            ("OVERSEA-Play", "global_cn", "02:00:00", False),
            ("OVERSEA-Play", "global_en", "01:59:59", False),
            ("CN-Official", "cn", "01:59:59", False),
            ("CN-Official", "cn", "03:00:00", False),
        ):
            config = SimpleNamespace(Emulator_PackageName=package)
            now = datetime.fromisoformat(f"2026-12-18T{when}+08:00")
            events = active_activities(config, now, task="LimitedActivity", assets_lang=lang)
            self.assertEqual(event in {e.event_id for e in events}, expected, (package, lang, when))

    def test_epic_shifted_rows_and_countdown(self):
        r = self.replay(EpicPath, [capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY),
                                   capture(EPIC_REWARD), capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        r.image = np.roll(r.image, (8, -12), axis=(0, 1))
        for frame, shift in ((EPIC_DAILY_READY, (11, -14)), (EPIC_DAILY_AFTER, (-9, 13))):
            r.images[frame] = np.roll(fixture_image(MANIFEST, frame), shift, axis=(0, 1))
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_CLAIM_stamina_100"),
                                     (2, "TOUCH_TO_CLOSE"), (3, "EPIC_PATH_TASK_CLOSE")])
        self.assertTrue(area_in_area(r.click_areas[1][2], area_offset((903, 206, 1081, 273), (-14, 11)), 0))
        self.assertFalse(r.task.config.values)
        r = self.replay(EpicPath, [capture(EPIC_REWARD_ONLY, seconds=2.2)] * 23)
        r.image = np.roll(r.image, (12, -14), axis=(0, 1))
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual((r.index, r.actions), (0, []))
        self.assertTrue(is_activity_completed(r.task.config, r.task.activity_id))

    def test_epic_control_boundaries(self):
        r = self.replay(EpicPath, [capture(DAILY, epic_receipts=(1, 2, 3))])
        for score in (0.849, 0.85, 0.896):
            rows = r.task._daily_rows(daily_ocr("pending", control_score=score))
            if score < 0.85:
                self.assertIsNone(rows)
            else:
                self.assertEqual([s for s, _ in rows.values()], ["pending", "received", "received", "received"])
                for i, (_, target) in enumerate(rows.values()):
                    self.assertTrue(area_in_area(target.button, area_offset((903, 206, 1081, 273), (0, 120 * i)), 0))
                    self.assertNotEqual(target.area, target.button)
        self.assertIsNone(r.task._daily_rows(daily_ocr("received")))
        for invalid in ((966, 280, 1020, 321), (964, 347, 1020, 370), (1015, 220, 1110, 252)):
            rows = daily_ocr("pending")
            rows[1].box = invalid
            self.assertIsNone(r.task._daily_rows(rows))
        r = self.replay(EpicPath, [capture(DAILY, epic_receipts=(0, 1, 2, 3))])
        self.assertIsNone(r.task._daily_rows(daily_ocr("pending")))

    def test_epic_reward_only_phase_exits_without_click_or_daily_receipt(self):
        r = self.replay(EpicPath, [capture(EPIC_REWARD_ONLY, seconds=2.2)] * 48)
        event = SimpleNamespace(mode="epic_path", event_id=r.task.activity_id)
        with patch("tasks.activity.scheduling.active_activities", return_value=[event]):
            self.assertTrue(should_schedule_after_battle(r.task.config))
            self.assertTrue(r.task.run_claim(navigate=False))
            self.assertFalse(should_schedule_after_battle(r.task.config))
        self.assertFalse(is_activity_completed(r.task.config, "epic_path_next"))
        self.assertEqual(r.actions, [])
        self.assertEqual(r.index, 0)
        self.assertTrue(is_activity_completed(r.task.config, r.task.activity_id))
        self.assertTrue(is_activity_checked_today(r.task.config, r.task.activity_id))
        self.assertEqual(len(r.task.config.values), 1)
        record = next(iter(r.task.config.values.values()))
        self.assertEqual(record["reason"], "daily_tasks_closed")

    def test_epic_dim_entry_with_unconfirmed_phase_never_clicks_or_records(self):
        pending = capture(EPIC_HOME_READY, dim=0.6, dim_area=(375, 626, 463, 694), seconds=2.2)
        for countdown in ("剩余7天0小时0分", "剩余6天", ""):
            with self.subTest(countdown=countdown):
                r = self.replay(EpicPath, [pending] * 48)
                with patch("tasks.activity.epic_path.Ocr.ocr_single_line", return_value=countdown) as ocr:
                    self.assertFalse(r.task.run_claim(navigate=False))
                self.assertGreater(ocr.call_count, 0)
                self.assertEqual(r.actions, [])
                self.assertFalse(r.task.config.values)

        r = self.replay(EpicPath, [pending, capture(EPIC_HOME_READY), capture(DAILY), capture(HOME_AFTER)])
        with patch("tasks.activity.epic_path.Ocr.ocr_single_line", return_value=""):
            self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.actions, [(1, "EPIC_PATH_TASK_ENTRY"), (2, "EPIC_PATH_TASK_CLOSE")])

    def test_epic_real_unfinished_daily_closes_without_clicking_go(self):
        r = self.replay(EpicPath, [capture(HOME), capture(DAILY), capture(HOME_AFTER)])
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_PATH_TASK_CLOSE")])
        self.assertFalse(r.task.config.values)

    def test_epic_real_rewards_reorder_tasks_and_preserve_arena_recheck(self):
        r = self.replay(EpicPath, [capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY),
                        capture(EPIC_REWARD), capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, "EPIC_CLAIM_stamina_100"),
                                    (2, "TOUCH_TO_CLOSE"), (3, "EPIC_PATH_TASK_CLOSE")])
        self.assertFalse(r.task.config.values)
        self.assertEqual(r.index, 4)

    def test_epic_delayed_popup_and_receipt_never_replay_tab_or_claim(self):
        # Dimmed daily frames and delayed receipt frames are explicit simulated
        # timing, not a continuous recording of the user's device. Clicks never
        # advance the frames; the popup must be dismissed and the same task's
        # receipt must actually arrive before this claim is released.
        popup = dict(capture(EPIC_REWARD), fixture=NEUTRAL_EPIC_REWARD)
        frames = ([capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY)]
                  + [capture(EPIC_DAILY_READY, dim=0.6)] * 6 + [popup] * 7
                  + [capture(EPIC_DAILY_READY)] * 7
                  + [capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        r = self.replay(EpicPath, frames)
        click = r.click

        def checked_click(button):
            self.assertNotEqual(button.name, "EPIC_PATH_DAILY_TASK_CHECK",
                                "A dimmed daily or reward overlay cannot authorize a tab switch")
            if button.name == "EPIC_CLAIM_stamina_100":
                self.assertFalse(r.clicks(button.name), "A reward already shown must not be claimed again")
            click(button)

        r.click = checked_click
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.clicks("EPIC_CLAIM_stamina_100"), [1])
        self.assertFalse(r.clicks("EPIC_CLAIM_stamina_200"))
        self.assertEqual(r.clicks("TOUCH_TO_CLOSE")[0], 8)
        r.assert_retried(self, "TOUCH_TO_CLOSE", 2)
        self.assertEqual(r.clicks("EPIC_PATH_TASK_CLOSE"), [22])
        self.assertEqual(r.index, 23)
        self.assertFalse(r.task.config.values)

    def test_epic_missing_reward_on_dimmed_daily_times_out_without_tab_clicks(self):
        for claim_started in (False, True):
            with self.subTest(claim_started=claim_started):
                initial = [capture(EPIC_HOME_READY)] + ([capture(EPIC_DAILY_READY)] if claim_started else [])
                r = self.replay(EpicPath, initial + [capture(EPIC_DAILY_READY, dim=0.6, seconds=1)] * 48)
                self.assertFalse(r.task.run_claim(navigate=False))
                expected = [(0, "EPIC_PATH_TASK_ENTRY")]
                if claim_started:
                    expected.append((1, "EPIC_CLAIM_stamina_100"))
                self.assertEqual(r.actions, expected)
                self.assertFalse(r.task.config.values)

    def test_epic_unselected_daily_tab_requires_a_bright_usable_dialog(self):
        # There is no season-tab capture. Simulate only an unselected daily
        # label, keeping the real dialog close control bright. Season rows
        # must not be OCRed; subsequent daily/reward/receipt frames are real.
        inactive = capture(EPIC_DAILY_READY, dim=0.6, dim_area=(254, 102, 366, 163))
        r = self.replay(EpicPath, [capture(EPIC_HOME_READY)] + [inactive] * 7
                        + [capture(EPIC_DAILY_READY), capture(EPIC_REWARD),
                           capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        read_rows = Ocr(EPIC_PATH_TASK_LIST, lang="cn").detect_and_ocr
        with patch("tasks.activity.epic_path.Ocr.detect_and_ocr", wraps=read_rows) as ocr:
            self.assertTrue(r.task.run_claim(navigate=False))
        r.assert_retried(self, "EPIC_PATH_DAILY_TASK_CHECK", 2)
        self.assertEqual(ocr.call_count, 2)
        self.assertEqual(r.clicks("EPIC_CLAIM_stamina_100"), [8])
        self.assertEqual(r.clicks("TOUCH_TO_CLOSE"), [9])
        self.assertEqual(r.clicks("EPIC_PATH_TASK_CLOSE"), [10])
        self.assertFalse(r.task.config.values)

    def test_epic_real_receipts_before_reward_keep_pending_task(self):
        r = self.replay(EpicPath, [capture(EPIC_HOME_READY), capture(EPIC_DAILY_READY)]
                        + [capture(EPIC_DAILY_AFTER)] * 3 + [capture(EPIC_REWARD),
                        capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        self.assertTrue(r.task.run_claim(navigate=False))
        self.assertEqual(r.clicks("TOUCH_TO_CLOSE"), [5])
        self.assertEqual(r.clicks("EPIC_PATH_TASK_CLOSE"), [6])
        self.assertFalse(r.task.config.values)

    def test_epic_real_claim_and_popup_retry_with_production_intervals(self):
        r = self.replay(EpicPath, [capture(EPIC_HOME_READY)] + [capture(EPIC_DAILY_READY)] * 7
                        + [capture(EPIC_REWARD)] * 7 + [capture(EPIC_DAILY_AFTER), capture(EPIC_HOME_CLAIMED)])
        self.assertTrue(r.task.run_claim(navigate=False))
        r.assert_retried(self, "EPIC_CLAIM_stamina_100", 2)
        r.assert_retried(self, "TOUCH_TO_CLOSE", 2)
        self.assertFalse(r.clicks("EPIC_CLAIM_stamina_200"))
        self.assertFalse(r.task.config.values)

    def test_epic_real_received_marks_follow_task_identity_after_reorder(self):
        for name, expected in ((EPIC_DAILY_READY, {("stamina", 100): "pending", ("stamina", 200): "pending",
                                                 ("arena", 3): "incomplete", ("arena", 5): "incomplete"}),
                               (EPIC_DAILY_AFTER, {("stamina", 100): "received", ("stamina", 200): "received",
                                                  ("arena", 3): "incomplete", ("arena", 5): "incomplete"})):
            with self.subTest(name=name):
                r = self.replay(EpicPath, [capture(name)])
                results = Ocr(EPIC_PATH_TASK_LIST, lang="cn").detect_and_ocr(r.image)
                rows = r.task._daily_rows(results)
                self.assertIsNotNone(rows)
                self.assertEqual({key: state for key, (state, _) in rows.items()}, expected)
                if name == EPIC_DAILY_READY:
                    self.assertLess(rows[("stamina", 100)][1].button[1], rows[("arena", 3)][1].button[1])
                else:
                    self.assertGreater(rows[("stamina", 100)][1].button[1], rows[("arena", 3)][1].button[1])

    def test_epic_real_control_markers_reject_other_rows_and_overlays(self):
        before = [button.search for button in EPIC_PATH_TASK_RECEIVED.iter_buttons()]
        for name in (EPIC_HOME_READY, EPIC_DAILY_READY, EPIC_REWARD, EPIC_DAILY_AFTER, EPIC_HOME_CLAIMED):
            with self.subTest(name=name):
                r = self.replay(EpicPath, [capture(name)])
                self.assertEqual(r.task.match_template_color(EPIC_PATH_CHECK),
                                 name in (EPIC_HOME_READY, EPIC_HOME_CLAIMED))
                self.assertEqual(r.task.match_template_color(COMMON_ACTIVITY_CHECK),
                                 name in (EPIC_HOME_READY, EPIC_HOME_CLAIMED))
                self.assertEqual(r.task.match_template_color(EPIC_PATH_DAILY_TASK_CHECK),
                                 name in (EPIC_DAILY_READY, EPIC_DAILY_AFTER))
                self.assertEqual(r.task.match_template_color(EPIC_PATH_REWARD_POPUP_CHECK), name == EPIC_REWARD)
                states = [r.task._received_in_row((904, frame.area[1], 1080, frame.area[3]))
                          for frame in OCR_EPIC_PATH_TASK.buttons]
                self.assertEqual(states, [False, False, True, True] if name == EPIC_DAILY_AFTER else [False] * 4)
        self.assertEqual([button.search for button in EPIC_PATH_TASK_RECEIVED.iter_buttons()], before)

    def test_epic_synthetic_claim_waits_for_popup_and_returns_to_event(self):
        for index, key in enumerate(("arena_3", "arena_5", "stamina_100", "stamina_200")):
            with self.subTest(identity=key):
                other = tuple(i for i in range(4) if i != index)
                r = self.replay(EpicPath, [capture(HOME), capture(DAILY, epic_receipts=other)]
                                + [capture(DAILY, epic_receipts=(0, 1, 2, 3))] * 4
                                + [capture(EPIC_REWARD), capture(DAILY, epic_receipts=(0, 1, 2, 3)), capture(HOME_AFTER)])
                with patch("tasks.activity.epic_path.Ocr") as ocr:
                    ocr.return_value.detect_and_ocr.side_effect = lambda image, r=r, i=index: daily_ocr(
                        "pending" if r.index == 1 else "received", control_score=0.85, pending=i)
                    self.assertTrue(r.task.run_claim(navigate=False))
                self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY"), (1, f"EPIC_CLAIM_{key}"),
                                             (6, "TOUCH_TO_CLOSE"), (7, "EPIC_PATH_TASK_CLOSE")])
                self.assertTrue(area_in_area(r.click_areas[1][2], area_offset((903, 206, 1081, 273), (0, 120 * index)), 0))
                self.assertEqual(r.index, 8)
                self.assertTrue(r.task.config.values)

    def test_epic_unknown_status_never_closes_or_marks_done(self):
        r = self.replay(EpicPath, [capture(HOME)] + [capture(DAILY, seconds=1)] * 48)
        with patch("tasks.activity.epic_path.Ocr") as ocr:
            ocr.return_value.detect_and_ocr.return_value = daily_ocr("unknown")
            self.assertFalse(r.task.run_claim(navigate=False))
        self.assertEqual(r.actions, [(0, "EPIC_PATH_TASK_ENTRY")])
        self.assertFalse(r.task.config.values)

    def test_epic_parser_rejects_partial_duplicate_and_wrong_task_set(self):
        r = self.replay(EpicPath, [capture(DAILY, epic_receipts=(0, 1, 2, 3))])
        worker = r.task
        results = daily_ocr("received")
        self.assertIsNotNone(worker._daily_rows(results))
        self.assertIsNone(worker._daily_rows(results[:-2]))
        results[2].ocr_text = results[0].ocr_text
        self.assertIsNone(worker._daily_rows(results))

    def test_epic_open_and_close_retries_use_separate_production_intervals(self):
        r = self.replay(EpicPath, [capture(HOME)] * 7
                        + [capture(DAILY, epic_receipts=(0, 1, 2, 3))] * 7 + [capture(HOME_AFTER)])
        with patch("tasks.activity.epic_path.Ocr") as ocr:
            ocr.return_value.detect_and_ocr.return_value = daily_ocr("received")
            self.assertTrue(r.task.run_claim(navigate=False))
        r.assert_retried(self, "EPIC_PATH_TASK_ENTRY", 2)
        r.assert_retried(self, "EPIC_PATH_TASK_CLOSE", 2)
        self.assertEqual(r.clicks("EPIC_PATH_TASK_CLOSE")[0], 7)
        self.assertTrue(r.task.config.values)


def daily_ocr(state, *, control_score=1, pending=0):
    """Synthetic full-completion counters; real captures cover stamina only."""
    rows = []
    for index, (family, total) in enumerate((("arena", 3), ("arena", 5), ("stamina", 100), ("stamina", 200))):
        top = OCR_EPIC_PATH_TASK.buttons[index].area[1]
        label = "畅玩竞技场" if family == "arena" else "消耗行动力(购买光谱核心除外)"
        rows.append(SimpleNamespace(ocr_text=f"{label}({total}/{total})", box=(206, top + 30, 780, top + 60), score=1))
        if state == "unknown" or state == "pending" and index == pending:
            text = "???" if state == "unknown" else "领取"
            rows.append(SimpleNamespace(ocr_text=text, box=(964, top + 30, 1020, top + 60), score=control_score))
    return rows
