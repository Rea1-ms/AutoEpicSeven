"""Royal Maid point rewards, using the observed one-tap claim transition."""

from datetime import datetime
from unittest.mock import patch

from module.config import server
from tasks.activity import calendar, scheduling
from tasks.activity.royal_maid import RoyalMaid
from tests.support.activity_replay import (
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


class RoyalMaidTests(ActivityReplayCase):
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
