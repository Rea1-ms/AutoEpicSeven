"""Shared activity title, page-marker and selected-tab navigation checks."""

from datetime import datetime
from unittest.mock import patch

from module.config import server
from tests.support.offline import ROOT, fixture_image, record_frame

server.set_lang("global_cn")

from tasks.activity.assets.assets_activity_common import COMMON_ACTIVITY_CHECK, COMMON_ACTIVITY_LIST
from tasks.activity.assets.assets_activity_completion_record import (
    COMPLETION_RECORD_CHECK,
)
from tasks.activity.assets.assets_activity_detective_search import (
    DETECTIVE_SEARCH_CHECK,
)
from tasks.activity.assets.assets_activity_epic_path import (
    EPIC_PATH_CHECK,
)
from tasks.activity.assets.assets_activity_nil_winter import NIL_WINTER_CHECK
from tasks.activity.calendar import load_calendar
from tasks.activity.completion_record import CompletionRecord
from tasks.activity.epic_path import EpicPath
from tasks.activity.legacy.detective_search_2026_10_29.detective_search import DetectiveSearch
from tasks.activity.navigation import ActivityListOcr, ActivityNavigationMixin
from tasks.activity.nil_winter import NilWinter
from tests.support.activity_replay import (
    ATTENDANCE,
    AVAILABLE,
    DAILY,
    HOME,
    HOME_AFTER,
    POPUP,
    RECEIVED,
    ActivityReplay,
    ActivityReplayCase,
    capture,
)

MANIFEST = ROOT / "tests/fixtures/historical/manifest.json"


