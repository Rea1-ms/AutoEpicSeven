# ruff: noqa: E402
from module.config import server as _test_server
_test_server.set_lang("global_cn")
from tests.support.history_fixtures import input_root, read_input as load_image

"""Offline regression for inheritance-store cooldown viewport handling."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ORIGINAL_REPO = Path(__import__("subprocess").check_output(["git","rev-parse","--git-common-dir"],text=True).strip()).resolve().parent
WORKTREE = Path(__file__).resolve().parents[2]
SCREENSHOTS = input_root('store')

import module.config.server as server  # noqa: E402

server.lang = "global_cn"
server.server = "OVERSEA-Play"

from tasks.store.assets.assets_store_items import (  # noqa: E402
    EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
    GREATER_ACCESSORY_CHARM,
    ITEM_IN_CD,
    MOROGORA,
    POTENTIAL_FRAGMENTS,
)
from module.base.timer import Timer
from tasks.store.current import CurrentStore  # noqa: E402
from tests.support.interaction import scene
from tests.support.offline import ControlledClock
from tests.support.store_purchase import StorePurchaseReplay
from tasks.store.purchase import ItemPurchasePlan, PurchaseResult  # noqa: E402


class StoreInheritanceCooldownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.complete_image = load_image(
            SCREENSHOTS / "inheritance-cooldown-20260925.png"
        )
        cls.full_image = load_image(SCREENSHOTS / "inheritance-charms.png")

    def make_store(self, image=None):
        store = CurrentStore.__new__(CurrentStore)
        start_image = self.complete_image if image is None else image
        store.device = SimpleNamespace(image=start_image, screenshot=Mock(), swipe=Mock())
        store._load_shared_item_search()
        store._build_inheritance_store_items = Mock(return_value=[
            ItemPurchasePlan("fragments", POTENTIAL_FRAGMENTS),
            ItemPurchasePlan("chest", EQUIPMENT_REFORGING_STONE_SELECTION_CHEST),
            ItemPurchasePlan("morogora", MOROGORA),
        ])
        store._wait_purchase_cooldown_before_switch = Mock()
        store._goto_inheritance_stone_store = Mock()
        store._reset_inheritance_store_view = Mock(
            side_effect=lambda: setattr(store.device, "image", start_image)
        )
        store._purchase_item = Mock(return_value=PurchaseResult(True, 1))
        store._record_purchase_result = Mock()
        store._record_purchase_time = Mock()
        store._wait_store_ready_after_purchase = Mock(return_value=True)
        store.device.screenshot()
        return store

    def scroll_replay(self, clock, frames):
        # Views A and B are the registered shelf before/after a simulated
        # overlapping drag. Only the goods move; the tab and header stay put.
        replay = StorePurchaseReplay([scene()] + frames, clock)
        shifted = self.full_image.copy()
        shifted[152:630, 308:1179] = self.full_image[152:630, 408:1279]
        shifted[152:630, 1179:1279] = 0
        noisy = self.full_image.copy()
        noisy[153:186, 310:490] = 0
        earlier = self.full_image.copy()
        earlier[152:630, 848:1279] = self.full_image[152:630, 308:739]
        earlier[152:630, 308:848] = 0
        replay.images.update({
            'shelf': self.full_image, 'shifted': shifted, 'noise': noisy,
            'earlier': earlier, 'tail': self.complete_image,
            'dimmed': (self.full_image * 0.3).astype('uint8'),
        })
        task = replay.task
        task.ui_additional = lambda: False
        task.handle_network_error = lambda **kwargs: False
        task._save_debug_image = Mock()
        replay.swipe = Mock(wraps=replay.swipe)
        return replay

    def test_secondary_landmark_extends_search_only_once_per_leftmost_position(self):
        # The fragments move left by 340 px. A newly visible lesser charm
        # becomes the first template hit, but is not evidence of that movement.
        middle = self.full_image.copy()
        middle[152:630, 508:1279] = self.full_image[152:630, 308:1079]
        middle[152:630, 308:508] = 0
        for views, found in (
            (['earlier'] * 7 + ['middle'] * 4 + ['shelf'] * 2, True),
            (['earlier', 'earlier', 'middle', 'middle'] * 5, False),
        ):
            with self.subTest(found=found), ControlledClock() as clock:
                replay = self.scroll_replay(clock, [scene(fixture=view, seconds=1.1) for view in views])
                replay.images['middle'] = middle
                item = ItemPurchasePlan('accessory', GREATER_ACCESSORY_CHARM)
                start = clock.now
                self.assertIs(replay.task._locate_inheritance_item(item), found)
                self.assertTrue(all(action == 'swipe' for _, action in replay.actions))
                replay.assert_retried(self, 'swipe', 1)
                if found:
                    self.assertAlmostEqual(clock.now - start, 14.3)
                    self.assertEqual(replay.index, len(views))
                    self.assertEqual(replay.clicks('swipe'), [1, 3, 5, 7, 9, 11])
                    replay.task._save_debug_image.assert_not_called()
                else:
                    self.assertAlmostEqual(clock.now - start, 16.5)
                    replay.task._save_debug_image.assert_called_once_with('locate_accessory_timeout')

    def test_stalled_noisy_and_revisited_shelves_have_a_finite_deadline(self):
        for pattern in (('shelf',), ('shelf', 'noise'), ('shelf', 'shelf', 'shifted', 'shifted'), ('dimmed',)):
            with self.subTest(pattern=pattern), ControlledClock() as clock:
                frames = [scene(fixture=pattern[i % len(pattern)], seconds=1.1) for i in range(20)]
                replay = self.scroll_replay(clock, frames)
                start = clock.now
                self.assertFalse(replay.task._locate_inheritance_item(ItemPurchasePlan('morogora', MOROGORA)))
                self.assertGreater(clock.now - start, 12)
                self.assertLess(clock.now - start, 18)
                replay.task._save_debug_image.assert_called_once_with('locate_morogora_timeout')
                self.assertTrue(all(action == 'swipe' for _, action in replay.actions))
                if pattern == ('dimmed',):
                    self.assertEqual(replay.actions, [])
                else:
                    replay.assert_retried(self, 'swipe', 1)
                for call in replay.swipe.call_args_list:
                    self.assertEqual(call.args, ((1060, 392), (720, 392)))
                    self.assertEqual(call.kwargs, {'duration': (0.3, 0.35)})

    def test_delayed_scroll_requires_new_leftward_progress_and_checks_gray_or_tail(self):
        for hide_target in (False, True):
            with self.subTest(clock_only=hide_target), ControlledClock() as clock:
                frames = ([scene(fixture='shelf', seconds=1.1)] * 7
                          + [scene(fixture='shifted', seconds=1.1)] * 6
                          + [scene(fixture='tail', seconds=0.2)] * 2)
                replay = self.scroll_replay(clock, frames)
                # Mask the gray card only, leaving the cooldown clocks intact.
                if hide_target:
                    pixels = replay.images['tail'].copy()
                    pixels[152:332, 914:1102] = 0
                    replay.images['tail'] = pixels
                self.assertFalse(replay.task._locate_inheritance_item(ItemPurchasePlan('morogora', MOROGORA)))
                self.assertEqual(replay.index, len(frames))
                replay.task._save_debug_image.assert_not_called()
                self.assertTrue(all(action == 'swipe' for _, action in replay.actions))
                replay.assert_retried(self, 'swipe', 1)

    def test_late_target_settles_then_one_purchase_returns_to_shelf(self):
        with ControlledClock() as clock:
            # The final dialog is simulated; item selection and the return
            # shelf use real recognition. No click generates a new frame.
            frames = ([scene(fixture='earlier', seconds=0.6)] * 5
                      + [scene(fixture='shifted', seconds=0.1)]
                      + [scene(fixture='shelf', seconds=0.1)] * 3
                      + [scene('BUY_CONFIRM_SINGLE', seconds=0.2)] * 2
                      + [scene(fixture='shelf', seconds=0.2)] * 3)
            replay = self.scroll_replay(clock, frames)
            task = replay.task
            item = ItemPurchasePlan('chest', EQUIPMENT_REFORGING_STONE_SELECTION_CHEST, direct_click=True)
            task._build_inheritance_store_items = lambda: [item]
            task._goto_inheritance_stone_store = Mock()
            task._purchase_switch_cooldown = Timer(1)
            task.purchase_stats = {}
            self.assertTrue(task._run_inheritance_store())
            self.assertEqual(replay.index, len(frames))
            self.assertEqual(replay.actions, [(3, 'swipe'), (5, 'swipe'), (9, item.asset.name),
                                              (10, 'BUY_CONFIRM_SINGLE')])
            self.assertEqual(task.purchase_stats, {'chest': 1})
            task._save_debug_image.assert_not_called()

    def order_replay(self, clock, multi, after_confirm):
        # Real item plans and shelf pixels. Only popup controls and their
        # observed counters are synthetic; frame advancement never follows a click.
        shelf = scene(fixture='shelf', seconds=1.1)
        confirm = 'BUY_CONFIRM_MULTI' if multi else 'BUY_CONFIRM_SINGLE'
        popup = scene(confirm, count=(2, 0, 2), seconds=1.1)
        replay = self.scroll_replay(clock, [shelf] * 3 + [popup] + after_confirm)
        task = replay.task
        config = task.config
        config.StoreWeekly_BuyInheritancePotentialFragments = 2 if multi else 0
        config.StoreWeekly_BuyInheritanceEquipmentReforgingStoneSelectionChest = not multi
        config.StoreWeekly_BuyInheritanceMorogora = 0
        config.StoreWeekly_BuyInheritanceLesserArtifactCharm = 0
        config.StoreWeekly_BuyInheritanceGreaterArtifactCharm = False
        config.StoreWeekly_BuyInheritanceLesserAccessoryCharm = 0
        config.StoreWeekly_BuyInheritanceGreaterAccessoryCharm = True
        task._ocr_remaining_purchase_times = lambda _: 2
        task._ocr_purchase_counter = lambda _: replay.frame['count']
        task._goto_inheritance_stone_store = Mock()
        task._reset_inheritance_store_view = Mock()
        task._purchase_switch_cooldown = Timer(task.PURCHASE_SWITCH_COOLDOWN_SECONDS)
        task.purchase_stats = {}
        return replay

    def assert_unsettled_order(self, replay, multi):
        self.assertFalse(replay.task._run_inheritance_store())
        self.assertEqual(replay.actions, [
            (3, POTENTIAL_FRAGMENTS.name if multi else EQUIPMENT_REFORGING_STONE_SELECTION_CHEST.name),
            (4, 'BUY_CONFIRM_MULTI' if multi else 'BUY_CONFIRM_SINGLE'),
        ])
        self.assertTrue(replay.task._purchase_submitted)
        self.assertEqual(replay.task.purchase_stats, {})
        replay.task._reset_inheritance_store_view.assert_not_called()
        self.assertAlmostEqual(replay.clock.now - replay.action_times[-1][1], 12.1)

    def test_inheritance_confirmation_timeout_stops_before_the_next_item(self):
        for multi in (False, True):
            with self.subTest(multi=multi), ControlledClock() as clock:
                popup = scene('BUY_CONFIRM_MULTI' if multi else 'BUY_CONFIRM_SINGLE', seconds=1.1)
                replay = self.order_replay(clock, multi, [popup] * 16)
                self.assert_unsettled_order(replay, multi)

    def test_inheritance_return_must_settle_within_the_original_deadline(self):
        shelf = scene(fixture='shelf', seconds=1.1)
        other_store = scene('FREE_STORE_CHECK', seconds=1.1)
        reopened = scene('BUY_CONFIRM_SINGLE', seconds=1.1)
        for frames in ([other_store] * 16, [shelf, reopened] * 8, [shelf] + [reopened] * 15):
            with self.subTest(first=frames[0], last=frames[-2]), ControlledClock() as clock:
                replay = self.order_replay(clock, True, frames)
                self.assert_unsettled_order(replay, True)

    def test_late_inheritance_receipt_settles_once_and_next_order_starts_clean(self):
        shelf = scene(fixture='shelf', seconds=1.1)
        single = scene('BUY_CONFIRM_SINGLE', seconds=1.1)
        multiple = scene('BUY_CONFIRM_MULTI', seconds=1.1)
        for multi in (False, True):
            with self.subTest(multi=multi), ControlledClock() as clock:
                repeated, other = (multiple, single) if multi else (single, multiple)
                frames = ([repeated] * 3 + [scene('FREE_STORE_CHECK', seconds=1.1), scene(seconds=1.1),
                                             other, shelf, other, shelf, shelf]
                          + [shelf] * 4 + [single] * 3 + [shelf] * 3)
                replay = self.order_replay(clock, multi, frames)
                self.assertTrue(replay.task._run_inheritance_store())
                self.assertEqual(replay.index, len(replay.frames) - 1)
                self.assertEqual(replay.actions, [
                    (3, POTENTIAL_FRAGMENTS.name if multi else EQUIPMENT_REFORGING_STONE_SELECTION_CHEST.name),
                    (4, 'BUY_CONFIRM_MULTI' if multi else 'BUY_CONFIRM_SINGLE'),
                    (18, GREATER_ACCESSORY_CHARM.name), (19, 'BUY_CONFIRM_SINGLE'),
                ])
                first = 'inheritance_potential_fragments' if multi else 'inheritance_reforging_stone_selection_chest'
                self.assertEqual(replay.task.purchase_stats, {
                    first: 2 if multi else 1, 'inheritance_greater_accessory_charm': 1,
                })
                replay.task._reset_inheritance_store_view.assert_called_once_with()

    def test_user_screenshot_has_four_cooldown_clocks(self):
        store = self.make_store()
        self.assertEqual(
            len(ITEM_IN_CD.match_multi_template(store.device.image, threshold=30)), 4
        )
        self.assertTrue(store._inheritance_store_view_complete())
        store.device.image = self.full_image
        self.assertFalse(store._inheritance_store_view_complete())

    def test_dimmed_popup_is_not_an_available_store_view(self):
        store = self.make_store()
        store.device.image = (self.complete_image * 0.3).astype("uint8")
        self.assertFalse(store._inheritance_store_view_complete())

    def test_sold_out_items_do_not_trigger_purchase_or_tab_reset(self):
        store = self.make_store()
        store._locate_inheritance_item = Mock()
        self.assertTrue(store._run_inheritance_store())
        store._goto_inheritance_stone_store.assert_called_once()
        store._wait_purchase_cooldown_before_switch.assert_called_once()
        store._reset_inheritance_store_view.assert_not_called()
        store._locate_inheritance_item.assert_not_called()
        store._purchase_item.assert_not_called()
        store.device.swipe.assert_not_called()

    def test_available_items_after_missing_item_are_still_bought(self):
        store = self.make_store()
        store._item_ready_for_purchase = Mock(side_effect=[False, True, True])
        store._locate_inheritance_item = Mock()
        self.assertTrue(store._run_inheritance_store())
        self.assertEqual(
            [call.args[0].name for call in store._purchase_item.call_args_list],
            ["chest", "morogora"],
        )
        self.assertEqual(store._wait_store_ready_after_purchase.call_count, 2)
        store._reset_inheritance_store_view.assert_not_called()
        store._locate_inheritance_item.assert_not_called()

    def test_clock_seen_after_search_does_not_skip_reset(self):
        store = self.make_store(self.full_image)

        def locate(item):
            # The search reaches a later viewport containing sold-out cards.
            store.device.image = self.complete_image
            return False

        store._locate_inheritance_item = Mock(side_effect=locate)
        self.assertTrue(store._run_inheritance_store())
        self.assertEqual(store._locate_inheritance_item.call_count, 3)
        self.assertEqual(store._reset_inheritance_store_view.call_count, 2)
        store._purchase_item.assert_not_called()

    def test_next_tab_entry_can_enable_shortcut_after_purchase(self):
        store = self.make_store(self.full_image)
        store._locate_inheritance_item = Mock(return_value=True)
        store._reset_inheritance_store_view.side_effect = lambda: setattr(
            store.device, "image", self.complete_image
        )
        self.assertTrue(store._run_inheritance_store())
        store._purchase_item.assert_called_once()
        store._locate_inheritance_item.assert_called_once()
        store._reset_inheritance_store_view.assert_called_once()

    def test_view_is_rechecked_after_purchase(self):
        store = self.make_store()
        store._item_ready_for_purchase = Mock(return_value=True)
        store._locate_inheritance_item = Mock(return_value=False)

        def buy(item, *, inheritance_receipt):
            store.device.image = self.full_image
            return PurchaseResult(True, 1)

        store._purchase_item.side_effect = buy
        self.assertTrue(store._run_inheritance_store())
        store._locate_inheritance_item.assert_called_once()
        store._reset_inheritance_store_view.assert_called_once()

    def test_purchase_failure_or_unsettled_store_stops_remaining_items(self):
        for result, settled in (
            (PurchaseResult(False), True),
            (PurchaseResult(True, 1), False),
        ):
            with self.subTest(result=result, settled=settled):
                store = self.make_store()
                store._item_ready_for_purchase = Mock(return_value=True)
                store._purchase_item.return_value = result
                store._wait_store_ready_after_purchase.return_value = settled
                self.assertFalse(store._run_inheritance_store())
                store._purchase_item.assert_called_once()
                store._reset_inheritance_store_view.assert_not_called()

    def test_target_already_reached_does_not_block_next_item(self):
        store = self.make_store()
        store._item_ready_for_purchase = Mock(return_value=True)
        store._purchase_item.return_value = PurchaseResult(
            False, quantity_source="target_reached"
        )
        self.assertTrue(store._run_inheritance_store())
        self.assertEqual(store._purchase_item.call_count, 3)
        store._reset_inheritance_store_view.assert_not_called()

    def test_no_enabled_items_does_not_enter_store(self):
        store = self.make_store()
        store._build_inheritance_store_items.return_value = []
        self.assertTrue(store._run_inheritance_store())
        store._goto_inheritance_stone_store.assert_not_called()
