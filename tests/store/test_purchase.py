"""Daily free goods: captured observations and explicit interrupted purchases."""

import unittest
from contextlib import ExitStack
from copy import copy, deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.base.timer import Timer
from module.config import server
from module.exception import SessionInterrupted
from tests.support.interaction import scene
from tests.support.offline import (
    ControlledClock,
    fixture_image,
    record_action,
    record_frame,
)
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
    def store_config(self, lang):
        from tests.support.resources import ResourceConfig

        self.addCleanup(server.set_lang, server.lang)
        self.addCleanup(setattr, server, 'server', server.server)
        profile, reset = {'cn': ('CN-Official', '03:00'), 'global_cn': ('OVERSEA-Play', '02:00')}[lang]
        server.server = profile
        config = ResourceConfig()
        config.Emulator_PackageName = server.to_package(profile)
        config.Scheduler_ServerUpdate = server.get_server_update(config.Emulator_PackageName)
        server.set_lang(server.map_assets_lang(profile, config.Emulator_GameLanguage))
        self.assertEqual(server.lang, lang)
        self.assertEqual(config.Scheduler_ServerUpdate, reset)
        self.assertEqual(server.normalize_server(config.Emulator_PackageName), profile)
        return config

    def assert_resource_server(self, config):
        from tasks.base.resource_scheduling import (
            RESOURCE_STATE_PATH,
            ResourceCoordinator,
        )

        coordinator = ResourceCoordinator(config)
        self.assertEqual(coordinator.server, server.server)
        self.assertEqual(coordinator.language, 'cn')
        self.assertEqual(set(config.cross_get(RESOURCE_STATE_PATH)['servers']), {server.server})

    def test_dashboard_after_store_timeout_cancels_only_the_visible_dialog(self):
        from tasks.base.assets.assets_base_popup import POPUP_CANCEL
        from tasks.base.resource_scheduling import ResourceCoordinator
        from tasks.item.data_update import DataUpdate
        from tasks.store.assets.assets_store_entries import STORE_CHECK
        from tasks.store.purchase import dismiss_store_purchase

        manifest = Path(__file__).resolve().parents[1] / 'fixtures/store/manifest.json'
        self.addCleanup(server.set_lang, 'global_cn')
        for lang, first, last, full in (
            ('global_cn', '162358-223', '162422-790', True),
            ('cn', '165403-170', '165427-976', False),
        ):
            with self.subTest(lang=lang):
                config = self.store_config(lang)
                start = fixture_image(manifest, '20261214-' + first)
                end = fixture_image(manifest, '20261214-' + last)
                for frame in (start, end):
                    self.assertTrue(STORE_CHECK.match_template(frame))
                    self.assertFalse(POPUP_CANCEL.match_template(frame))
                config.task.command = 'DataUpdate'
                if full:
                    config.cross_set('DataUpdate.Scheduler.NextRun', datetime(2020, 1, 1))
                ResourceCoordinator(config).request('Mail')
                ResourceCoordinator(config).request('Store')
                updater = object.__new__(DataUpdate)
                updater.config = config
                actions = []
                self.assertFalse((start == end).all())
                record_frame(f'synthetic:store-stitched-hold-{lang}')
                device = updater.device = SimpleNamespace(
                    config=config, image=start, app_is_running=lambda: True,
                )

                # Simulated stitching: the two observed frames show the same
                # item. Present the second BEFORE cancel and hold it afterwards.
                # No response to an actual cancel was captured.
                def screenshot(device=device, end=end):
                    self.clock.advance(0.5)
                    device.image = end

                def click(button, device=device, end=end, actions=actions):
                    self.assertIs(device.image, end)
                    self.assertEqual(button.file, POPUP_CANCEL.buttons[0].file)
                    actions.append(button.button)

                device.screenshot = screenshot
                device.click = click
                updater.ui_goto = Mock(side_effect=AssertionError('navigation requested under a purchase dialog'))
                self.assertFalse(updater.run())
                self.assertEqual(len(actions), 1)
                self.assertTrue(440 <= actions[0][0] <= 455 and 575 <= actions[0][1] <= 585)
                self.assertTrue(ResourceCoordinator(config).pending)
                self.assert_resource_server(config)

                # Simulated replacement on refresh: reuse the other item's
                # real name and artwork inside this server's original dialog.
                # Keep the quantity controls, title and cancel button intact.
                other = '165403-170' if full else '162358-223'
                donor = fixture_image(manifest, '20261214-' + other)
                replaced = start.copy()
                replaced[249:375, 470:830] = donor[249:375, 470:830]
                hidden = start.copy()
                hidden[249:375, 470:830] = 0
                hidden_title = start.copy()
                hidden_title[102:149, 565:715] = 0
                for old, fresh in ((start, replaced), (start, hidden), (hidden, hidden), (start, hidden_title)):
                    with self.subTest(old_known=old is start, replaced=fresh is replaced, title=fresh is hidden_title):
                        probe = SimpleNamespace(config=config, image=old, click=Mock())

                        def refresh(probe=probe, fresh=fresh):
                            self.clock.advance(1)
                            probe.image = fresh

                        probe.screenshot = refresh
                        self.assertFalse(dismiss_store_purchase(probe))
                        probe.click.assert_not_called()

        config = self.store_config('global_cn')
        shelf_image = fixture_image(manifest, '20261214-165440-270')
        device = SimpleNamespace(config=config, image=shelf_image, click=Mock(), screenshot=Mock())
        self.assertTrue(dismiss_store_purchase(device))
        device.click.assert_not_called()
        # The last frame was stale. Do not send a late cancel to the shelf.
        device.image = fixture_image(manifest, '20261214-162422-790')
        device.screenshot.side_effect = lambda: setattr(device, 'image', shelf_image)
        self.assertTrue(dismiss_store_purchase(device))
        device.click.assert_not_called()
        device.image = fixture_image(manifest, '20261214-162422-790')
        # This shelf is from another run. Only the transition is simulated.
        def after_cancel():
            if device.click.called:
                device.image = shelf_image

        device.screenshot.side_effect = after_cancel
        self.assertTrue(dismiss_store_purchase(device))
        device.click.assert_called_once()
        self.assertEqual(device.click.call_args.args[0].file, POPUP_CANCEL.buttons[0].file)

        # A different task can inherit the same dialog even without a
        # pending dashboard update. Never navigate through its dimmed header.
        from tasks.base.page import Page, page_store
        from tasks.base.ui import UI

        self.addCleanup(Page.clear_connection)
        ui = object.__new__(UI)
        ui.config = config
        ui.device = device
        ui.interval_timer = {}
        device.stuck_record_add = Mock()
        device.click.reset_mock()
        device.image = fixture_image(manifest, '20261214-162358-223')
        frames = iter((fixture_image(manifest, '20261214-162422-790'), shelf_image))
        device.screenshot.side_effect = lambda: setattr(device, 'image', next(frames))
        ui.ui_goto(page_store)
        self.assertIs(device.image, shelf_image)
        device.click.assert_called_once()
        self.assertEqual(device.click.call_args.args[0].file, POPUP_CANCEL.buttons[0].file)

    def _check_dashboard_route(self, config, full, frames, *, trusted=False):
        """Observe entry separately from the first navigation frame and its actual click request."""
        from tasks.base.page import Page, page_inventory_equipment, page_main
        from tasks.base.resource_scheduling import (
            RESOURCE_STATE_PATH,
            ResourceCoordinator,
        )
        from tasks.item.data_update import DataUpdate
        from tests.support.resources import resource_values

        class EndOfTrace(Exception):
            pass

        config.task.command = 'DataUpdate'
        if full:
            config.cross_set('DataUpdate.Scheduler.NextRun', datetime(2020, 1, 1))
        sync = ResourceCoordinator(config)
        # Seed real observations, including zero flags. A blocked route must not
        # refresh their timestamps or discard them when a new request arrives.
        observed_at = datetime(2019, 12, 31, 23, 59)
        with patch('tasks.base.resource_scheduling.local_now', return_value=observed_at):
            sync.observe(resource_values(stamina=(42, 360), arena_flag=(0, 5), skystone=8), 'Main')
        sync.request('Store')
        bucket = config.cross_get(RESOURCE_STATE_PATH)['servers'][server.server]
        self.assertEqual(set(bucket['observations']), sync.pending)
        for previous in bucket['observations'].values():
            self.assertEqual(previous['at'], observed_at.isoformat())
        self.assertEqual(sync.pending, {'arena_flag', 'skystone', 'stamina'})
        self.assertEqual(sync.lightweight_refresh(), not full)
        self.assert_resource_server(config)
        # Include pending source/timestamps, observations, full_due, refresh_run and NextRun.
        before = deepcopy(config.data)
        updater = object.__new__(DataUpdate)
        updater.config = config
        updater.interval_timer = {}
        device = updater.device = SimpleNamespace(
            config=config, image=frames[0], app_is_running=lambda: True, stuck_record_add=Mock(),
        )
        checks = route_frames = 0
        requests, clicks = [], []

        def screenshot():
            nonlocal checks, route_frames
            if requests:
                if route_frames:
                    raise EndOfTrace
                route_frames += 1
            else:
                checks += 1
                self.assertLessEqual(checks, 2, 'more than two pre-navigation retries')
            self.clock.advance(0.5)
            # Hold the final frame. A navigation capture cannot count as a prior safety check.
            index = min(checks + route_frames, len(frames) - 1)
            device.image = frames[index].copy()
            record_action(f'preflight={checks} navigation={route_frames} input={index}')

        def click(button):
            phase = 'navigation' if requests else 'preflight'
            clicks.append(record_action((phase, getattr(button, 'name', str(button)))))
            raise EndOfTrace

        goto = updater.ui_goto

        def observe(destination, skip_first_screenshot=True, *, recover=None):
            requests.append(record_action((destination.name, skip_first_screenshot, checks)))
            goto(destination, skip_first_screenshot=skip_first_screenshot, recover=recover)
            raise EndOfTrace

        device.screenshot = screenshot
        device.click = click
        updater.ui_goto = observe
        # Keep both production branches, the graph, page checks and link selection.
        # Exclude login recovery, repeated arrival waits and writes after arrival.
        updater.handle_ui_recovery = Mock(return_value=False)
        updater._ui_button_confirm = Mock()
        updater.sync_pending_resources = Mock()
        result = None
        try:
            result = updater.run()
        except EndOfTrace:
            pass
        finally:
            Page.clear_connection()

        record_action(f'checks={checks} route_frames={route_frames} state_unchanged={config.data == before}')
        self.assertEqual(config.data, before)
        self.assertEqual(config.modified, {})
        if not trusted:
            self.assertEqual((requests, clicks), ([], []))
            self.assertIs(result, False)
            self.assertGreaterEqual(checks, max(1, len(frames) - 1))
            return

        destination = page_inventory_equipment if full else page_main
        self.assertEqual(requests, [(destination.name, False, checks)])
        self.assertGreaterEqual(checks, len(frames) - 1, 'navigation before trusted input')
        self.assertEqual(route_frames, 1)
        if full:
            self.assertEqual(clicks, [('navigation', 'MAIN_GOTO_INVENTORY')])
        else:
            self.assertEqual(clicks, [])
            updater.sync_pending_resources.assert_called_once_with()

    @staticmethod
    def _store_cancel():
        from tasks.base.assets.assets_base_popup import POPUP_CANCEL

        cancel = copy(POPUP_CANCEL.buttons[0])
        cancel.load_search((364, 550, 574, 630))
        return cancel

    def test_dashboard_never_navigates_from_an_obscured_store_frame(self):
        from tasks.store.assets.assets_store_actions import (
            BUY_CONFIRM_MULTI,
            BUY_MAX,
            BUY_MIN,
        )
        from tasks.store.assets.assets_store_entries import STORE_CHECK

        manifest = Path(__file__).resolve().parents[1] / 'fixtures/store/manifest.json'
        for lang, key, full in (
            ('global_cn', '20261214-162358-223', True),
            ('cn', '20261214-165403-170', False),
        ):
            for top in (390, 84, 0):
                with self.subTest(lang=lang, first_black_row=top):
                    config = self.store_config(lang)
                    image = fixture_image(manifest, key).copy()
                    record_frame(f'synthetic:store-{lang}-black-from-row-{top}')
                    # Full width, including the cancel button in all three cases.
                    image[top:, :] = 0
                    self.assertEqual(STORE_CHECK.match_template(image), top != 0)
                    self.assertEqual(bool(image[102:149, 565:715].any()), top == 390)
                    self.assertFalse(self._store_cancel().match_template(image))
                    for button in (BUY_CONFIRM_MULTI, BUY_MIN, BUY_MAX):
                        self.assertFalse(button.match_template(image))
                    self._check_dashboard_route(config, full, [image])

    def test_dashboard_blocks_store_when_only_quantity_searches_are_hidden(self):
        from tasks.store.assets.assets_store_actions import (
            BUY_CONFIRM_MULTI,
            BUY_MAX,
            BUY_MIN,
        )
        from tasks.store.assets.assets_store_entries import STORE_CHECK
        from tasks.store.purchase import _store_dialog_item

        manifest = Path(__file__).resolve().parents[1] / 'fixtures/store/manifest.json'
        for lang, key, full, item in (
            ('global_cn', '20261214-162358-223', True, '混沌票券'),
            ('cn', '20261214-165403-170', False, '魔罗戈拉'),
        ):
            with self.subTest(lang=lang):
                config = self.store_config(lang)
                source = fixture_image(manifest, key)
                image = source.copy()
                record_frame(f'synthetic:store-{lang}-only-three-searches-hidden')
                controls = (BUY_CONFIRM_MULTI, BUY_MIN, BUY_MAX)
                visible = [button.match_template(source) for button in controls]
                self.assertTrue(visible[0] and any(visible[1:]), visible)
                for button in controls:
                    left, top, right, bottom = button.search
                    image[top:bottom, left:right] = 0
                    self.assertFalse(button.match_template(image), button.name)
                self.assertTrue(STORE_CHECK.match_template(image))
                self.assertTrue((image[550:630, 364:574] == source[550:630, 364:574]).all())
                self.assertTrue(self._store_cancel().match_template_color(image))
                self.assertEqual(_store_dialog_item(SimpleNamespace(config=config, image=image)), item)
                self._check_dashboard_route(config, full, [image])

    def test_dashboard_accepts_confirmed_home_and_clear_shelf_before_navigation(self):
        from tasks.base.assets.assets_base_main_page import POPUP_OVERLAY, WHITE_STAR
        from tasks.store.assets.assets_store_actions import (
            BUY_CONFIRM_MULTI,
            BUY_MAX,
            BUY_MIN,
        )
        from tasks.store.assets.assets_store_entries import STORE_CHECK

        root = Path(__file__).resolve().parents[1] / 'fixtures'
        for lang, group, key, full in (
            ('cn', 'historical', '20261015-195327-585', False),
            ('global_cn', 'historical', '20261017-004551-316', True),
            ('global_cn', 'store', '20261214-165440-270', True),
        ):
            for delayed in (False, True):
                with self.subTest(lang=lang, page=key, delayed=delayed):
                    config = self.store_config(lang)
                    image = fixture_image(root / group / 'manifest.json', key)
                    if group == 'historical':
                        self.assertTrue(WHITE_STAR.match_template_luma(image))
                        self.assertTrue(POPUP_OVERLAY.match_color(image, threshold=30))
                        self.assertFalse(STORE_CHECK.match_template(image))
                    else:
                        # Same-server dimmed title for comparison only, never a navigation frame.
                        dark = fixture_image(root / 'store/manifest.json', '20261214-162358-223')
                        self.assertTrue(STORE_CHECK.match_template(dark))
                        self.assertTrue(STORE_CHECK.match_template(image))
                        x1, y1, x2, y2 = STORE_CHECK.area
                        self.assertGreater(image[y1:y2, x1:x2].mean(), 2 * dark[y1:y2, x1:x2].mean())
                        if not delayed:
                            # Synthetic counterexample: even a bright header alone is insufficient.
                            for top in (84, 390):
                                with self.subTest(bright_header_only=top):
                                    partial = image.copy()
                                    partial[top:, :] = 0
                                    record_frame(f'synthetic:bright-shelf-black-from-row-{top}')
                                    self.assertTrue(STORE_CHECK.match_template(partial))
                                    self._check_dashboard_route(self.store_config(lang), full, [partial])
                        self.assertFalse(self._store_cancel().match_template(image))
                        for button in (BUY_CONFIRM_MULTI, BUY_MIN, BUY_MAX):
                            self.assertFalse(button.match_template(image))
                    frames = [image]
                    if delayed:
                        # Synthetic black frames followed by an independently captured clear page.
                        # No screenshot here records a real transition after cancel.
                        record_frame(f'synthetic:two-black-then-{key}')
                        black = image.copy()
                        black[:] = 0
                        frames = [black, black, image]
                    self._check_dashboard_route(config, full, frames, trusted=True)

    def test_dashboard_requires_shelf_content_below_an_active_store_header(self):
        from hashlib import sha256

        import numpy as np

        from tasks.base.assets.assets_base_page import BACK
        from tasks.store.assets.assets_store_actions import (
            BUY_CONFIRM_MULTI,
            BUY_MAX,
            BUY_MIN,
        )
        from tasks.store.assets.assets_store_entries import STORE_CHECK

        root = Path(__file__).resolve().parents[1] / 'fixtures'
        manifest = root / 'store/manifest.json'
        shelf = fixture_image(manifest, '20261214-165440-270')
        for lang, dialog_key, full in (
            ('global_cn', '20261214-162358-223', True),
            ('cn', '20261214-165403-170', False),
        ):
            self.store_config(lang)
            dialog = fixture_image(manifest, dialog_key)
            home_key = '20261017-004551-316' if full else '20261015-195327-585'
            home = fixture_image(root / 'historical/manifest.json', home_key)
            # 0860 is an overseas shelf only. For the CN simulation, keep the
            # actual CN store title and splice in just the shared active arrow.
            header = shelf.copy() if full else dialog.copy()
            if not full:
                x1, y1, x2, y2 = BACK.search
                header[y1:y2, x1:x2] = shelf[y1:y2, x1:x2]
                record_frame('synthetic:cn-0858-header-with-shared-0860-arrow')

            for kind in ('gray1', 'gray128', 'one_pixel', 'sparse', 'near_black_blocks'):
                with self.subTest(lang=lang, occlusion=kind):
                    image = header.copy()
                    body = image[84:]
                    # Deterministic simulations, including block-shaped residue.
                    # No real compression artifact or transition was captured.
                    body[:] = 0
                    if kind == 'gray1':
                        body[:] = 1
                    elif kind == 'gray128':
                        body[:] = 128
                    elif kind == 'one_pixel':
                        image[590, 470] = 1
                    elif kind == 'sparse':
                        body[::31, ::29] = 127
                    else:
                        rows, cols = np.ogrid[:body.shape[0], :body.shape[1]]
                        body[:] = ((rows // 8 + 3 * (cols // 8)) % 5)[..., None]
                    record_frame(f'synthetic:{lang}-active-header-body-{kind}')
                    record_action(f'input={sha256(image.tobytes()).hexdigest()}')
                    self.assertTrue((image[:84] == header[:84]).all())
                    self.assertTrue(STORE_CHECK.match_template(image))
                    self.assertTrue(BACK.match_template_color(image))
                    cancel = self._store_cancel()
                    left, top, right, bottom = cancel.search
                    self.assertTrue(image[top:bottom, left:right].any())
                    for button in (cancel, BUY_CONFIRM_MULTI, BUY_MIN, BUY_MAX):
                        self.assertFalse(button.match_template(image))
                    self._check_dashboard_route(self.store_config(lang), full, [image])

                # Independent sequences: an unidentified first frame cannot
                # authorize a late cancel. A clear page may resume navigation.
                recoveries = [('dialog', dialog), ('home', home)]
                if full:
                    recoveries.append(('shelf', shelf))
                for target, fresh in recoveries:
                    with self.subTest(lang=lang, occlusion=kind, recovery=target):
                        record_frame(f'synthetic:{lang}-{kind}-then-{target}')
                        self._check_dashboard_route(
                            self.store_config(lang), full, [image, image, fresh], trusted=target != 'dialog',
                        )

    def test_dashboard_mobility_only_shelf_requires_uncovered_item(self):
        from hashlib import sha256

        from tasks.base.assets.assets_base_page import BACK
        from tasks.store.assets import assets_store_items as items
        from tasks.store.assets.assets_store_entries import (
            COMMON_STORE_CHECK,
            STORE_CHECK,
            SUB_STORE_ENTRY,
        )
        from tasks.store.assets.assets_store_friendship_gift import FRIENDSHIP_GIFT_ITEM
        from tasks.store.purchase import _store_shelf_has_content

        self.store_config('global_cn')
        manifest = Path(__file__).resolve().parents[1] / 'fixtures/store/manifest.json'
        shelf = fixture_image(manifest, '20261214-165440-270')
        # Synthetic isolation, not a capture of a stocked or purchasable item.
        # Preserve the approved header and sidebar. Replace only the card panel.
        left, top, right, bottom = items.STORE_ITEMS_SEARCH.area
        shelf[top:bottom, left:right] = 1
        mobility = items.MOBILITY_40.buttons[0]
        x1, y1, x2, y2 = mobility.area
        self.assertTrue(left <= x1 < x2 <= right and top <= y1 < y2 <= bottom)
        shelf[y1:y2, x1:x2] = mobility.image
        hidden = shelf.copy()
        hidden[y1:y2, x1:x2] = 1
        self.assertFalse((shelf == hidden).all())
        self.assertTrue((shelf[:, :left] == hidden[:, :left]).all())
        markers = (
            items.ITEM_IN_CD, items.DAILY_FREE_ITEM, items.ARENA_FLAG, items.MOBILITY_40,
            items.MOROGORA, items.POTENTIAL_FRAGMENTS, items.EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
            items.LESSER_ACCESSORY_CHARM, items.GREATER_ACCESSORY_CHARM,
            items.LESSER_ARTIFACT_CHARM, items.GREATER_ARTIFACT_CHARM, FRIENDSHIP_GIFT_ITEM,
        )
        for visible, image in ((True, shelf), (False, hidden)):
            with self.subTest(mobility_visible=visible):
                record_frame(f'synthetic:mobility-only-visible-{visible}')
                record_action(f'input={sha256(image.tobytes()).hexdigest()}')
                tab = copy(COMMON_STORE_CHECK.buttons[0])
                tab.load_search(SUB_STORE_ENTRY.area)
                self.assertTrue(STORE_CHECK.match_template(image))
                self.assertTrue(BACK.match_template_color(image))
                self.assertTrue(tab.match_template_color(image))
                matches = []
                for marker in markers:
                    probe = copy(marker.buttons[0])
                    probe.load_search(items.STORE_ITEMS_SEARCH.area)
                    if probe.match_template_color(image):
                        matches.append(marker.name)
                record_action(f'markers={matches}')
                self.assertEqual(matches, ['MOBILITY_40'] if visible else [])
                self.assertEqual(_store_shelf_has_content(image), visible)
                self._check_dashboard_route(self.store_config('global_cn'), True, [image], trusted=visible)

    def test_store_wrong_gift_and_zero_quantity_never_authorize_payment(self):
        from tasks.store.current import CurrentStore
        from tasks.store.friendship_gift import GiftCard
        from tasks.store.purchase import PurchaseCounterPreset, ocr_purchase_counter

        manifest = Path(__file__).resolve().parents[1] / 'fixtures/store/manifest.json'
        self.addCleanup(server.set_lang, 'global_cn')
        for lang, keys in (
            ('cn', ('165403-170', '165427-976')),
            ('global_cn', ('162358-223', '162422-790')),
        ):
            for key in keys:
                with self.subTest(key=key):
                    config = self.store_config(lang)
                    image = fixture_image(manifest, '20261214-' + key)
                    # The selection frame was not recorded. Simulate only
                    # that step, then hold this one real dialog until exit.
                    replay = self.replay([scene()])
                    task = replay.task
                    task.config = config
                    config.StoreDaily_BuyDailyFreeItem = False
                    config.StoreDaily_BuyFriendshipMobility40 = False
                    config.StoreDaily_BuyFriendshipArenaFlag = False
                    config.StoreWeekly_BuyFriendshipArtifactEnhancementStone = 0
                    config.StoreWeekly_BuyFriendshipGiftSelectionChest = 1
                    gift = next(plan for plan in task._build_free_store_items()
                                if plan.name == 'friendship_gift_selection_chest')
                    self.assertEqual(gift.desired_quantity, int(lang == 'global_cn'))
                    self.assertTrue(gift.single_purchase)
                    task._purchase_submitted = False
                    task._click_purchase_target = Mock(return_value=True)
                    task._is_on_any_store_page = Mock(return_value=True)
                    task.ui_additional = Mock(return_value=False)
                    task._save_debug_image = Mock()
                    task.appear = CurrentStore.appear.__get__(task)
                    task.match_template_color = CurrentStore.match_template_color.__get__(task)
                    task.device.image = image
                    task.device.screenshot = lambda: self.clock.advance(1)
                    preset = PurchaseCounterPreset('Quantity', task.BUY_COUNTER_AREA)
                    self.assertEqual(task._detect_purchase_popup_layout(), 'multi')
                    started = self.clock.now
                    if lang == 'cn':
                        config.StoreWeekly_BuyInheritancePotentialFragments = 0
                        config.StoreWeekly_BuyInheritanceEquipmentReforgingStoneSelectionChest = False
                        config.StoreWeekly_BuyInheritanceMorogora = 2
                        config.StoreWeekly_BuyInheritanceLesserArtifactCharm = 0
                        config.StoreWeekly_BuyInheritanceGreaterArtifactCharm = False
                        config.StoreWeekly_BuyInheritanceLesserAccessoryCharm = 0
                        config.StoreWeekly_BuyInheritanceGreaterAccessoryCharm = False
                        item = next(plan for plan in task._build_inheritance_store_items()
                                    if plan.name == 'inheritance_morogora')
                        self.assertEqual((item.desired_quantity, item.purchase_limit), (2, 2))
                        self.assertEqual(task._ocr_remaining_purchase_times(item), 2)
                        self.assertEqual(ocr_purchase_counter(image, task.config, preset), (1, -1, 0))
                        self.assertEqual(task._ocr_purchase_counter(item), (1, -1, 0))
                        layout = task._detect_purchase_popup_layout
                        task._detect_purchase_popup_layout = lambda task=task, layout=layout: (
                            layout() if task._click_purchase_target.called else 'unknown'
                        )
                    else:
                        item = gift
                        self.assertFalse(task._popup_ready())
                        self.assertEqual(ocr_purchase_counter(image, task.config, preset), (1, 4, 5))
                        task._shop_ready = lambda task=task: not task._click_purchase_target.called
                        task._read_card = Mock(return_value=GiftCard(10, 200, 1000))
                    result = task._purchase_item(item)
                    self.assert_resource_server(config)
                    task._click_purchase_target.assert_called_once_with(item)
                    self.assertEqual((result.success, result.quantity), (False, 0))
                    self.assertFalse(task._purchase_submitted)
                    self.assertEqual(replay.actions, [])
                    if lang == 'global_cn':
                        self.assertLess(self.clock.now - started, 5)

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

    def test_free_store_multi_payment_requires_same_shelf_before_next_item(self):
        available = scene('FREE_STORE_CHECK', 'LESSER_ARTIFACT_CHARM', seconds=1.3)
        multi = scene('BUY_CONFIRM_MULTI', 'BUY_MAX', count=(3, 0, 3), seconds=1.3)
        other = scene('BUY_CONFIRM_SINGLE', seconds=1.3)
        wrong_tab = scene('INHERITANCE_STONE_STORE_CHECK', seconds=1.3)
        for after, settled in (
            ([multi, multi, available, other, available, available], True),
            ([multi, available] + [multi] * 10, False),
            ([multi, available] + [other] * 10, False),
            ([multi] + [wrong_tab] * 10, False),
        ):
            with self.subTest(last=after[-1], settled=settled):
                r = self.replay([available] * 3 + [
                    scene('BUY_CONFIRM_MULTI', 'BUY_MAX', count=(1, 2, 3)), multi,
                ] + after)
                task = r.task
                task._purchase_switch_cooldown = Timer(1)
                task.purchase_stats = {}
                config = task.config
                config.StoreDaily_BuyDailyFreeItem = False
                config.StoreDaily_BuyFriendshipMobility40 = False
                config.StoreDaily_BuyFriendshipArenaFlag = False
                config.StoreWeekly_BuyFriendshipArtifactEnhancementStone = 3
                config.StoreWeekly_BuyFriendshipGiftSelectionChest = 0
                task._ocr_remaining_purchase_times = lambda _: 3
                task._ocr_purchase_counter = lambda _: r.frame['count']
                items = task._build_free_store_items()
                if not settled:
                    items.append(ItemPurchasePlan('next', DAILY_FREE_ITEM))
                self.assertEqual(task._run_store_page_items('free store', task._enter_free_store, items), settled)
                self.assertEqual(r.actions, [
                    (2, 'LESSER_ARTIFACT_CHARM'), (3, 'BUY_MAX'), (4, 'BUY_CONFIRM_MULTI'),
                ])
                self.assertEqual(task.purchase_stats, {'free_lesser_artifact_charm': 3} if settled else {})
                if settled:
                    self.assertEqual(r.index, len(r.frames) - 1)
                else:
                    self.assertAlmostEqual(self.clock.now - r.action_times[-1][1], 13)

    def test_confirmation_requires_quantity_on_the_payment_frame(self):
        item = ItemPurchasePlan('limited', DAILY_FREE_ITEM, desired_quantity=2, quantity_strategy='target')
        r = self.replay([shelf(available=True)] * 2 + [
            scene('BUY_MAX', count=(2, 0, 2)),
            scene('BUY_CONFIRM_MULTI', 'BUY_MAX', count=(1, 1, 2)),
            scene('BUY_CONFIRM_SINGLE'),
        ])
        r.task._ocr_purchase_counter = lambda _: r.frame['count']
        result = r.task._purchase_item(item)
        self.assertEqual((result.success, result.quantity), (False, 0))
        self.assertEqual(r.actions, [(1, 'DAILY_FREE_ITEM'), (3, 'BUY_MAX')])

        r = self.replay([shelf(available=True)] * 2 + [scene('BUY_CONFIRM_MULTI')])
        result = r.task._purchase_item(ItemPurchasePlan('single', DAILY_FREE_ITEM))
        self.assertEqual((result.success, result.quantity), (False, 0))
        self.assertEqual(r.actions, [(1, 'DAILY_FREE_ITEM')])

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
