if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.store.current", "Store",
             "进入普通商店的免费商品页，不购买或领取。")
    raise SystemExit(0)

from datetime import datetime
from pathlib import Path
from typing import Literal

from module.base.button import ButtonWrapper, ClickButton
from module.base.timer import Timer
from module.base.utils import save_image
from module.config import server
from module.exception import RequestHumanTakeover, SessionInterrupted
from module.logger import logger
from tasks.base.assets.assets_base_popup import (
    NETWORK_ERROR_ABNORMAL,
    NETWORK_ERROR_DISCONNECT,
    TOUCH_TO_CLOSE,
)
from tasks.base.page import page_main, page_store
from tasks.base.ui import UI
from tasks.store.friendship_gift import FriendshipGiftMixin
from tasks.store.assets.assets_store_friendship_gift import FRIENDSHIP_GIFT_ITEM
from tasks.store.purchase import (
    ItemPurchasePlan,
    PurchaseCounterPreset,
    PurchaseResult,
    counter_to_text,
    is_valid_purchase_counter,
    normalize_config_purchase_quantity,
    ocr_purchase_counter,
    ocr_remaining_buy_times,
    plan_purchase_selection,
    resolve_period_purchase_quantity,
)
from tasks.store.assets.assets_store_actions import (
    BUY_CONFIRM_MULTI,
    BUY_CONFIRM_SINGLE,
    BUY_MAX,
    BUY_MIN,
    BUY_TIMES_MINUS,
    BUY_TIMES_PLUS,
    OCR_BUY_TIMES,
    OCR_REMAINING_BUY_TIMES,
)
from tasks.store.assets.assets_store_items import (
    ARENA_FLAG,
    DAILY_FREE_ITEM,
    EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
    GREATER_ACCESSORY_CHARM,
    GREATER_ARTIFACT_CHARM,
    ITEM_IN_CD,
    LESSER_ACCESSORY_CHARM,
    LESSER_ARTIFACT_CHARM,
    MOBILITY_40,
    MOROGORA,
    POTENTIAL_FRAGMENTS,
    STORE_ITEMS_SEARCH,
)
from tasks.store.assets.assets_store_entries import (
    COMMON_STORE_CHECK,
    COMMON_STORE_ENTRY,
    CONQUEST_POINTS_STORE_CHECK,
    CONQUEST_POINTS_STORE_ENTRY,
    FREE_STORE_CHECK,
    FREE_STORE_ENTRY,
    INHERITANCE_STONE_STORE_CHECK,
    INHERITANCE_STONE_STORE_ENTRY,
    STORE_CHECK,
    SUB_STORE_ENTRY,
    SUB_TAB_ENTRY,
)

PurchasePopupLayout = Literal['unknown', 'single', 'multi']