class ActivityNavigationRecognitionTests(ActivityReplayCase):
    @staticmethod
    def window(lang):
        family = 'CN' if lang == 'cn' else 'OVERSEA'
        return next(w for w in load_calendar() if w.mode == 'nil_winter' and w.server_family == family)

    def test_winter_pages_are_not_previous_event_pages(self):
        self.set_activity_time(datetime.fromisoformat("2026-12-18T10:00:00+08:00"))
        self.addCleanup(server.set_lang, server.lang)
        tasks, exchange = "共度温暖冬日", "倪尔的礼物兑换所"
        for lang, expected, frames in (
            ("global_cn", [tasks, exchange], (
                "winter_asia_tasks_middle_0_of_200_01",
                "winter_asia_exchange_currency_0_01",
                "winter_asia_tasks_middle_200_of_200_01",
            )),
            ("cn", [exchange, tasks], (
                "winter_cn_tasks_middle_0_of_200_01",
                "winter_cn_exchange_currency_0_01",
                "winter_cn_tasks_middle_20_of_200_01",
            )),
        ):
            server.set_lang(lang)
            reader = ActivityListOcr(COMMON_ACTIVITY_LIST, lang="cn")
            for index, name in enumerate(frames):
                with self.subTest(lang=lang, frame=name):
                    image = fixture_image(MANIFEST, name)
                    self.assertTrue(COMMON_ACTIVITY_CHECK.match_template_color(image))
                    rows = reader.read(image, consecutive=index > 0)
                    labels = [row.ocr_text for row in rows]
                    first = labels.index("特别活动") + 1
                    self.assertEqual(labels[first:first + 4], expected + ["史诗之路", "完成记录"])
                    self.assertEqual(NIL_WINTER_CHECK.match_template_color(image), index != 1)
                    if lang == "cn":
                        # A short countdown shifts the clock outside its original
                        # search area. The fixed activity title must still work.
                        no_clock = image.copy()
                        no_clock[:65, 1000:] = 0
                        record_frame("synthetic:winter-cn-no-clock")
                        self.assertTrue(COMMON_ACTIVITY_CHECK.match_template_color(no_clock))
                        no_clock[:65, :150] = 0
                        self.assertFalse(COMMON_ACTIVITY_CHECK.match_template_color(no_clock))
                    if index != 1 and name != "winter_asia_tasks_middle_200_of_200_01":
                        replay = ActivityReplay(NilWinter, [capture(name)], self.clock)
                        replay.task.activity_window = self.window(lang)
                        self.assertTrue(replay.task.run_claim(navigate=True))
                        self.assertFalse(replay.actions)
                        self.assertFalse(replay.task.config.values)
                    # Only the international client has these full-page assets.
                    # A nearby sidebar title must not qualify as its open page.
                    if lang == "global_cn":
                        for marker in ActivityNavigationMixin.FULL_PAGE_MARKERS:
                            self.assertFalse(marker.match_template_color(image), marker.name)

    def test_winter_claim_retries_and_verifies_each_card(self):
        ready = "winter_asia_tasks_middle_200_of_200_01"
        notice = "royal-maid-reward-notice"
        receipts = fixture_image(MANIFEST, "winter_cn_partial")
        self.addCleanup(server.set_lang, server.lang)
        self.set_activity_time(datetime.fromisoformat("2026-12-18T10:00:00+08:00"))

        class WinterReplay(ActivityReplay):
            def screenshot(self):
                super().screenshot()
                # Simulate different arrival orders with the two real winter ticks.
                for index in self.frame.get('claimed', ()):
                    x, y = (798, 888)[index % 2], (337, 448, 559)[index // 2]
                    self.image[y-42:y+36, x-41:x+41] = receipts[406:484, x-41:x+41]
                    record_frame('synthetic:winter-card-received')

        def run(frames, expected=True):
            window = self.window(server.lang)
            replay = WinterReplay(NilWinter, frames, self.clock)
            replay.task.activity_window = window
            replay.task.activity_id = window.event_id
            self.assertEqual(replay.task.run_claim(), expected)
            return replay

        server.set_lang("cn")
        received = run([capture("winter_cn_partial")])
        self.assertFalse(received.actions)
        self.assertFalse(received.task.config.values)
        server.set_lang("global_cn")
        window = self.window("global_cn")
        grouped = run([capture("winter_asia_ready"), capture(notice),
                       capture("winter_asia_ready", claimed=(0, 1, 4, 5))])
        self.assertEqual(grouped.actions, [(0, "NIL_WINTER_CLAIM_0"), (1, "TOUCH_TO_CLOSE")])
        self.assertFalse(grouped.task.config.values)
        both = capture(ready, claimed=(2, 3))
        partial = run([capture(ready), capture(ready), capture(ready, seconds=2),
                       capture(notice), capture(ready, seconds=3), both])
        self.assertEqual(partial.actions, [(0, "NIL_WINTER_CLAIM_2"), (2, "NIL_WINTER_CLAIM_2"),
                                           (3, "TOUCH_TO_CLOSE")])
        self.assertEqual(partial.click_areas[0][2], (762, 414, 769, 421))
        self.assertFalse(partial.task.config.values)
        separate = run([capture(ready), capture(ready, claimed=(2,)), both])
        self.assertEqual(separate.actions, [(0, "NIL_WINTER_CLAIM_2"), (1, "NIL_WINTER_CLAIM_3")])
        done = run([capture(ready, claimed=range(6))])
        self.assertFalse(done.actions)
        self.assertIn('SpecialActivity.ActivityRuntime.CheckedEvents.nil_winter_2026_12_17.OVERSEA',
                      done.task.config.values)
        missing = run([capture(ready), capture(ready, claimed=(3,), seconds=36)], expected=False)
        self.assertEqual(missing.actions, [(0, "NIL_WINTER_CLAIM_2")])
        self.assertFalse(missing.task.config.values)
        with patch('tasks.activity.navigation.aware_time', side_effect=[window.start, window.end, window.end]):
            expired = run([capture(ready), capture(ready)])
        self.assertFalse(expired.actions)
        self.assertFalse(expired.task.config.values)

    def test_activity_title_identifies_epic_path_without_clock(self):
        image = fixture_image(MANIFEST, "20261029-203759-503")
        self.assertTrue(COMMON_ACTIVITY_CHECK.match_template_color(image))

    def test_sidebar_ocr_rechecks_changed_pixels_and_discontinuous_frames(self):
        image = fixture_image(MANIFEST, HOME).copy()
        reader = ActivityListOcr(COMMON_ACTIVITY_LIST, lang="cn")
        left, top, right, _ = COMMON_ACTIVITY_LIST.area
        with patch.object(reader, "detect_and_ocr", wraps=reader.detect_and_ocr) as ocr:
            first = reader.read(image, consecutive=False)
            self.assertTrue(first)
            # Update the same buffer, first outside, then inside the OCR input.
            image[top, right, 0] ^= 1
            self.assertIs(reader.read(image, consecutive=True), first)
            self.assertEqual(ocr.call_count, 1)
            image[top, left, 0] ^= 1
            changed = reader.read(image, consecutive=True)
            self.assertEqual(ocr.call_count, 2)
            self.assertIs(reader.read(image.copy(), consecutive=True), changed)
            reader.read(image, consecutive=False)
            self.assertEqual(ocr.call_count, 3)

    def test_title_rejects_both_dialog_overlays(self):
        for name in (HOME, AVAILABLE, RECEIVED, HOME_AFTER, ATTENDANCE, POPUP, DAILY):
            with self.subTest(name=name):
                image = fixture_image(MANIFEST, name)
                self.assertEqual(COMMON_ACTIVITY_CHECK.match_template_color(image), name not in (POPUP, DAILY))

    def test_page_markers_are_mutually_exclusive_and_reject_overlays(self):
        for name in (HOME, AVAILABLE, RECEIVED, HOME_AFTER, ATTENDANCE, POPUP, DAILY):
            image = fixture_image(MANIFEST, name)
            for button, expected in ((EPIC_PATH_CHECK, name in (HOME, HOME_AFTER)),
                                     (DETECTIVE_SEARCH_CHECK, name in (AVAILABLE, RECEIVED)),
                                     (COMPLETION_RECORD_CHECK, name == ATTENDANCE)):
                with self.subTest(name=name, button=button.name):
                    self.assertEqual(button.match_template_color(image), expected)


class ActivityNavigationReplayTests(ActivityReplayCase):
    def test_fixed_page_markers_preserve_search_bounds_and_skip_sidebar_ocr(self):
        for task, name, marker in ((CompletionRecord, ATTENDANCE, COMPLETION_RECORD_CHECK),
                                   (DetectiveSearch, AVAILABLE, DETECTIVE_SEARCH_CHECK),
                                   (EpicPath, HOME, EPIC_PATH_CHECK)):
            r = self.replay(task, [capture(name)])
            before = [b.search for b in marker.iter_buttons()]
            with patch("module.ocr.ocr.Ocr.detect_and_ocr") as ocr:
                self.assertTrue(r.task.select_activity("unused", marker))
                ocr.assert_not_called()
            self.assertEqual([b.search for b in marker.iter_buttons()], before)
            self.assertFalse(r.actions)
