"""Daily free goods: captured observations and explicit interrupted purchases."""

import unittest
from contextlib import ExitStack
from unittest.mock import Mock

from module.base.timer import Timer
from module.config import server
from module.exception import SessionInterrupted
from tests.support.interaction import scene
from tests.support.offline import ControlledClock, record_frame
from tests.support.store_purchase import (
    AVAILABLE,
    CLAIMED,
    REWARD,
    StorePurchaseReplay,
    captured_frame,
    free_plan,
)

server.set_lang('global_cn')

from tasks.base.assets.assets_base_popup import TOUCH_TO_CLOSE
from tasks.store.assets.assets_store_items import DAILY_FREE_ITEM
from tasks.store.purchase import ItemPurchasePlan


def shelf(*, available=False):
    return scene('FREE_STORE_CHECK', *(['DAILY_FREE_ITEM'] if available else []))


class PurchaseReplayTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_cn')
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.clock = self.stack.enter_context(ControlledClock())

    def replay(self, frames):
        return StorePurchaseReplay(frames, self.clock)

    def assert_no_confirm(self, replay):
        self.assertFalse(replay.clicks('BUY_CONFIRM_SINGLE'), replay.actions)
        self.assertFalse(replay.clicks('BUY_CONFIRM_MULTI'), replay.actions)

    def assert_local_failure(self, replay):
        started = self.clock.now
        result = replay.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (False, 0))
        self.assertLess(self.clock.now - started, 60, replay.actions)
        return result

    def test_foreign_payment_is_cancelled_before_selecting_new_item(self):
        for stale_confirm in ('BUY_CONFIRM_SINGLE', 'BUY_CONFIRM_MULTI'):
            with self.subTest(stale_confirm=stale_confirm):
                r = self.replay([shelf(available=True)]
                                + [scene(stale_confirm, 'POPUP_CANCEL', 'DAILY_FREE_ITEM')] * 5
                                + [scene(), shelf(available=True), scene('BUY_CONFIRM_SINGLE'), shelf()])
                result = r.task._purchase_item(ItemPurchasePlan('ordinary', DAILY_FREE_ITEM, direct_click=True))
                self.assertEqual((result.success, result.quantity), (True, 1))
                self.assertTrue(r.clicks('POPUP_CANCEL'), r.actions)
                self.assertTrue(all(1 <= index <= 5 for index in r.clicks('POPUP_CANCEL')), r.actions)
                self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [7], r.actions)
                self.assertEqual(r.clicks('BUY_CONFIRM_SINGLE'), [8], r.actions)
                self.assertEqual(r.clicks('BUY_CONFIRM_MULTI'), [], r.actions)

    def test_unreadable_paid_quantity_exits_on_local_deadline(self):
        plans = [
            ItemPurchasePlan('period limit', DAILY_FREE_ITEM, desired_quantity=2, quantity_strategy='target',
                             purchase_limit=3, remaining_counter_preset=object()),
            ItemPurchasePlan('selection', DAILY_FREE_ITEM, desired_quantity=3, quantity_strategy='max'),
        ]
        for item in plans:
            with self.subTest(item=item.name):
                r = self.replay([shelf(available=True)] * 2 + [scene('BUY_CONFIRM_MULTI', seconds=2)] * 60)
                r.task._ocr_remaining_purchase_times = lambda _: 0
                r.task._ocr_purchase_counter = lambda _: (0, 0, 0)
                started = self.clock.now
                result = r.task._purchase_item(item)
                self.assertEqual((result.success, result.quantity), (False, 0))
                self.assertLessEqual(self.clock.now - started, 17)
                self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
                self.assert_no_confirm(r)

    def test_interrupted_purchase_cannot_confirm_a_replacement_dialog(self):
        item = ItemPurchasePlan('limited', DAILY_FREE_ITEM, desired_quantity=2, quantity_strategy='target')
        for interruption in (scene(), scene('BUY_CONFIRM_SINGLE'),
                             scene('NETWORK_ERROR_ABNORMAL', 'TOUCH_TO_CLOSE')):
            with self.subTest(interruption=interruption):
                r = self.replay([shelf(available=True)] * 2 + [
                    scene('BUY_CONFIRM_MULTI', 'BUY_TIMES_PLUS', count=(1, 2, 3)), interruption,
                    scene('BUY_CONFIRM_MULTI', count=(2, 1, 3)), shelf(),
                ])
                r.task._ocr_purchase_counter = lambda _: r.frame['count']
                result = r.task._purchase_item(item)
                self.assertFalse(result.success)
                self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
                self.assert_no_confirm(r)

    def test_submitted_purchase_cannot_retry_after_dialog_disappears(self):
        r = self.replay([shelf(available=True)] * 2 + [
            scene('BUY_CONFIRM_SINGLE'), scene(), scene('BUY_CONFIRM_SINGLE'), shelf(),
        ])
        result = r.task._purchase_item(ItemPurchasePlan('ordinary', DAILY_FREE_ITEM))
        self.assertFalse(result.success)
        self.assertEqual(r.clicks('BUY_CONFIRM_SINGLE'), [2], r.actions)

    def test_disconnect_only_replays_store_before_any_claim_or_payment(self):
        paid = ItemPurchasePlan('ordinary', DAILY_FREE_ITEM)
        available = shelf(available=True)
        disconnect = scene('NETWORK_ERROR_DISCONNECT')
        confirm = scene('BUY_CONFIRM_SINGLE')
        for item, observations, selections, payments, retry in (
            (paid, [disconnect], [], [], True),
            (paid, [available, disconnect], [2], [], True),
            (paid, [available, confirm, disconnect], [2], [3], False),
            (paid, [available, confirm, shelf(), disconnect], [2], [3], False),
            (free_plan(), [available, scene('TOUCH_TO_CLOSE'), scene(page='title')], [2], [], False),
        ):
            with self.subTest(item=item.name, observations=observations):
                r = self.replay([available, available] + observations)
                r.task._purchase_switch_cooldown = Timer(1, count=0)
                r.task.purchase_stats = {}
                r.task.ui_goto = Mock()
                r.task._build_free_store_items = Mock(return_value=[item])
                r.task._is_login_startup_state = lambda replay=r: replay.frame['page'] == 'title'
                r.task.ui_additional = r.task.handle_ui_recovery
                with self.assertRaises(SessionInterrupted) as caught:
                    r.task.run()
                self.assertIs(caught.exception.retry_task, retry)
                if retry:
                    r.task.config.task_delay.assert_not_called()
                else:
                    r.task.config.task_delay.assert_called_once_with(server_update=True)
                self.assertEqual(r.clicks('DAILY_FREE_ITEM'), selections, r.actions)
                self.assertEqual(r.clicks('BUY_CONFIRM_SINGLE'), payments, r.actions)
                self.assertEqual(r.index, len(r.frames) - 1)

    def test_single_requested_unit_checks_multi_dialog_quantity(self):
        r = self.replay([shelf(available=True)] * 2
                        + [scene('BUY_CONFIRM_MULTI', 'BUY_MIN', count=(3, 0, 3))] * 5
                        + [scene('BUY_CONFIRM_MULTI', 'BUY_MIN', count=(1, 2, 3)), shelf()])
        r.task._ocr_remaining_purchase_times = lambda _: 3
        r.task._ocr_purchase_counter = lambda _: r.frame['count']
        item = ItemPurchasePlan('weekly item', DAILY_FREE_ITEM, desired_quantity=1, quantity_strategy='target',
                                purchase_limit=3, remaining_counter_preset=object(), direct_click=True)
        result = r.task._purchase_item(item)
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertTrue(r.clicks('BUY_MIN'), r.actions)
        self.assertEqual(r.clicks('BUY_CONFIRM_MULTI'), [7], r.actions)

    def test_real_captures_distinguish_available_reward_and_claimed_store(self):
        for fixture, available, reward, store in (
            (AVAILABLE, True, False, True), (REWARD, False, True, False),
            (CLAIMED, False, False, True),
        ):
            with self.subTest(fixture=fixture):
                r = self.replay([captured_frame(fixture)])
                self.assertEqual(r.task._match_purchaseable_item(DAILY_FREE_ITEM), available)
                self.assertEqual(r.task.appear(TOUCH_TO_CLOSE), reward)
                self.assertEqual(r.task._is_on_any_store_page(), store)
                self.assertEqual(r.task._detect_purchase_popup_layout(), 'unknown')

    def test_real_direct_reward_retries_close_without_confirm_or_reopening_item(self):
        r = self.replay([captured_frame(AVAILABLE)] * 8 + [captured_frame(REWARD)] * 6
                        + [captured_frame(CLAIMED)] * 160)
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.index, 14)
        self.assert_no_confirm(r)
        r.assert_retried(self, 'TOUCH_TO_CLOSE', 2)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
        self.assertTrue(all(8 <= index < 14 for index in r.clicks('TOUCH_TO_CLOSE')), r.actions)

    def test_inheritance_store_captures_still_require_active_colors(self):
        for fixture in ('legacy-store-inheritance-charms', 'legacy-store-inheritance-cooldown-20260925'):
            with self.subTest(fixture=fixture):
                r = self.replay([captured_frame(fixture)])
                self.assertTrue(r.task._is_on_any_store_page())
                # Explicit synthetic overlay on the same capture verifies the
                # shared store predicate, without presenting a new real frame.
                r.image = (r.image * 0.3).astype('uint8')
                record_frame(f'synthetic:dimmed-{fixture}')
                self.assertFalse(r.task._is_on_any_store_page())

    def test_simulated_close_artwork_disappearing_does_not_accept_dimmed_store(self):
        r = self.replay([captured_frame(AVAILABLE)] * 2 + [captured_frame(REWARD)] * 5
                        + [captured_frame(REWARD, hide_close=True)] * 5
                        + [captured_frame(CLAIMED)])
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.index, 12)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])
        self.assertTrue(all(index < 7 for index in r.clicks('TOUCH_TO_CLOSE')), r.actions)

    def test_store_frame_before_direct_reward_does_not_reopen_item(self):
        r = self.replay([shelf(available=True)] * 2 + [shelf()] * 6
                        + [scene('TOUCH_TO_CLOSE')] * 6 + [shelf()])
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.index, 14)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
        self.assert_no_confirm(r)
        r.assert_retried(self, 'TOUCH_TO_CLOSE', 2)

    def test_unexpected_confirmation_before_reward_is_ignored(self):
        r = self.replay([shelf(available=True)] * 2
                        + [scene('BUY_CONFIRM_SINGLE', 'DAILY_FREE_ITEM')] * 8
                        + [scene('TOUCH_TO_CLOSE')] * 6 + [shelf()])
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
        self.assert_no_confirm(r)
        self.assertTrue(r.clicks('TOUCH_TO_CLOSE'), r.actions)

    def test_reward_seen_blocks_late_confirm_and_item_clicks(self):
        r = self.replay([shelf(available=True)] * 2 + [scene('TOUCH_TO_CLOSE')] * 5
                        + [scene('BUY_CONFIRM_SINGLE', 'DAILY_FREE_ITEM')] * 5 + [shelf()])
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.index, 12)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])
        self.assert_no_confirm(r)

    def test_closed_reward_waits_for_store_after_loading(self):
        r = self.replay([shelf(available=True)] * 2 + [scene('TOUCH_TO_CLOSE')] * 5
                        + [scene(state='loading')] * 8 + [shelf()])
        result = r.task._purchase_item(free_plan())
        self.assertEqual((result.success, result.quantity), (True, 1))
        self.assertEqual(r.index, 15)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])

    def test_closed_reward_without_return_to_store_fails_locally(self):
        r = self.replay([shelf(available=True)] * 2 + [scene('TOUCH_TO_CLOSE')] * 5
                        + [scene(state='loading')] * 160)
        self.assert_local_failure(r)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])

    def test_network_close_is_not_reward_evidence(self):
        r = self.replay([shelf(available=True)] * 2
                        + [scene('NETWORK_ERROR_ABNORMAL', 'TOUCH_TO_CLOSE')] * 8
                        + [shelf()] * 160)
        self.assert_local_failure(r)
        self.assertTrue(r.clicks('TOUCH_TO_CLOSE'), r.actions)
        self.assertTrue(all(2 <= index < 10 for index in r.clicks('TOUCH_TO_CLOSE')), r.actions)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])

    def test_store_return_without_reward_is_not_success(self):
        r = self.replay([shelf(available=True)] * 2 + [shelf()] * 160)
        self.assert_local_failure(r)
        self.assert_no_confirm(r)
        self.assertFalse(r.clicks('TOUCH_TO_CLOSE'), r.actions)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])

    def test_unknown_observation_after_item_click_fails_before_device_restart(self):
        r = self.replay([shelf(available=True)] * 2 + [scene(state='unknown')] * 160)
        self.assert_local_failure(r)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])
        self.assertFalse(r.clicks('TOUCH_TO_CLOSE'), r.actions)

    def test_persistent_available_item_cannot_extend_total_claim_timeout(self):
        r = self.replay([shelf(available=True)] * 160)
        started = self.clock.now
        self.assert_local_failure(r)
        self.assertLessEqual(self.clock.now - started, 21)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
        self.assert_no_confirm(r)
        self.assertFalse(r.clicks('TOUCH_TO_CLOSE'), r.actions)

    def test_persistent_reward_cannot_extend_total_claim_timeout(self):
        r = self.replay([shelf(available=True)] * 2 + [scene('TOUCH_TO_CLOSE')] * 160)
        started = self.clock.now
        self.assert_local_failure(r)
        self.assertLessEqual(self.clock.now - started, 21)
        r.assert_retried(self, 'TOUCH_TO_CLOSE', 2)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])

    def test_persistent_confirmation_is_not_clicked_or_counted_as_reward(self):
        r = self.replay([shelf(available=True)] * 2
                        + [scene('BUY_CONFIRM_SINGLE', 'DAILY_FREE_ITEM')] * 160)
        started = self.clock.now
        self.assert_local_failure(r)
        self.assertLessEqual(self.clock.now - started, 21)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1], r.actions)
        self.assert_no_confirm(r)
        self.assertFalse(r.clicks('TOUCH_TO_CLOSE'), r.actions)

    def test_slow_network_frames_cannot_extend_total_claim_timeout(self):
        r = self.replay([shelf(available=True)] * 2
                        + [scene('NETWORK_ERROR_ABNORMAL', 'TOUCH_TO_CLOSE', seconds=4)] * 40)
        self.assert_local_failure(r)
        # The deadline is checked on the next screenshot. Each explicit slow
        # frame takes four seconds; network recovery uses its real three-second
        # wait through the controlled clock, rather than a mocked handler.
        # The claim deadline starts at the actual first click, not before the
        # screenshot that locates the item. Record that action time explicitly.
        started = next(at for name, at in r.action_times if name == 'DAILY_FREE_ITEM')
        self.assertLessEqual(self.clock.now - started, 25)
        self.assertGreaterEqual(len(r.clicks('TOUCH_TO_CLOSE')), 2)
        self.assert_no_confirm(r)
        self.assertEqual(r.clicks('DAILY_FREE_ITEM'), [1])