class CurrentStore(FriendshipGiftMixin, UI):
    CONFIRM_SIMILARITY = 0.85
    INHERITANCE_SCROLL_START = (1060, 392)
    INHERITANCE_SCROLL_END = (720, 392)
    PURCHASE_SWITCH_COOLDOWN_SECONDS = 1
    POST_PURCHASE_SETTLE_TIMEOUT_SECONDS = 4
    POST_PURCHASE_STABLE_FRAMES = 2
    INHERITANCE_SCROLL_INTERVAL_SECONDS = 1
    # Purchase popup counter area is shared across store items.
    # If only one purchase remains, the `x/y` counter may disappear.
    BUY_COUNTER_AREA = OCR_BUY_TIMES.area
    REMAINING_BUY_TIMES_AREA = OCR_REMAINING_BUY_TIMES.area

    def __init__(self, config, device, task='Store'):
        super().__init__(config, device=device, task=task)
        self.buy_confirm_multi_asset: ButtonWrapper = BUY_CONFIRM_MULTI
        self.buy_confirm_single_asset: ButtonWrapper = BUY_CONFIRM_SINGLE
        self.buy_max_asset: ButtonWrapper = BUY_MAX
        self.buy_min_asset: ButtonWrapper = BUY_MIN
        self.buy_times_minus_asset: ButtonWrapper = BUY_TIMES_MINUS
        self.buy_times_plus_asset: ButtonWrapper = BUY_TIMES_PLUS
        self._purchase_switch_cooldown = Timer(self.PURCHASE_SWITCH_COOLDOWN_SECONDS, count=0)
        self.purchase_stats: dict[str, int] = {}

    def _build_free_store_items(self) -> list[ItemPurchasePlan]:
        return [
            ItemPurchasePlan(
                name='daily_free_item',
                asset=DAILY_FREE_ITEM,
                desired_quantity=1 if self.config.StoreDaily_BuyDailyFreeItem else 0,
                direct_click=True,
                requires_reward_popup=True,
            ),
            ItemPurchasePlan(
                name='free_mobility_40',
                asset=MOBILITY_40,
                desired_quantity=1 if self.config.StoreDaily_BuyFriendshipMobility40 else 0,
                quantity_strategy='once',
                direct_click=True,
            ),
            ItemPurchasePlan(
                name='free_arena_flag',
                asset=ARENA_FLAG,
                desired_quantity=1 if self.config.StoreDaily_BuyFriendshipArenaFlag else 0,
                quantity_strategy='once',
                direct_click=True,
            ),
            ItemPurchasePlan(
                name='free_lesser_artifact_charm',
                asset=LESSER_ARTIFACT_CHARM,
                # Keep using the legacy friendship field until the shared store
                # config schema can be renamed for the new oversea UI.
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyFriendshipArtifactEnhancementStone,
                    maximum=3,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreFreeLesserArtifactCharmCounter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=3,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreFreeLesserArtifactCharmRemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
            ItemPurchasePlan(
                name='friendship_gift_selection_chest',
                asset=FRIENDSHIP_GIFT_ITEM,
                desired_quantity=(normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyFriendshipGiftSelectionChest, maximum=10)
                    if server.is_oversea_server(self.config.Emulator_PackageName)
                    and server.lang == 'global_cn'
                    else 0),
                quantity_strategy='target',
                purchase_limit=10,
                direct_click=True,
                single_purchase=True,
            ),
        ]

    def _build_inheritance_store_items(self) -> list[ItemPurchasePlan]:
        return [
            ItemPurchasePlan(
                name='inheritance_potential_fragments',
                asset=POTENTIAL_FRAGMENTS,
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyInheritancePotentialFragments,
                    maximum=2,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreInheritancePotentialFragmentsCounter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=2,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreInheritancePotentialFragmentsRemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
            ItemPurchasePlan(
                name='inheritance_reforging_stone_selection_chest',
                asset=EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
                desired_quantity=(
                    1
                    if self.config.StoreWeekly_BuyInheritanceEquipmentReforgingStoneSelectionChest
                    else 0
                ),
                quantity_strategy='once',
                direct_click=True,
            ),
            ItemPurchasePlan(
                name='inheritance_morogora',
                asset=MOROGORA,
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyInheritanceMorogora,
                    maximum=2,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceMorogoraCounter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=2,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceMorogoraRemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
            ItemPurchasePlan(
                name='inheritance_lesser_artifact_charm',
                asset=LESSER_ARTIFACT_CHARM,
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyInheritanceLesserArtifactCharm,
                    maximum=3,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceLesserArtifactCharmCounter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=3,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceLesserArtifactCharmRemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
            ItemPurchasePlan(
                name='inheritance_greater_artifact_charm',
                asset=GREATER_ARTIFACT_CHARM,
                desired_quantity=(
                    1 if self.config.StoreWeekly_BuyInheritanceGreaterArtifactCharm else 0
                ),
                quantity_strategy='once',
                direct_click=True,
            ),
            ItemPurchasePlan(
                name='inheritance_lesser_accessory_charm',
                asset=LESSER_ACCESSORY_CHARM,
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreWeekly_BuyInheritanceLesserAccessoryCharm,
                    maximum=3,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceLesserAccessoryCharmCounter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=3,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreInheritanceLesserAccessoryCharmRemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
            ItemPurchasePlan(
                name='inheritance_greater_accessory_charm',
                asset=GREATER_ACCESSORY_CHARM,
                desired_quantity=(
                    1 if self.config.StoreWeekly_BuyInheritanceGreaterAccessoryCharm else 0
                ),
                quantity_strategy='once',
                direct_click=True,
            ),
        ]

    def _build_conquest_store_items(self) -> list[ItemPurchasePlan]:
        return [
            ItemPurchasePlan(
                name='conquest_morogora',
                asset=MOROGORA,
                desired_quantity=1 if self.config.StoreWeekly_BuyConquestMorogora else 0,
                quantity_strategy='once',
                direct_click=True,
            ),
            ItemPurchasePlan(
                name='conquest_mobility_40',
                asset=MOBILITY_40,
                desired_quantity=normalize_config_purchase_quantity(
                    self.config.StoreDaily_BuyConquestMobility40,
                    maximum=3,
                ),
                quantity_strategy='target',
                direct_click=True,
                counter_preset=PurchaseCounterPreset(
                    name='StoreConquestMobility40Counter',
                    area=self.BUY_COUNTER_AREA,
                ),
                purchase_limit=3,
                remaining_counter_preset=PurchaseCounterPreset(
                    name='StoreConquestMobility40RemainingTimes',
                    area=self.REMAINING_BUY_TIMES_AREA,
                ),
            ),
        ]

    @staticmethod
    def _enabled_items(items: list[ItemPurchasePlan]) -> list[ItemPurchasePlan]:
        return [item for item in items if item.desired_quantity > 0]

    def _load_shared_item_search(self):
        for button in (
            ARENA_FLAG,
            DAILY_FREE_ITEM,
            EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
            GREATER_ACCESSORY_CHARM,
            GREATER_ARTIFACT_CHARM,
            ITEM_IN_CD,
            LESSER_ACCESSORY_CHARM,
            LESSER_ARTIFACT_CHARM,
            MOBILITY_40,
            MOROGORA,
            POTENTIAL_FRAGMENTS,
        ):
            button.load_search(STORE_ITEMS_SEARCH.area)

    @staticmethod
    def _load_sub_store_entry_search() -> None:
        # The outer store list is a vertical column whose position changes when
        # promotional entries are inserted. Search the complete column for both
        # selected and unselected states instead of keeping version-specific Y
        # coordinates.
        for button in (
            COMMON_STORE_CHECK,
            COMMON_STORE_ENTRY,
            CONQUEST_POINTS_STORE_CHECK,
            CONQUEST_POINTS_STORE_ENTRY,
        ):
            button.load_search(SUB_STORE_ENTRY.area)

        # Promotional tabs can shift the free and inheritance tabs horizontally.
        # Unselected entries live inside the tab row, so they use its complete
        # area directly.
        for button in (
            FREE_STORE_ENTRY,
            INHERITANCE_STONE_STORE_ENTRY,
        ):
            button.load_search(SUB_TAB_ENTRY.area)

    def _save_debug_image(self, tag: str):
        now = datetime.now()
        folder = Path('log/store_debug') / now.strftime('%Y%m%d')
        folder.mkdir(parents=True, exist_ok=True)
        image_path = folder / f"{now.strftime('%Y%m%d_%H%M%S_%f')}_{tag}.png"
        save_image(self.device.image, str(image_path))
        logger.info(f'Store debug image: {image_path}')

    def _log_purchase_debug(self, item_name: str, item_asset: ButtonWrapper, reason: str):
        item_matches = item_asset.match_multi_template(self.device.image, threshold=30)
        item_purchaseable = item_asset.match_template_color(self.device.image, threshold=30)
        single_confirm = self.appear(
            self.buy_confirm_single_asset,
            interval=0,
            similarity=self.CONFIRM_SIMILARITY,
        )
        multi_confirm = self.appear(
            self.buy_confirm_multi_asset,
            interval=0,
            similarity=self.CONFIRM_SIMILARITY,
        )
        layout = self._detect_purchase_popup_layout()
        logger.warning(
            f'[StoreDebug] {item_name} {reason}: item_matches={len(item_matches)}, '
            f'item_purchaseable={item_purchaseable}, single_confirm={single_confirm}, '
            f'multi_confirm={multi_confirm}, layout={layout}, in_store={self._is_on_any_store_page()}'
        )
        if item_matches:
            logger.info(f'[StoreDebug] {item_name} item_areas={ [m.area for m in item_matches[:3]] }')
        self._save_debug_image(f'{item_name}_{reason}')

    @staticmethod
    def _button_center_x(button: ClickButton) -> float:
        return (button.area[0] + button.area[2]) / 2

    @staticmethod
    def _button_center_y(button: ClickButton) -> float:
        return (button.area[1] + button.area[3]) / 2

    @staticmethod
    def _has_item(item_asset: ButtonWrapper, image) -> bool:
        return len(item_asset.match_multi_template(image, threshold=30)) > 0

    @staticmethod
    def _first_item_button(item_asset: ButtonWrapper, image, axis='y') -> ClickButton | None:
        matches = item_asset.match_multi_template(image, threshold=30)
        if not matches:
            return None

        if axis == 'x':
            return sorted(matches, key=lambda x: (x.area[0], x.area[1]))[0]
        return sorted(matches, key=lambda x: (x.area[1], x.area[0]))[0]

    def _is_on_any_store_page(self) -> bool:
        for check_button in (
            FREE_STORE_CHECK,
            INHERITANCE_STONE_STORE_CHECK,
            CONQUEST_POINTS_STORE_CHECK,
            COMMON_STORE_CHECK,
            STORE_CHECK,
        ):
            # Store anchors remain visible behind the reward overlay. Require
            # their active color before using the background as a return state.
            if self.match_template_color(check_button, interval=0):
                return True
        return False

    def _match_purchaseable_item(self, item_asset: ButtonWrapper) -> bool:
        """
        Current oversea store enters the purchase popup by clicking the item card
        itself. A sold-out card usually stays in place but turns gray, so plain
        template presence is not enough here:

        1. `match_template*()` answers "did this card exist in the viewport?"
        2. `match_template_color()` answers "did we locate this exact card and
           is it still in the active color state?"

        That matches the new UI semantics much better than the legacy
        "item + BUY button" pairing logic.
        """
        return item_asset.match_template_color(self.device.image, threshold=30)

    def _item_ready_for_purchase(self, item: ItemPurchasePlan) -> bool:
        return self._match_purchaseable_item(item.asset)

    def _click_purchase_target(self, item: ItemPurchasePlan) -> bool:
        if not self._match_purchaseable_item(item.asset):
            return False

        logger.info(f'{item.name} -> {item.asset.button}')
        self.device.click(item.asset)
        self._clear_purchase_popup_intervals()
        return True

    def _clear_purchase_popup_intervals(self) -> None:
        self.interval_clear(self.buy_confirm_single_asset)
        self.interval_clear(self.buy_confirm_multi_asset)
        self.interval_clear(self.buy_min_asset)
        self.interval_clear(self.buy_max_asset)
        self.interval_clear(self.buy_times_minus_asset)
        self.interval_clear(self.buy_times_plus_asset)

    def _click_purchase_quantity_action(self, action: str) -> bool:
        if action == 'min':
            return self.appear_then_click(self.buy_min_asset, interval=1, similarity=0.8)
        if action == 'max':
            return self.appear_then_click(self.buy_max_asset, interval=1, similarity=0.8)
        if action == 'plus':
            return self.appear_then_click(self.buy_times_plus_asset, interval=1, similarity=0.8)
        if action == 'minus':
            return self.appear_then_click(self.buy_times_minus_asset, interval=1, similarity=0.8)
        return False

    @staticmethod
    def _needs_remaining_target_resolution(item: ItemPurchasePlan) -> bool:
        return (
            item.quantity_strategy == 'target'
            and item.purchase_limit > 1
            and item.remaining_counter_preset is not None
        )

    @staticmethod
    def _requires_quantity_adjustment(strategy: str, desired_quantity: int) -> bool:
        return strategy == 'max' or (strategy == 'target' and desired_quantity > 0)

    def _has_purchase_quantity_controls(self) -> bool:
        return (
            self.appear(self.buy_max_asset, interval=0, similarity=0.8)
            or self.appear(self.buy_min_asset, interval=0, similarity=0.8)
            or self.appear(self.buy_times_plus_asset, interval=0, similarity=0.8)
            or self.appear(self.buy_times_minus_asset, interval=0, similarity=0.8)
        )

    def _detect_purchase_popup_layout(self) -> PurchasePopupLayout:
        if self._has_purchase_quantity_controls():
            return 'multi'
        if self.appear(
            self.buy_confirm_multi_asset,
            interval=0,
            similarity=self.CONFIRM_SIMILARITY,
        ):
            return 'multi'
        if self.appear(
            self.buy_confirm_single_asset,
            interval=0,
            similarity=self.CONFIRM_SIMILARITY,
        ):
            return 'single'
        return 'unknown'

    def _click_purchase_confirm(self, layout: PurchasePopupLayout, interval=1) -> bool:
        if layout == 'multi':
            return self.appear_then_click(
                self.buy_confirm_multi_asset,
                interval=interval,
                similarity=self.CONFIRM_SIMILARITY,
            )
        if layout == 'single':
            return self.appear_then_click(
                self.buy_confirm_single_asset,
                interval=interval,
                similarity=self.CONFIRM_SIMILARITY,
            )
        return False

    def _close_purchase_popup_without_confirm(self, interval=1) -> bool:
        """
        Explicitly cancel the current store purchase popup.

        In store purchase popups, `POPUP_CANCEL` is the only valid "do not buy"
        action. After the click is sent, the popup should naturally transition
        back to the current sub-store unless a network error interrupts it.
        Generic `TOUCH_TO_CLOSE` belongs to free-item reward popups handled by
        global UI logic, not to ordinary store purchase cancellation.
        """
        return self.handle_popup_cancel(interval=interval)

    def _ocr_purchase_counter(self, item: ItemPurchasePlan) -> tuple[int, int, int]:
        if item.counter_preset is None:
            return 0, 0, 0

        counter = ocr_purchase_counter(self.device.image, self.config, item.counter_preset)
        if is_valid_purchase_counter(counter):
            if item.purchase_limit > 1 and counter[2] > item.purchase_limit:
                logger.warning(
                    f'{item.name}: purchase counter total={counter[2]} exceeds '
                    f'purchase_limit={item.purchase_limit}'
                )
                return 0, 0, 0
            logger.attr(f'{item.name}.BuyCounter', counter_to_text(counter))
        else:
            logger.warning(f'{item.name}: invalid purchase counter OCR')
        return counter

    def _ocr_remaining_purchase_times(self, item: ItemPurchasePlan) -> int:
        if item.remaining_counter_preset is None:
            return 0

        remaining_times = ocr_remaining_buy_times(
            self.device.image,
            self.config,
            item.remaining_counter_preset,
        )
        if remaining_times <= 0:
            return 0
        if remaining_times > item.purchase_limit:
            logger.warning(
                f'{item.name}: remaining buy times OCR={remaining_times} exceeds '
                f'purchase_limit={item.purchase_limit}'
            )
            return 0
        logger.attr(f'{item.name}.RemainingBuyTimes', remaining_times)
        return remaining_times

    def _resolve_remaining_purchase_times(
        self,
        item: ItemPurchasePlan,
        layout: PurchasePopupLayout,
    ) -> tuple[int, tuple[int, int, int], str]:
        if layout == 'single':
            logger.info(f'{item.name}: single popup layout, remaining buy times=1')
            return 1, (0, 0, 0), 'single_layout'
        if layout != 'multi':
            return 0, (0, 0, 0), 'pending'

        remaining_times = self._ocr_remaining_purchase_times(item)
        if remaining_times > 0:
            return remaining_times, (0, 0, 0), 'remaining_counter'

        purchase_counter = self._ocr_purchase_counter(item)
        if is_valid_purchase_counter(purchase_counter):
            _, _, total = purchase_counter
            logger.info(
                f'{item.name}: fallback remaining buy times from purchase counter total={total}'
            )
            return total, purchase_counter, 'purchase_counter_total'

        return 0, (0, 0, 0), 'pending'

    def _record_purchase_result(self, item: ItemPurchasePlan, result: PurchaseResult) -> None:
        # A sequence of single payments can fail after earlier purchases were
        # verified. Keep those purchases in the summary even when it stops.
        if not result.success and result.quantity <= 0:
            return

        self.purchase_stats[item.name] = self.purchase_stats.get(item.name, 0) + result.quantity
        logger.info(
            f'{item.name} purchased quantity={result.quantity} '
            f'(source={result.quantity_source})'
        )
        if is_valid_purchase_counter(result.counter):
            logger.info(f'{item.name} counter={counter_to_text(result.counter)}')

    def _purchase_item(self, item: ItemPurchasePlan, *, inheritance_receipt: Timer | None = None) -> PurchaseResult:
        from tasks.base.resource_scheduling import ResourceCoordinator

        ResourceCoordinator(self.config).request("Store")
        logger.info(f'Purchase {item.name}')
        if item.single_purchase:
            return self._purchase_friendship_gift(item)
        timeout = Timer(12).start()
        clicked_target = False
        clicked_confirm = False
        clicked_cancel = False
        reward_seen = False
        reward_closed = False
        # This bounds the whole free claim from its first item click. Neither
        # retries nor network recovery may restart it. A frame-count minimum
        # would let slow screenshots extend this short flow indefinitely.
        reward_timeout = Timer(20, count=0)
        layout: PurchasePopupLayout = 'unknown'
        purchase_interrupted = False
        needs_target_resolution = self._needs_remaining_target_resolution(item)
        effective_desired_quantity = item.desired_quantity
        pending_target_resolution = needs_target_resolution
        pending_quantity_adjustment = (
            False
            if pending_target_resolution
            else self._requires_quantity_adjustment(item.quantity_strategy, effective_desired_quantity)
        )
        quantity_resolved = (not pending_target_resolution) and (not pending_quantity_adjustment)
        purchase_counter = (0, 0, 0)
        last_adjustment_counter = None
        purchase_quantity = 1
        quantity_source = 'default'
        skipping_purchase = False
        target_retry = Timer(0.8, count=2).start()

        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning(f'Purchase {item.name} timeout')
                self._log_purchase_debug(item.name, item.asset, 'timeout')
                return PurchaseResult(success=False)

            if clicked_target and item.requires_reward_popup and reward_timeout.reached():
                logger.warning(f'{item.name}: reward popup did not settle')
                return PurchaseResult(success=False)

            if self.appear(NETWORK_ERROR_DISCONNECT) or self.appear(NETWORK_ERROR_ABNORMAL):
                # A recognized network dialog still blocks reward handling
                # when its retry button is on cooldown. A False handler result
                # means no click happened, not that this dialog disappeared.
                if self.handle_network_error() and not (clicked_confirm and inheritance_receipt is not None):
                    timeout.reset()
                if clicked_target and not item.requires_reward_popup:
                    purchase_interrupted = True
                continue

            # The current free-goods flow claims on the first item click and
            # opens the reward directly; it no longer displays a purchase
            # confirmation. Once that click is sent, this branch owns the
            # remaining flow: wait for the reward, retry only its close, then
            # wait for an active store. Never click the item or a confirmation
            # again. A delayed reward or loading frame is not permission to
            # repeat a claim that may already have reached the server.
            # A close click is not proof that the overlay disappeared.
            # Network dialogs above take priority even while their retry is on
            # cooldown, because they share the same TOUCH_TO_CLOSE artwork.
            if clicked_target and item.requires_reward_popup:
                # The reward timer, not the ordinary purchase timer, bounds
                # this phase. Reset the latter only inside this branch; that
                # preserves the 20-second total cap while preventing a normal
                # loading delay from being reported as an unrecognized frame.
                timeout.reset()
                if self.appear(TOUCH_TO_CLOSE):
                    if not reward_seen:
                        reward_seen = True
                        logger.info(f'{item.name}: reward popup observed')
                    if self.handle_touch_to_close(interval=2):
                        reward_closed = True
                    continue
                if (reward_closed and self._is_on_any_store_page()
                        and self._detect_purchase_popup_layout() == 'unknown'):
                    logger.info(f'{item.name}: reward closed, returned to store')
                    return PurchaseResult(
                        success=True,
                        quantity=purchase_quantity,
                        counter=purchase_counter,
                        quantity_source=quantity_source,
                    )
                # A return to the title can happen even after the reward closed.
                if self.ui_additional():
                    timeout.reset()
                continue

            current_layout = self._detect_purchase_popup_layout()
            if clicked_confirm and inheritance_receipt is not None:
                # A submitted inheritance order owns this loop until its own
                # tab returns. Even a different or reopened dialog cannot
                # authorize another payment, adjustment or shelf selection.
                if current_layout != 'unknown' or self.ui_additional():
                    continue
                if self.match_template_color(INHERITANCE_STONE_STORE_CHECK, threshold=30):
                    return PurchaseResult(True, purchase_quantity, purchase_counter, quantity_source)
                continue
            if not clicked_target and current_layout != 'unknown':
                # A late dialog can arrive between the shelf check and this
                # screenshot. Only a new shelf selection can authorize payment.
                self._close_purchase_popup_without_confirm(interval=1)
                continue

            if self.ui_additional():
                timeout.reset()
                if clicked_target:
                    purchase_interrupted = True
                continue

            if layout != 'unknown' and current_layout != layout:
                purchase_interrupted = True
            elif current_layout != 'unknown' and layout == 'unknown':
                layout = current_layout
                logger.info(f'{item.name}: purchase popup layout={layout}')
                timeout.reset()
            popup_active = current_layout != 'unknown'
            if skipping_purchase and self._is_on_any_store_page() and not popup_active:
                logger.info(f'{item.name}: target total already reached, skip purchase')
                return PurchaseResult(success=False, quantity=0, quantity_source='target_reached')

            if clicked_confirm or clicked_cancel:
                store_visible = self._is_on_any_store_page()
                if clicked_cancel and store_visible and not popup_active:
                    logger.info(f'{item.name}: target total already reached, skip purchase')
                    return PurchaseResult(success=False, quantity=0, quantity_source='target_reached')
                if clicked_confirm and store_visible and not popup_active:
                    return PurchaseResult(
                        success=True,
                        quantity=purchase_quantity,
                        counter=purchase_counter,
                        quantity_source=quantity_source,
                    )

            if purchase_interrupted:
                # A submitted purchase may still return to the shelf. Its
                # observed quantity never authorizes a new or reopened popup.
                if (clicked_confirm or clicked_cancel) and not popup_active:
                    continue
                logger.warning(f'{item.name}: purchase dialog interrupted')
                return PurchaseResult(success=False)

            if not clicked_target:
                if not self._is_on_any_store_page():
                    continue

                if self._click_purchase_target(item):
                    clicked_target = True
                    if item.requires_reward_popup:
                        self._purchase_submitted = True
                        reward_timeout.start()
                    layout = 'unknown'
                    pending_target_resolution = needs_target_resolution
                    effective_desired_quantity = item.desired_quantity
                    pending_quantity_adjustment = (
                        False
                        if pending_target_resolution
                        else self._requires_quantity_adjustment(
                            item.quantity_strategy,
                            effective_desired_quantity,
                        )
                    )
                    quantity_resolved = (not pending_target_resolution) and (not pending_quantity_adjustment)
                    purchase_counter = (0, 0, 0)
                    purchase_quantity = 1
                    quantity_source = 'default'
                    target_retry.reset()
                    timeout.reset()
                    continue

                logger.warning(f'{item.name} not found in current store page')
                self._log_purchase_debug(item.name, item.asset, 'not_found')
                return PurchaseResult(success=False)

            progress = False

            if not popup_active:
                # Retry a missed shelf selection only before its first dialog.
                if (target_retry.reached() and self._is_on_any_store_page()
                        and self._click_purchase_target(item)):
                    target_retry.reset()
                    timeout.reset()
                continue

            if pending_target_resolution:
                remaining_times, resolved_counter, remaining_source = self._resolve_remaining_purchase_times(
                    item,
                    layout,
                )
                if remaining_times <= 0:
                    continue

                already_bought, effective_desired_quantity = resolve_period_purchase_quantity(
                    desired_total=item.desired_quantity,
                    purchase_limit=item.purchase_limit,
                    remaining_times=remaining_times,
                )
                logger.info(
                    f'{item.name}: desired_total={item.desired_quantity}, '
                    f'purchase_limit={item.purchase_limit}, remaining_times={remaining_times}, '
                    f'already_bought={already_bought}, need_to_buy={effective_desired_quantity}'
                )
                purchase_counter = resolved_counter
                pending_target_resolution = False
                purchase_quantity = effective_desired_quantity
                quantity_source = remaining_source
                pending_quantity_adjustment = (
                    layout == 'multi'
                    and self._requires_quantity_adjustment(
                        item.quantity_strategy,
                        effective_desired_quantity,
                    )
                )
                quantity_resolved = not pending_quantity_adjustment

                if effective_desired_quantity <= 0:
                    # Once the configured period target is already satisfied, do
                    # not touch confirm again. Store purchase popups have an
                    # explicit "do not buy" button. Retry it while the popup
                    # remains visible; a sent cancel is not a closed dialog.
                    skipping_purchase = True
                    purchase_quantity = 0
                    quantity_source = 'target_reached'
                    quantity_resolved = False
                    pending_quantity_adjustment = False
                    if self._close_purchase_popup_without_confirm(interval=1):
                        clicked_cancel = True
                        progress = True
                    if progress:
                        timeout.reset()
                    continue

                timeout.reset()
                if progress or quantity_resolved:
                    continue

            if skipping_purchase:
                if self._close_purchase_popup_without_confirm(interval=1):
                    clicked_cancel = True
                    timeout.reset()
                    continue
                continue

            if pending_quantity_adjustment:
                if current_layout != 'multi':
                    continue
                if not is_valid_purchase_counter(purchase_counter):
                    purchase_counter = self._ocr_purchase_counter(item)
                if is_valid_purchase_counter(purchase_counter):
                    selection = plan_purchase_selection(
                        strategy=item.quantity_strategy,
                        counter=purchase_counter,
                        desired_quantity=effective_desired_quantity,
                        fallback=1,
                    )
                    if selection.action != 'none':
                        logger.info(
                            f'{item.name}: adjust quantity action={selection.action} '
                            f'target={selection.quantity}'
                        )
                        self._click_purchase_quantity_action(selection.action)
                        # A click may be ignored or the same frame seen again.
                        # Only a changed counter advances quantity selection.
                        if purchase_counter != last_adjustment_counter:
                            timeout.reset()
                            last_adjustment_counter = purchase_counter
                        purchase_counter = (0, 0, 0)
                        continue

                    purchase_quantity = selection.quantity
                    if quantity_source == 'default':
                        quantity_source = selection.source
                    pending_quantity_adjustment = False
                    quantity_resolved = True
                else:
                    continue

            if quantity_resolved and self._click_purchase_confirm(
                current_layout, interval=2 if item.requires_reward_popup else 1,
            ):
                if inheritance_receipt is not None:
                    # Start one deadline at submission. It also bounds late
                    # overlays during settlement, not just the first return.
                    timeout = inheritance_receipt
                elif not clicked_confirm:
                    reward_timeout.start()
                clicked_confirm = True
                self._purchase_submitted = True
                progress = True

            if progress:
                timeout.reset()

    def _record_purchase_time(self) -> None:
        self._purchase_switch_cooldown.reset()

    def _wait_purchase_cooldown_before_switch(self) -> None:
        """
        Ensure enough gap from last successful purchase before entering another store page.
        This avoids first-item detection being blocked by lingering purchase-success layers.
        """
        if not self._purchase_switch_cooldown.started():
            return

        logger.info(f'Wait purchase cooldown before store switch: {self.PURCHASE_SWITCH_COOLDOWN_SECONDS}s')
        while 1:
            self.device.screenshot()

            if self.handle_network_error(interval=0.2):
                continue
            if self.ui_additional():
                continue
            if self._detect_purchase_popup_layout() != 'unknown':
                continue
            if not self._is_on_any_store_page():
                continue
            if self._purchase_switch_cooldown.reached():
                return

    def _wait_store_ready_after_purchase(self, *, inheritance_receipt: Timer | None = None) -> bool:
        """
        Wait until the store view is genuinely reusable after a successful buy.

        This follows the same idea used in StarRailCopilot reward/popup flows:
        an action can finish first, while its follow-up reward layer appears a
        little later. Reusing the very first "store visible" frame is unsafe,
        because that late `TOUCH_TO_CLOSE` layer may still cover the next item
        scan. Require a couple of clean store frames in a row so later item
        searches always start from an unobscured screenshot.
        """
        timeout = inheritance_receipt or Timer(self.POST_PURCHASE_SETTLE_TIMEOUT_SECONDS, count=12).start()
        stable_count = 0

        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning('Store: post-purchase settle timeout')
                return False

            if inheritance_receipt is not None:
                # A shelf can flash underneath a delayed confirmation. Only
                # clean returns to the same tab count, and interruptions never
                # move the deadline or make the next item eligible.
                if (self.handle_network_error(interval=0.2)
                        or self._detect_purchase_popup_layout() != 'unknown'
                        or self.ui_additional()
                        or not self.match_template_color(INHERITANCE_STONE_STORE_CHECK, threshold=30)):
                    stable_count = 0
                    continue
            elif (self.handle_network_error(interval=0.2) or self.ui_additional()
                  or self._detect_purchase_popup_layout() != 'unknown'):
                timeout.reset()
                stable_count = 0
                continue
            elif not self._is_on_any_store_page():
                stable_count = 0
                continue

            stable_count += 1
            if stable_count >= self.POST_PURCHASE_STABLE_FRAMES:
                return True

    def _enter_sub_store(
        self,
        name: str,
        check_button: ButtonWrapper,
        entry_button: ButtonWrapper,
        parent_entry_button: ButtonWrapper | None = None,
        skip_first_screenshot: bool = True,
    ) -> bool:
        """
        Enter one concrete store tab without adding overlapping pages globally.

        The store title and outer-category selection remain visible inside
        child tabs, so they cannot uniquely identify a Page. This local loop
        always checks the concrete target first, then enters its outer category
        and finally handles common popups. A bounded timeout prevents an asset
        mismatch from turning into an endless navigation loop.

        Pages:
            in: page_store, any store sub-page
            out: target store tab identified by check_button
        """
        logger.info(f'Store: enter {name}')
        timeout = Timer(15, count=30).start()

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if self.appear(check_button):
                return True

            if timeout.reached():
                logger.critical(f'Store: enter {name} timeout')
                self._save_debug_image(f'enter_{name}_timeout')
                raise RequestHumanTakeover

            if self.appear_then_click(entry_button, interval=2):
                continue
            if parent_entry_button is not None and self.appear_then_click(
                parent_entry_button,
                interval=2,
            ):
                continue
            if self.ui_additional():
                continue

    def _enter_free_store(self, skip_first_screenshot=True) -> bool:
        return self._enter_sub_store(
            name='free_store',
            check_button=FREE_STORE_CHECK,
            entry_button=FREE_STORE_ENTRY,
            parent_entry_button=COMMON_STORE_ENTRY,
            skip_first_screenshot=skip_first_screenshot,
        )

    def _goto_inheritance_stone_store(self, skip_first_screenshot=True) -> bool:
        return self._enter_sub_store(
            name='inheritance_stone_store',
            check_button=INHERITANCE_STONE_STORE_CHECK,
            entry_button=INHERITANCE_STONE_STORE_ENTRY,
            parent_entry_button=COMMON_STORE_ENTRY,
            skip_first_screenshot=skip_first_screenshot,
        )

    def _enter_conquest_points_store(self, skip_first_screenshot=True) -> bool:
        return self._enter_sub_store(
            name='conquest_points_store',
            check_button=CONQUEST_POINTS_STORE_CHECK,
            entry_button=CONQUEST_POINTS_STORE_ENTRY,
            skip_first_screenshot=skip_first_screenshot,
        )

    def _scroll_inheritance_store_once(self):
        # Swipe left to reveal later cards in the horizontal inheritance list.
        self.device.swipe(
            self.INHERITANCE_SCROLL_START,
            self.INHERITANCE_SCROLL_END,
            duration=(0.3, 0.35),
        )

    def _inheritance_scroll_positions(self, target):
        # A new card may precede every overlapping card in template order.
        # Retain each unambiguous match, including secondary landmarks that
        # may be the only ones still visible after the next swipe.
        positions = {}
        for asset in (LESSER_ARTIFACT_CHARM, POTENTIAL_FRAGMENTS, EQUIPMENT_REFORGING_STONE_SELECTION_CHEST,
                      GREATER_ARTIFACT_CHARM, LESSER_ACCESSORY_CHARM, GREATER_ACCESSORY_CHARM, MOROGORA):
            if asset == target:
                continue
            hits = asset.match_multi_template(self.device.image, threshold=30)
            if len(hits) == 1:
                positions[asset] = round(self._button_center_x(hits[0]))
        return positions

    def _reset_inheritance_store_view(self):
        # Re-enter through the sibling tab so the horizontal list restarts from
        # a predictable position before searching for the next item.
        self._enter_free_store(skip_first_screenshot=True)
        self._goto_inheritance_stone_store(skip_first_screenshot=True)

    def _inheritance_store_view_complete(self) -> bool:
        """Check for sold-out cards while the list is still at its start."""
        return (
            INHERITANCE_STONE_STORE_CHECK.match_template_color(self.device.image, threshold=30)
            and self._has_item(ITEM_IN_CD, self.device.image)
        )

    def _locate_inheritance_item(self, item: ItemPurchasePlan) -> bool:
        logger.info(f'Locate {item.name} in inheritance stone store')
        timeout = Timer(12).start()
        scroll_retry = Timer(self.INHERITANCE_SCROLL_INTERVAL_SECONDS).start()
        previous = None
        scrolled = False
        leftmost = {}

        while True:
            self.device.screenshot()
            if timeout.reached():
                logger.warning(f'Locate {item.name} timeout, last observation: {previous}')
                self._save_debug_image(f'locate_{item.name}_timeout')
                return False

            if self.ui_additional() or self.handle_network_error():
                previous = None
                continue
            if not INHERITANCE_STONE_STORE_CHECK.match_template_color(self.device.image, threshold=30):
                previous = None
                continue

            # Consume the settled frame here. A nested wait used to discard it,
            # accept two empty frames as a view and restart the timeout even on
            # a failed swipe. A target outranks a clock in the same viewport.
            if self._item_ready_for_purchase(item):
                state = ('active', item.asset.button)
            elif (target := self._first_item_button(item.asset, self.device.image, axis='x')) is not None:
                state = ('gray', target.area)
            elif (tail := self._first_item_button(ITEM_IN_CD, self.device.image, axis='x')) is not None:
                state = ('tail', tail.area)
            else:
                positions = self._inheritance_scroll_positions(item.asset)
                state = ('shelf', positions) if positions else None

            if state is None or (scrolled and previous != state):
                previous = state
                continue
            previous = state
            if state[0] == 'active':
                return True
            if state[0] in ('gray', 'tail'):
                logger.info(f'{item.name}: inheritance store {state[0]}, not available')
                return False

            # Renew only on a new leftward high-water mark for the SAME icon
            # after a settled scroll. A whole icon width excludes jitter, and
            # the finite viewport bounds renewals even for A/B/A/B bounces.
            advanced = False
            for asset, x in state[1].items():
                if asset not in leftmost:
                    leftmost[asset] = x
                elif scrolled and x <= leftmost[asset] - asset.width:
                    leftmost[asset] = x
                    advanced = True
            if advanced:
                timeout.reset()
            if scroll_retry.reached():
                self._scroll_inheritance_store_once()
                scroll_retry.reset()
                scrolled = True
                previous = None

    def _run_store_page_items(self, name: str, enter, items: list[ItemPurchasePlan]) -> bool:
        items = self._enabled_items(items)
        if not items:
            logger.info(f'Skip {name} by config')
            return True

        self._wait_purchase_cooldown_before_switch()
        enter(skip_first_screenshot=True)

        for item in items:
            self.device.screenshot()
            if not item.single_purchase and not self._item_ready_for_purchase(item):
                logger.info(f'{item.name}: not available in current viewport')
                continue
            result = self._purchase_item(item)
            self._record_purchase_result(item, result)
            if result.success:
                self._record_purchase_time()
                if not self._wait_store_ready_after_purchase():
                    return False
            elif result.quantity_source != 'target_reached':
                return False
        return True

    def _run_inheritance_store(self):
        items = self._enabled_items(self._build_inheritance_store_items())
        if not items:
            logger.info('Skip inheritance stone store by config')
            return True

        # Entering this tab resets the list to its start. Sold-out cards sort
        # after purchasable cards, so a clock in that initial viewport means
        # every purchasable item is visible. Keep the tab only in this case,
        # and do not scroll while processing its remaining items.
        # Recheck after every purchase, since cards may be reordered. A clock
        # seen only after _locate_inheritance_item swipes must never enable
        # this shortcut: that would overlook items left of the viewport.
        view_complete = False
        for index, item in enumerate(items):
            if not view_complete:
                self._wait_purchase_cooldown_before_switch()
                if index == 0:
                    self._goto_inheritance_stone_store(skip_first_screenshot=True)
                else:
                    self._reset_inheritance_store_view()

            self.device.screenshot()
            view_complete = self._inheritance_store_view_complete()
            if view_complete:
                logger.info('Store: all purchasable inheritance items visible, keep current tab')
                if not self._item_ready_for_purchase(item):
                    logger.info(f'{item.name}: not available in current viewport')
                    continue
            elif not self._locate_inheritance_item(item):
                continue

            receipt = Timer(12)
            result = self._purchase_item(item, inheritance_receipt=receipt)
            if result.success:
                self._record_purchase_time()
                if not self._wait_store_ready_after_purchase(inheritance_receipt=receipt):
                    return False
                self._record_purchase_result(item, result)
            elif result.quantity_source != 'target_reached':
                return False
        return True

    def run(self):
        self._purchase_submitted = False
        try:
            return self._run_store()
        except SessionInterrupted as error:
            error.retry_task = not self._purchase_submitted
            if self._purchase_submitted:
                # Starting over could repeat an earlier purchase even if the
                # interruption itself happened while navigating to the next tab.
                logger.warning('Store: purchase submitted before disconnect; wait for the next store reset')
                self.config.task_delay(server_update=True)
            raise

    def _run_store(self):
        logger.hr('Store', level=1)
        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        self._load_sub_store_entry_search()
        self.ui_goto(page_store)
        self._load_shared_item_search()

        if not self._run_store_page_items(
            name='free store',
            enter=self._enter_free_store,
            items=self._build_free_store_items(),
        ):
            self.config.task_delay(success=False)
            return False
        if not self._run_inheritance_store():
            self.config.task_delay(success=False)
            return False
        if not self._run_store_page_items(
            name='conquest points store',
            enter=self._enter_conquest_points_store,
            items=self._build_conquest_store_items(),
        ):
            self.config.task_delay(success=False)
            return False

        if self.purchase_stats:
            logger.hr('Store purchase summary', level=2)
            for name, quantity in sorted(self.purchase_stats.items()):
                logger.attr(name, quantity)

        self.ui_goto(page_main, skip_first_screenshot=True)
        self.config.task_delay(server_update=True)
        return True


def debug_step(config, device):
    task = CurrentStore(config, device=device)
    task._load_sub_store_entry_search()
    task.ui_goto(page_store, skip_first_screenshot=True)
    if not task._enter_free_store():
        raise SystemExit("未能进入免费商品页")
