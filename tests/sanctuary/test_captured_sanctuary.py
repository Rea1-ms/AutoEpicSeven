"""Pixel regressions on global-cn captures; replays are explicitly repeated views."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from module.config import server

server.set_lang('global_cn')

from tasks.base.assets.assets_base_popup import POPUP_CANCEL  # noqa: E402
from tasks.sanctuary.monthly import (  # noqa: E402
    CUSTODY, OCR_PURIFY_TIMES_FULL, OCR_PURIFY_TIMES_NOT_FULL, OcrPurifyTimes,
    REWARDS_TIER_A, REWARDS_TIER_B, REWARDS_TIER_S,
)
from tasks.sanctuary.monthly_deposit import (  # noqa: E402
    current_reward_icon_similarity, deposit_tiers_increased, match_deposit_tiers,
    match_duplicate_reward_slot, reward_icon_unchanged,
)
from tasks.sanctuary.sanctuary import Sanctuary  # noqa: E402
from tasks.sanctuary.assets.assets_sanctuary_forest_of_elves import ALTAR_OF_GROWTH, CLAIM_REWARDS  # noqa: E402
from tests.support.offline import ControlledClock, record_action  # noqa: E402
from tests.support.sanctuary import CapturedMonthlyReplay, DailyForestReplay, captured_screenshot  # noqa: E402


CAPTURES = (
    '20261001-160533-108', '20261001-160538-174', '20261001-160544-910',
    '20261001-160549-774', '20261001-160552-887', '20261001-160555-309',
    '20261001-160557-977', '20261001-160606-837',
)
S_ONE = ('S', None, None, None, None)
S_TWO = ('S', 'S', None, None, None)
S_TWO_A = ('S', 'S', 'A', None, None)


def task_for_image(image):
    task = Sanctuary.__new__(Sanctuary)
    task.device = SimpleNamespace(image=image)
    task.appear = lambda asset, interval=0, **kwargs: asset.match_template(image, **kwargs)
    return task


class CapturedMonthlyTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_cn')

    def test_monthly_deposit_slots_in_captured_frames(self):
        from tasks.sanctuary.assets.assets_sanctuary_heart_of_eulerbis import (
            CURRENT_REWARD_ITEM,
            DEPOSIT_REWARD_ITEM,
        )

        expected = (S_ONE, S_ONE, (None,) * 5, S_TWO, S_TWO, S_TWO, S_TWO, S_TWO_A)
        images = [captured_screenshot(key) for key in CAPTURES]
        for fixture_id, image, tiers in zip(CAPTURES, images, expected):
            with self.subTest(fixture=fixture_id):
                self.assertEqual(match_deposit_tiers(image), tiers)
                self.assertIsNone(match_duplicate_reward_slot(image, 'S', tiers))
        self.assertIsNone(current_reward_icon_similarity(images[1], images[2]))
        self.assertLess(current_reward_icon_similarity(images[5], images[6]), 0.80)
        self.assertTrue(reward_icon_unchanged(images[1], images[3], 0))
        self.assertFalse(reward_icon_unchanged(images[1], images[3], 1))

        # Compose the real chest before/after storage. The other S is a book.
        # Test both the original geometry and a relocated, wider-pitch row.
        self.check_chest_slots(images, 823, 318, 87, 339, 306)
        with patch.object(CURRENT_REWARD_ITEM.matched_button, 'area', (228, 202, 308, 290)), \
                patch.object(DEPOSIT_REWARD_ITEM.matched_button, 'area', (764, 220, 824, 286)), \
                patch.object(DEPOSIT_REWARD_ITEM.matched_button, 'search', (764, 220, 1200, 286)):
            self.check_chest_slots(images, 764, 220, 94, 228, 202)

    def check_chest_slots(self, images, x, y, pitch, cx, cy):
        chest = images[3][318:384, 910:970]
        base = images[1].copy()
        base[306:394, 339:419] = 0
        base[cy:cy + 88, cx:cx + 80] = images[1][306:394, 339:419]
        other = base.copy()
        other[cy:cy + 88, cx:cx + 80] = images[6][306:394, 339:419]
        self.assertLess(current_reward_icon_similarity(base, other), 0.80)
        for slot in range(5):
            left = x + slot * pitch
            exact = base.copy()
            exact[y:y + 66, left:left + 60] = chest
            displaced = base.copy()
            displaced[y:y + 66, left + 6:left + 66] = chest
            self.assertIsNone(match_duplicate_reward_slot(displaced, 'S', ('S',) * 5))
            self.assertFalse(reward_icon_unchanged(exact, displaced, slot))
            for dx, dy in ((0, 0), (-2, 2), (2, -2)):
                with self.subTest(layout=x, slot=slot, dx=dx, dy=dy):
                    shifted = base.copy()
                    shifted[y + dy:y + dy + 66, left + dx:left + dx + 60] = chest
                    self.assertEqual(match_duplicate_reward_slot(shifted, 'S', ('S',) * 5), slot)
                    self.assertTrue(reward_icon_unchanged(exact, shifted, slot))
                    self.assertIsNone(match_duplicate_reward_slot(shifted, 'SS', ('S',) * 5))
                    self.assertIsNone(match_duplicate_reward_slot(shifted, 'S', (None,) * 5))

    def test_captured_s_custody_adds_one_slot(self):
        before = match_deposit_tiers(captured_screenshot(CAPTURES[1]))
        after = match_deposit_tiers(captured_screenshot(CAPTURES[3]))
        self.assertEqual((before, after), (S_ONE, S_TWO))
        self.assertTrue(deposit_tiers_increased(before, after))

    def test_captured_a_custody_adds_one_slot(self):
        before = match_deposit_tiers(captured_screenshot(CAPTURES[6]))
        after = match_deposit_tiers(captured_screenshot(CAPTURES[7]))
        self.assertEqual((before, after), (S_TWO, S_TWO_A))
        self.assertTrue(deposit_tiers_increased(before, after))
        # Put the captured candidate back on the cleared pedestal. Hiding
        # only the units digit of the stored 50 must invalidate the match.
        duplicate = captured_screenshot(CAPTURES[7])
        duplicate[306:394, 339:419] = captured_screenshot(CAPTURES[6])[306:394, 339:419]
        self.assertEqual(match_duplicate_reward_slot(duplicate, 'A', after), 2)
        hidden = duplicate.copy()
        hidden[368:384, 1027:1039] = 0
        self.assertIsNone(match_duplicate_reward_slot(hidden, 'A', after))
        self.assertFalse(reward_icon_unchanged(duplicate, hidden, 2))

    def test_refreshes_do_not_change_the_deposit_count(self):
        tiers = [match_deposit_tiers(captured_screenshot(fixture_id)) for fixture_id in CAPTURES[4:7]]
        self.assertEqual(tiers, [S_TWO] * 3)
        for before, after in zip(tiers, tiers[1:]):
            self.assertFalse(deposit_tiers_increased(before, after))

    def check_settle(self, before_id, after_id, expected):
        before = match_deposit_tiers(captured_screenshot(before_id))
        # These repeats model fresh screenshot requests seeing an unchanged
        # view. They are not two independently captured adjacent frames and
        # do not claim the entire manual sequence was run by the automation.
        repeats = 2 if expected else 16
        with ControlledClock() as clock:
            flow = CapturedMonthlyReplay(before_id, [after_id] * repeats, clock)
            result = flow.task._wait_monthly_custody_settle(None, before)
        self.assertEqual(result, expected)
        self.assertEqual(flow.frames_read, repeats)
        self.assertEqual(flow.actions, [])

    def check_fixed_frames(self, target, frames, expected_actions):
        """Real item/control pixels; simulated balance, heart level and frame timing."""
        task = Sanctuary.__new__(Sanctuary)
        task.config = SimpleNamespace(SanctuaryMonthly_RewardTier=target)
        task.interval_timer = {}
        task._ocr_heart_level = lambda ocr: 11
        task.handle_touch_to_close = lambda **kwargs: False
        task.ui_additional = task.handle_network_error = lambda: False
        actions = []
        index = 0

        def screenshot():
            nonlocal index
            self.assertLess(index, len(frames), 'Unexpected extra observation')
            task.device.image = frames[index][0]
            index += 1
            clock.advance(1)

        def counter(*args, **kwargs):
            balance = frames[index - 1][1]
            return balance, 10 - balance, 10, 'not_full'

        task._ocr_purify_times = counter
        task.device = SimpleNamespace(
            image=frames[0][0], screenshot=screenshot, stuck_record_add=lambda button: None,
            click=lambda button: actions.append(record_action((index, button.name))),
            click_record_clear=lambda: None,
        )
        with ControlledClock() as clock:
            self.assertEqual(task._monthly_purify(), Sanctuary.MONTHLY_STATUS_EXHAUSTED)
        self.assertEqual(actions, expected_actions)
        self.assertEqual(index, len(frames))

    def test_custody_settle_accepts_captured_s_with_gray_button(self):
        self.assertFalse(CUSTODY.match_color(captured_screenshot(CAPTURES[3]), threshold=10))
        self.check_settle(CAPTURES[1], CAPTURES[3], True)
        before, after = (captured_screenshot(CAPTURES[i]) for i in (1, 3))
        # Two baseline observations, late receipt, two new observations, exit.
        self.check_fixed_frames('S', [(before, 0)] * 3 + [(after, 0)] * 3, [(2, 'CUSTODY')])

        # A hidden grade returning above an existing chest is not a receipt.
        masked = after.copy()
        masked[384:419, 908:972] = 0
        self.assertEqual(match_deposit_tiers(masked), S_ONE)
        with ControlledClock() as clock:
            flow = CapturedMonthlyReplay(CAPTURES[3], [CAPTURES[3]] * 16, clock)
            self.assertFalse(flow.task._wait_monthly_custody_settle(None, S_ONE, masked))
        self.assertEqual(flow.frames_read, 16)
        self.assertEqual(flow.actions, [])

    def test_custody_settle_accepts_captured_a_with_gray_button(self):
        self.assertFalse(CUSTODY.match_color(captured_screenshot(CAPTURES[7]), threshold=10))
        self.check_settle(CAPTURES[6], CAPTURES[7], True)
        before, after = (captured_screenshot(CAPTURES[i]) for i in (6, 7))
        self.check_fixed_frames('A', [(before, 0)] * 2 + [(after, 0)] * 3, [(2, 'CUSTODY')])

    def test_unchanged_capture_cannot_confirm_custody(self):
        self.check_settle(CAPTURES[1], CAPTURES[1], False)

    def test_monthly_controls_and_popup_in_captured_frames(self):
        enabled = (False, True, False, False, True, True, True, False)
        for index, fixture_id in enumerate(CAPTURES):
            with self.subTest(fixture=fixture_id):
                image = captured_screenshot(fixture_id)
                task = task_for_image(image)
                self.assertEqual(CUSTODY.match_color(image, threshold=10), enabled[index])
                self.assertFalse(task._is_monthly_claimed())
                self.assertIs(task._is_monthly_deposit_box_full(), None if index == 2 else False)
                self.assertEqual(POPUP_CANCEL.match_template(image), index == 2)
                if index == 2:
                    self.assertFalse(deposit_tiers_increased(S_ONE, match_deposit_tiers(image)))
        for index, asset in ((1, REWARDS_TIER_S), (4, REWARDS_TIER_B), (5, REWARDS_TIER_A), (6, REWARDS_TIER_A)):
            self.assertTrue(asset.match_template(captured_screenshot(CAPTURES[index])))

        # The last debit may precede the new reward. Both are A, but the
        # crystal cannot count as a fresh leaf. No extra reroll on old frames.
        crystal, leaf = (captured_screenshot(CAPTURES[i]) for i in (5, 6))
        obscured = crystal.copy()
        obscured[306:394, 339:419] = 0
        self.check_fixed_frames('S', [(crystal, 10), (crystal, 0), (crystal, 0),
                                      (obscured, 0), (obscured, 0), (leaf, 0), (leaf, 0)], [(1, 'PURIFY')])

        # Simulate a grey duplicate by restoring the left reward on the
        # post-custody page. A different A and a slot change both break the
        # two-frame authorization. The final draw is below target.
        stored = captured_screenshot(CAPTURES[7])
        different = stored.copy()
        different[300:435, 320:440] = crystal[300:435, 320:440]
        duplicate = stored.copy()
        duplicate[300:435, 320:440] = leaf[300:435, 320:440]
        moved = duplicate.copy()
        moved[310:419, 1071:1158] = duplicate[310:419, 984:1071]
        moved[310:419, 984:1071] = duplicate[310:419, 1071:1158]
        self.assertIsNone(task_for_image(duplicate)._monthly_duplicate_slot('A', different, S_TWO_A))
        self.assertEqual(task_for_image(duplicate)._monthly_duplicate_slot('A', duplicate, S_TWO_A), 2)
        self.assertEqual(task_for_image(moved)._monthly_duplicate_slot('A'), 3)
        below = captured_screenshot(CAPTURES[4])
        self.check_fixed_frames('A', [(different, 10)] * 2 + [(moved, 10), (duplicate, 10), (duplicate, 10),
                                    (duplicate, 0), (below, 0), (below, 0)], [(5, 'PURIFY')])

    def test_resource_balance_ocr_in_captured_frames(self):
        full = OcrPurifyTimes(OCR_PURIFY_TIMES_FULL, lang='cn')
        not_full = OcrPurifyTimes(OCR_PURIFY_TIMES_NOT_FULL, lang='cn')
        for index, balance in ((0, 310), (1, 300), (3, 300), (4, 290), (5, 280), (6, 270), (7, 270)):
            with self.subTest(fixture=CAPTURES[index]):
                task = task_for_image(captured_screenshot(CAPTURES[index]))
                current, _, cost, layout = task._ocr_purify_times(full, not_full, preferred_layout='not_full')
                self.assertEqual((current, cost, layout), (balance, 10, 'not_full'))

    def test_capture_loader_rejects_another_server(self):
        with self.assertRaisesRegex(ValueError, 'Capture server mismatch'):
            captured_screenshot(CAPTURES[1], expected_server='cn')


class CapturedForestTests(unittest.TestCase):
    def test_forest_page_and_three_claimable_rewards(self):
        server.set_lang('global_cn')
        image = captured_screenshot('20260517-230524-881')
        self.assertTrue(ALTAR_OF_GROWTH.match_template(image))
        matches = CLAIM_REWARDS.match_multi_template(image)
        centers = sorted((int((item.area[0] + item.area[2]) / 2),
                          int((item.area[1] + item.area[3]) / 2)) for item in matches)
        self.assertEqual(centers, [(995, 262), (995, 378), (995, 493)])
        task = task_for_image(image)
        self.assertEqual(
            [task._daily_claim_reward_kind(item) for item in sorted(matches, key=lambda item: item.area[1])],
            ["Penguin", "Flower", "Morogora"],
        )
        self.assertEqual(match_deposit_tiers(image), (None,) * 5)
        self.assertIsNone(task_for_image(image)._is_monthly_deposit_box_full())


class DailyForestReviewTests(unittest.TestCase):
    def setUp(self):
        previous = server.lang
        self.addCleanup(server.set_lang, previous)
        server.set_lang("global_cn")

    def test_other_claim_kinds_do_not_review_flower_daily(self):
        for kind in ("Penguin", "Morogora", "Unknown", "Care", None):
            with self.subTest(kind=kind), ControlledClock() as clock:
                flow = DailyForestReplay(clock)
                first = {"care": True} if kind == "Care" else {"rewards": [kind]} if kind else {}
                self.assertTrue(flow.run([first] + [{}] * 14))
                self.assertEqual(flow.actions, ["CARE" if kind == "Care" else kind] if kind else [])
                flow.task.config.task_call.assert_not_called()
                flow.task.config.task_delay.assert_called_once_with(target=flow.target)

    def test_flower_claim_requests_one_review_and_does_not_mark_daily_complete(self):
        with ControlledClock() as clock:
            flow = DailyForestReplay(clock)
            self.assertTrue(flow.run([{"rewards": ["Flower"]}] + [{}] * 14))
        self.assertEqual(flow.actions, ["Flower"])
        flow.task.config.task_call.assert_called_once_with("MissionReward", force_call=False)
        flow.task.config.task_delay.assert_called_once_with(target=flow.target)
        flow.task.config.cross_set.assert_not_called()

    def test_mixed_claims_remain_sequential_and_only_request_one_review(self):
        all_rewards = {"rewards": ["Morogora", "Flower", "Penguin"]}
        last_two = {"rewards": ["Morogora", "Flower"]}
        last_one = {"rewards": ["Morogora"]}
        with ControlledClock() as clock:
            flow = DailyForestReplay(clock)
            self.assertTrue(flow.run([all_rewards] + [last_two] * 3 + [last_one] * 3 + [{}] * 14))
        self.assertEqual(flow.actions, ["Penguin", "Flower", "Morogora"])
        self.assertEqual(flow.action_frames, [1, 4, 7])
        flow.task.config.task_call.assert_called_once_with("MissionReward", force_call=False)

    def test_flower_review_does_not_leak_into_the_next_penguin_collection(self):
        with ControlledClock() as clock:
            flow = DailyForestReplay(clock)
            self.assertTrue(flow.run([{"rewards": ["Flower"]}] + [{}] * 14))
            flow.task.config.task_call.assert_called_once_with("MissionReward", force_call=False)
            flow.task.config.task_call.reset_mock()
            self.assertTrue(flow.run([{"rewards": ["Penguin"]}] + [{}] * 14))
        self.assertEqual(flow.actions, ["Flower", "Penguin"])
        flow.task.config.task_call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
