from datetime import datetime, timedelta

import module.config.server as server
from module.base.button import ButtonWrapper, ClickButton
from module.base.timer import Timer
from module.exception import RequestHumanTakeover
from module.logger import logger
from module.ocr.ocr import Digit, DigitCounter, Duration
from tasks.base.assets.assets_base_page import BACK
from tasks.base.assets.assets_base_popup import (
    AD_BUFF_X_CLOSE,
    POPUP_CONFIRM,
    TOUCH_TO_CLOSE,
)
from tasks.base.page import Page
from tasks.base.resource_bar import (
    RESOURCE_KIND_INT,
    OcrResourceBar,
    ResourceBarSpec,
    ResourceBarValue,
    parse_resource_bar_text,
)
from tasks.base.resource_scheduling import ResourceCoordinator
from tasks.dungeon.assets.assets_dungeon_repeat_battle import (
    OCR_REPEAT_COMBAT_TIMES,
    PRIORITIZE_OWNED_STAMINA_OFF,
    PRIORITIZE_OWNED_STAMINA_ON,
    REPEAT_COMBAT_TIMES_MAX,
    REPEAT_COMBAT_TIMES_MINIMUM,
    REPEAT_COMBAT_TIMES_MINUS,
    REPEAT_COMBAT_TIMES_PLUS,
)
from tasks.dungeon.assets.assets_dungeon_repeat_common import (
    OCR_REMAINING_TIME,
    REPEAT_COMBAT_CHECK,
    REPEAT_COMBAT_MENU,
    REPEAT_COMBAT_MENU_CHECK,
    REPEAT_COMBAT_OVER,
    REPEAT_COMBAT_UNAVAILABLE,
    REPEAT_START,
    TAB_AUTO_BATTLE_SETTINGS,
    TAB_AUTO_BATTLE_SETTINGS_CHECK,
    TAB_AUTO_GEAR_SORT_SETTINGS,
    TAB_AUTO_GEAR_SORT_SETTINGS_CHECK,
)
from tasks.dungeon.assets.assets_dungeon_repeat_gear import (
    EQUIPMENT_SCORE_SLIDER,
    EXCLUDE_OTHERWORLD_LEGENDARY_OFF,
    EXCLUDE_OTHERWORLD_LEGENDARY_ON,
    FLAT_MAIN_STAT_EXCEPT_SPEED_OFF,
    FLAT_MAIN_STAT_EXCEPT_SPEED_ON,
    GEAR_EXTRACT_SELECTED,
    GEAR_EXTRACT_UNSELECTED,
    GEAR_SELL_SELECTED,
    GEAR_SELL_UNSELECTED,
    HERO_SPEED_FILTER_OFF,
    HERO_SPEED_FILTER_ON,
    HERO_SPEED_SLIDER,
    LEGENDARY_SPEED_FILTER_OFF,
    LEGENDARY_SPEED_FILTER_ON,
    LEGENDARY_SPEED_SLIDER,
    OCR_EQUIPMENT_SCORE,
    OCR_HERO_SPEED,
    OCR_LEGENDARY_SPEED,
)
from tasks.dungeon.assets.assets_dungeon_repeat_resource import (
    LEIF_ICON,
    OCR_STAMINA_BAR,
    SPECTRAL_CORE_ICON,
    STAMINA_ICON,
)
from tasks.dungeon.assets.assets_dungeon_repeat_settlement import (
    SETTLEMENT_CLOSE,
    SETTLEMENT_INTERRUPT,
    SETTLEMENT_PROCESSING,
    SETTLEMENT_SETTLE,
    SETTLEMENT_WINDOW_CHECK,
)
from tasks.dungeon.burnout import SERVER_REPEAT_LEIF_STAMINA
from tasks.dungeon.repeat_progress import read_repeat_combat_progress
from tasks.knights.world_boss_resources import world_boss_stamina_reserve

SERVER_REPEAT_RESOURCE_SPECS = {
    "stamina": ResourceBarSpec(key="stamina", kind=RESOURCE_KIND_INT),
    "spectral_core": ResourceBarSpec(key="spectral_core", kind=RESOURCE_KIND_INT),
    "leif": ResourceBarSpec(key="leif", kind=RESOURCE_KIND_INT),
}
SERVER_REPEAT_RESOURCE_ICONS = {
    "stamina": STAMINA_ICON,
    "spectral_core": SPECTRAL_CORE_ICON,
    "leif": LEIF_ICON,
}

# The prepare page can expose a repeat button that is visibly unavailable
# (for example, no recorded clear or no pet). Resource inspection must report
# that state to the caller so a fast-combat run can finish without converting a
# normal eligibility condition into an immediate human takeover.
REPEAT_RESOURCE_SNAPSHOT_UNAVAILABLE = "__repeat_combat_unavailable__"


def calculate_server_repeat_leif_count(stamina: int, maximum: int = 50) -> int:
    """Convert owned stamina into whole server-repeat Leif units."""
    return min(max(int(stamina), 0) // SERVER_REPEAT_LEIF_STAMINA, maximum)


def calculate_server_repeat_stamina_budget(
    stamina: int,
    leif_count: int,
    prioritize_stamina: bool,
) -> tuple[int, int]:
    """Split current stamina between server repeat and fast combat."""
    stamina = max(int(stamina), 0)
    if not prioritize_stamina:
        return 0, stamina
    reserved = min(stamina, max(int(leif_count), 0) * SERVER_REPEAT_LEIF_STAMINA)
    return reserved, stamina - reserved


def plan_server_repeat_counter_action(
    current: int,
    target: int,
    maximum: int,
    step: int = 1,
) -> str:
    """Choose the counter route requiring the fewest clicks."""
    costs = {
        "adjust": abs(target - current) // step,
        "minimum": 1 + (target - step) // step,
        "maximum": 1 + (maximum - target) // step,
    }
    return min(costs, key=costs.get)


class RepeatCombatDigit(Digit):
    def after_process(self, result):
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1").replace("|", "1")
        result = result.replace(" ", "").replace(",", "").replace("，", "")
        return super().after_process(result)


class RepeatCombatCounter(DigitCounter):
    def after_process(self, result):
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1").replace("|", "1")
        result = result.replace(" ", "")
        return super().after_process(result)


class CombatRepeatMixin:
    REPEAT_MENU_TIMEOUT_SECONDS = 30
    REPEAT_SETTING_COLOR_THRESHOLD = 12
    REPEAT_AVAILABILITY_COLOR_THRESHOLD = 8
    REPEAT_SLIDER_MAX_PASSES = 2
    REPEAT_FINISH_BUFFER_MINUTES = 1

    # The slider assets are deliberately cropped to the narrow safe tracks.
    # Their left edges must never be expanded: even a slightly farther-left
    # click toggles the Heroic/Epic filter instead of moving the slider. These
    # small insets locate the endpoint-dot centers inside those exact crops;
    # they are not generic padding and must follow future asset range changes.
    REPEAT_SLIDER_GEOMETRY = {
        "equipment_score": (EQUIPMENT_SCORE_SLIDER, 4, 4, 6),
        "hero_speed": (HERO_SPEED_SLIDER, 5, 6, 3),
        "legendary_speed": (LEGENDARY_SPEED_SLIDER, 5, 4, 4),
    }

    def _uses_server_repeat_combat(self) -> bool:
        return server.lang in ("cn", "global_cn")

    def _repeat_leif_step(self) -> int:
        if self._dungeon_domain() == "Hunt" and self._combat_grade() == "Dimensional":
            return 2
        return 1

    def _repeat_combat_leif_count(self) -> int:
        value = getattr(self.config, "Combat_RepeatCombatLeifCount", 1)
        count = self._sanitize_combat_count(
            value,
            default=1,
            max_value=50,
            name="RepeatCombatLeifCount",
        )
        step = self._repeat_leif_step()
        # The configured value is a Leif budget, not a count of button clicks.
        # Dimensional Hunt starts at two and each +/-1 click changes it by two.
        # Honor the agreed minimum of two, but round larger odd budgets down
        # so a partial run never adds an unrequested pair of Leifs.
        return max(count, step) // step * step

    def _repeat_prioritize_stamina(self) -> bool:
        if self._uses_server_repeat_combat() and self._combat_burnout_enabled() and self._repeat_leif_step() == 1:
            return True
        return bool(getattr(self.config, "Combat_RepeatCombatPrioritizeStamina", True))

    def _repeat_owned_resource_label(self) -> str:
        if self._dungeon_domain() == "Hunt" and self._combat_grade() == "Dimensional":
            return "owned spectral core"
        return "owned stamina"

    def _server_repeat_target_leif_count(self, stamina: int | None) -> int:
        if self._combat_burnout_enabled() and self._repeat_leif_step() == 1 and stamina is not None:
            return calculate_server_repeat_leif_count(stamina)
        if (self._repeat_leif_step() == 1 and self._repeat_prioritize_stamina()
                and world_boss_stamina_reserve(self.config) and stamina is not None):
            return min(self._repeat_combat_leif_count(), calculate_server_repeat_leif_count(stamina))
        return self._repeat_combat_leif_count()

    def _server_repeat_stamina_budget(
        self,
        stamina: int,
        leif_count: int,
        prioritize_stamina: bool,
    ) -> tuple[int, int]:
        # Dimensional batches consume spectral cores / Leifs. Their Leif
        # count must never reserve ordinary stamina using the 80-point rate.
        if self._repeat_leif_step() == 2:
            return 0, max(int(stamina), 0)
        return calculate_server_repeat_stamina_budget(
            stamina,
            leif_count,
            prioritize_stamina,
        )

    def _repeat_gear_mode(self) -> str:
        value = str(getattr(self.config, "Combat_RepeatCombatGearMode", "Extract"))
        if value not in ("Sell", "Extract"):
            logger.warning(
                f"Combat: invalid RepeatCombatGearMode={value}, fallback to Extract"
            )
            return "Extract"
        return value

    def _repeat_equipment_score(self) -> int:
        return self._repeat_setting_int("RepeatCombatEquipmentScore", 28)

    def _repeat_hero_speed(self) -> int:
        return self._repeat_setting_int("RepeatCombatHeroSpeed", 4)

    def _repeat_legendary_speed(self) -> int:
        return self._repeat_setting_int("RepeatCombatLegendarySpeed", 4)

    def _repeat_setting_int(self, name: str, default: int) -> int:
        value = getattr(self.config, f"Combat_{name}", default)
        try:
            return int(value)
        except (TypeError, ValueError):
            logger.warning(f"Combat: invalid {name}={value}, fallback to {default}")
            return default

    def _is_prepare_page(self) -> bool:
        return self.match_template_luma(
            REPEAT_COMBAT_MENU,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        ) or self.match_template_luma(
            REPEAT_COMBAT_UNAVAILABLE,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _is_repeat_combat_unavailable(self) -> bool:
        if not self._uses_server_repeat_combat():
            return False
        return self.match_color(
            REPEAT_COMBAT_UNAVAILABLE,
            threshold=self.REPEAT_AVAILABILITY_COLOR_THRESHOLD,
        )

    def _raise_if_repeat_combat_unavailable(self) -> None:
        if not self._is_repeat_combat_unavailable():
            return
        message = (
            "Combat: server repeat combat unavailable. "
            "Complete this stage manually at least once before enabling repeat combat."
        )
        logger.critical(message)
        raise RequestHumanTakeover(message)

    def _is_repeat_menu_open(self) -> bool:
        return self.match_template_luma(
            REPEAT_COMBAT_MENU_CHECK,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _is_repeat_battle_tab(self) -> bool:
        return self.match_template_luma(
            TAB_AUTO_BATTLE_SETTINGS_CHECK,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _is_repeat_gear_tab(self) -> bool:
        return self.match_template_luma(
            TAB_AUTO_GEAR_SORT_SETTINGS_CHECK,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _ensure_repeat_toggle(
        self,
        enabled: bool,
        on_button: ButtonWrapper,
        off_button: ButtonWrapper,
        label: str,
    ) -> bool:
        expected = on_button if enabled else off_button
        opposite = off_button if enabled else on_button
        if self.match_color(expected, threshold=self.REPEAT_SETTING_COLOR_THRESHOLD):
            return True
        if self.match_color(opposite, threshold=self.REPEAT_SETTING_COLOR_THRESHOLD):
            if self.interval_is_reached(opposite, interval=1):
                logger.info(f"Combat: set {label}={enabled}")
                self.device.click(opposite)
                self.interval_reset(opposite, interval=1)
            return False
        return False

    def _ensure_repeat_gear_mode(self) -> bool:
        mode = self._repeat_gear_mode()
        if mode == "Sell":
            selected, unselected = GEAR_SELL_SELECTED, GEAR_SELL_UNSELECTED
        else:
            selected, unselected = GEAR_EXTRACT_SELECTED, GEAR_EXTRACT_UNSELECTED

        if self.match_color(selected, threshold=self.REPEAT_SETTING_COLOR_THRESHOLD):
            return True
        if self.match_color(unselected, threshold=self.REPEAT_SETTING_COLOR_THRESHOLD):
            if self.interval_is_reached(unselected, interval=1):
                logger.info(f"Combat: set repeat gear mode={mode}")
                self.device.click(unselected)
                self.interval_reset(unselected, interval=1)
            return False
        return False

    @classmethod
    def _repeat_slider_points(cls, key: str) -> list[ClickButton]:
        slider, left_inset, right_inset, count = cls.REPEAT_SLIDER_GEOMETRY[key]
        x1, y1, x2, y2 = slider.area
        start = x1 + left_inset
        end = x2 - right_inset
        center_y = (y1 + y2) // 2
        points = []
        for index in range(count):
            divisor = count - 1
            x = start + ((end - start) * index + divisor // 2) // divisor
            points.append(
                ClickButton(
                    # Keep the randomized click fully inside the endpoint dot.
                    # A wider box can spill into the adjacent filter toggle.
                    area=(x - 2, center_y - 2, x + 3, center_y + 3),
                    name=f"REPEAT_{key.upper()}_{index}",
                )
            )
        return points

    def _ensure_repeat_slider(
        self,
        key: str,
        target: int,
        ocr_button: ButtonWrapper,
        scan_state: dict[str, int],
    ) -> bool:
        settle = getattr(self, "_repeat_slider_settle", None)
        if settle is not None and not settle.reached():
            return False

        value = RepeatCombatDigit(
            ocr_button,
            lang=self._ocr_lang(),
            name=f"RepeatCombat.{key}",
        ).ocr_single_line(self.device.image)
        if value == target:
            logger.attr(f"RepeatCombat.{key}.Ready", value)
            scan_state.pop(key, None)
            return True

        points = self._repeat_slider_points(key)
        attempt = scan_state.get(key, 0)
        maximum_attempts = len(points) * self.REPEAT_SLIDER_MAX_PASSES
        if attempt >= maximum_attempts:
            message = f"Combat: repeat {key} slider has no selectable value {target}"
            logger.critical(message)
            raise RequestHumanTakeover(message)

        point = points[attempt % len(points)]
        if self.interval_is_reached(point, interval=0.6):
            logger.info(
                f"Combat: scan repeat {key} slider "
                f"({attempt % len(points) + 1}/{len(points)}), target={target}"
            )
            self.device.click(point)
            self.interval_reset(point, interval=0.6)
            scan_state[key] = attempt + 1
            self._repeat_slider_settle = Timer(0.6, count=2).start()
        return False

    def _ocr_repeat_leif_counter(self) -> tuple[int, int]:
        current, _, total = RepeatCombatCounter(
            OCR_REPEAT_COMBAT_TIMES,
            lang=self._ocr_lang(),
            name="RepeatCombatLeifCount",
        ).ocr_single_line(self.device.image)
        logger.attr("RepeatCombatLeifCurrent", current)
        logger.attr("RepeatCombatLeifMaximum", total)
        return current, total

    def _ensure_repeat_leif_count(self, requested: int) -> bool:
        current, maximum = self._ocr_repeat_leif_counter()
        step = self._repeat_leif_step()
        if not step <= current <= maximum <= 50 or current % step:
            return False

        # Clamp in Leif units, then remove an incomplete run at the upper
        # boundary. Never accept an odd Dimensional OCR value or translate a
        # two-Leif difference into two clicks: that would overshoot the budget.
        maximum = maximum // step * step
        target = min(max(requested, step), maximum) // step * step
        if current == target:
            logger.attr("RepeatCombatLeifTarget", target)
            self._repeat_combat_prepared_leif_count = target
            return True

        # MINIMUM/MAX are not just endpoint buttons. They are shortcuts into a
        # nearer part of the counter when the current value is far away from
        # the target. Re-evaluating after every screenshot keeps this retryable
        # when a shortcut click is dropped by the emulator.
        action = plan_server_repeat_counter_action(current, target, maximum, step)
        if action == "minimum":
            if self.appear_then_click(REPEAT_COMBAT_TIMES_MINIMUM, interval=1):
                logger.info(
                    f"Combat: use minimum shortcut for repeat leif count {current}->{target}"
                )
            return False
        if action == "maximum":
            if self.appear_then_click(REPEAT_COMBAT_TIMES_MAX, interval=1):
                logger.info(
                    f"Combat: use maximum shortcut for repeat leif count {current}->{target}"
                )
            return False

        diff = target - current
        button = REPEAT_COMBAT_TIMES_PLUS if diff > 0 else REPEAT_COMBAT_TIMES_MINUS
        if self.appear(button) and self.interval_is_reached(button, interval=0.8):
            logger.info(f"Combat: adjust repeat leif count {current}->{target}")
            self.device.multi_click(button, n=abs(diff) // step, interval=(0.2, 0.3))
            self.interval_reset(button, interval=0.8)
        return False

    def _ocr_repeat_remaining_duration(self) -> timedelta:
        duration = Duration(
            OCR_REMAINING_TIME,
            lang=self._ocr_lang(),
            name="RepeatCombatRemainingTime",
        ).ocr_single_line(self.device.image)
        logger.attr("RepeatCombatRemainingSeconds", int(duration.total_seconds()))
        return duration

    def _match_repeat_resource_icon(self, key: str) -> tuple[int, int] | None:
        icon = SERVER_REPEAT_RESOURCE_ICONS[key]
        icon.load_search(OCR_STAMINA_BAR.area)
        # These are intentionally tiny, unique glyphs. A 0.75 threshold keeps
        # matching stable across the bright and dim menu variants while the
        # strict left-to-right layout check below prevents slot confusion.
        if not icon.match_template(self.device.image, similarity=0.75):
            return None
        return tuple(int(value) for value in icon.button_offset)

    def _ocr_server_repeat_resources(self) -> dict[str, ResourceBarValue] | None:
        offsets = {
            key: self._match_repeat_resource_icon(key)
            for key in ("stamina", "spectral_core", "leif")
        }
        primary = [
            key for key in ("stamina", "spectral_core") if offsets[key] is not None
        ]
        icon_log = [
            f"{key}={offsets[key] if offsets[key] is not None else 'miss'}"
            for key in offsets
        ]
        if len(primary) != 1 or offsets["leif"] is None:
            logger.attr("RepeatCombatResourceIcons", icon_log)
            return None

        layout = (primary[0], "leif")
        parsed = {}
        raw_texts = []
        for index, key in enumerate(layout):
            icon = SERVER_REPEAT_RESOURCE_ICONS[key]
            offset = offsets[key]
            assert offset is not None
            icon_area = tuple(
                value + delta for value, delta in zip(icon.area, (*offset, *offset))
            )
            left = max(OCR_STAMINA_BAR.area[0], icon_area[2] - 2)
            if index + 1 < len(layout):
                next_key = layout[index + 1]
                next_icon = SERVER_REPEAT_RESOURCE_ICONS[next_key]
                next_offset = offsets[next_key]
                assert next_offset is not None
                next_area = tuple(
                    value + delta
                    for value, delta in zip(
                        next_icon.area, (*next_offset, *next_offset)
                    )
                )
                right = next_area[0] - 6
            else:
                right = OCR_STAMINA_BAR.area[2]

            if right <= left:
                logger.attr("RepeatCombatResourceIcons", icon_log)
                return None

            crop = self.image_crop(
                (left, OCR_STAMINA_BAR.area[1], right, OCR_STAMINA_BAR.area[3]),
                copy=False,
            )
            text = OcrResourceBar(
                OCR_STAMINA_BAR,
                lang=self._ocr_lang(),
                name=f"RepeatCombatResource.{key}",
            ).ocr_single_line(crop, direct_ocr=True)
            raw_texts.append(f"{key}={text}")
            value = parse_resource_bar_text(text, SERVER_REPEAT_RESOURCE_SPECS[key])
            if value is None:
                logger.attr("RepeatCombatResourceIcons", icon_log)
                logger.attr("RepeatCombatResourceTexts", raw_texts)
                return None
            parsed[key] = value

        logger.attr("RepeatCombatResourceIcons", icon_log)
        logger.attr("RepeatCombatResourceTexts", raw_texts)
        return parsed

    def _update_prepare_resource_snapshot(self, skip_first_screenshot=True):
        logger.hr("Combat Prepare Resources", level=2)
        timeout = Timer(self.COMBAT_PREPARE_TIMEOUT_SECONDS, count=90).start()

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Combat: server repeat resource snapshot timeout")
                return None

            if self._is_prepare_page():
                if self._is_repeat_combat_unavailable():
                    logger.info(
                        "Combat: server repeat combat is locked for this stage; "
                        "skip repeat setup for the current run"
                    )
                    return {REPEAT_RESOURCE_SNAPSHOT_UNAVAILABLE: True}
                if self.appear_then_click(REPEAT_COMBAT_MENU, interval=1):
                    logger.info("Combat: open server repeat menu for resource snapshot")
                    timeout.reset()
                    continue

            if self._is_repeat_menu_open():
                parsed = self._ocr_server_repeat_resources()
                if parsed is not None:
                    self.write_resource_bar_status(parsed, source="server_repeat")
                    # Resource OCR and repeat settings share this window. Keep
                    # it open so the next state loop can continue directly on
                    # the battle-settings tab instead of closing and reopening
                    # the exact same overlay.
                    return parsed

            if self._handle_repeat_count_overlay_additional():
                timeout.reset()
                continue

    def _prepare_repeat_combat(
        self,
        skip_first_screenshot=True,
        use_max=False,
        clamp_to_counter=False,
        affordable_count: int | None = None,
        completed_count: int = 0,
        leif_count: int | None = None,
        prioritize_stamina: bool | None = None,
    ) -> bool:
        """Configure resources, read duration, then leave gear settings ready.

        Pages:
            in: prepare page or either server-repeat settings tab.
            out: gear settings tab with all requested options confirmed.
        """
        logger.hr("Combat Prepare Server Repeat", level=2)
        timeout = Timer(self.REPEAT_MENU_TIMEOUT_SECONDS, count=120).start()
        duration_retry = Timer(3, count=8).clear()
        stage = "open"
        slider_scan: dict[str, int] = {}
        self._repeat_combat_estimated_duration = timedelta()
        self._repeat_combat_prepared_leif_count = 0
        requested_leif_count = (
            self._repeat_combat_leif_count() if leif_count is None else leif_count
        )

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning(
                    f"Combat: configure server repeat timeout at stage={stage}"
                )
                return False

            if self._is_prepare_page():
                self._raise_if_repeat_combat_unavailable()
                if self.appear_then_click(REPEAT_COMBAT_MENU, interval=1):
                    logger.info("Combat: open server repeat settings")
                    timeout.reset()
                    continue

            if not self._is_repeat_menu_open():
                if self._handle_repeat_count_overlay_additional():
                    timeout.reset()
                continue

            if self._handle_repeat_count_overlay_additional():
                timeout.reset()
                continue

            if stage == "open":
                stage = "battle_tab"

            if stage == "battle_tab":
                if self._is_repeat_battle_tab():
                    stage = "stamina"
                    continue
                if self.appear_then_click(TAB_AUTO_BATTLE_SETTINGS, interval=1):
                    timeout.reset()
                    continue

            if stage == "stamina":
                if self._ensure_repeat_toggle(
                    self._repeat_prioritize_stamina() if prioritize_stamina is None else prioritize_stamina,
                    PRIORITIZE_OWNED_STAMINA_ON,
                    PRIORITIZE_OWNED_STAMINA_OFF,
                    f"prioritize {self._repeat_owned_resource_label()}",
                ):
                    stage = "leif"
                continue

            if stage == "leif":
                if self._ensure_repeat_leif_count(requested_leif_count):
                    # The duration belongs to the confirmed resource settings
                    # on this tab. Read it before leaving: the same start
                    # control is available on the gear tab, so returning here
                    # after gear configuration only adds a redundant click.
                    duration_retry.reset()
                    stage = "duration"
                continue

            if stage == "duration":
                duration = self._ocr_repeat_remaining_duration()
                if duration.total_seconds() > 0:
                    self._repeat_combat_estimated_duration = duration
                    logger.info(f"Combat: server repeat estimated duration={duration}")
                    stage = "gear_tab"
                elif duration_retry.reached():
                    logger.warning(
                        "Combat: repeat remaining time OCR failed, use short polling"
                    )
                    stage = "gear_tab"
                else:
                    continue

            if stage == "gear_tab":
                if self._is_repeat_gear_tab():
                    stage = "gear_mode"
                    continue
                if self.appear_then_click(TAB_AUTO_GEAR_SORT_SETTINGS, interval=1):
                    timeout.reset()
                    continue

            if stage == "gear_mode":
                if self._ensure_repeat_gear_mode():
                    stage = "equipment_score"
                continue

            if stage == "equipment_score":
                if self._ensure_repeat_slider(
                    "equipment_score",
                    self._repeat_equipment_score(),
                    OCR_EQUIPMENT_SCORE,
                    slider_scan,
                ):
                    stage = "hero_filter"
                continue

            if stage == "hero_filter":
                enabled = bool(
                    getattr(self.config, "Combat_RepeatCombatHeroSpeedFilter", True)
                )
                if self._ensure_repeat_toggle(
                    enabled,
                    HERO_SPEED_FILTER_ON,
                    HERO_SPEED_FILTER_OFF,
                    "hero speed filter",
                ):
                    stage = "hero_speed" if enabled else "legendary_filter"
                continue

            if stage == "hero_speed":
                if self._ensure_repeat_slider(
                    "hero_speed",
                    self._repeat_hero_speed(),
                    OCR_HERO_SPEED,
                    slider_scan,
                ):
                    stage = "legendary_filter"
                continue

            if stage == "legendary_filter":
                enabled = bool(
                    getattr(
                        self.config, "Combat_RepeatCombatLegendarySpeedFilter", True
                    )
                )
                if self._ensure_repeat_toggle(
                    enabled,
                    LEGENDARY_SPEED_FILTER_ON,
                    LEGENDARY_SPEED_FILTER_OFF,
                    "legendary speed filter",
                ):
                    stage = "legendary_speed" if enabled else "flat_main_stat"
                continue

            if stage == "legendary_speed":
                if self._ensure_repeat_slider(
                    "legendary_speed",
                    self._repeat_legendary_speed(),
                    OCR_LEGENDARY_SPEED,
                    slider_scan,
                ):
                    stage = "flat_main_stat"
                continue

            if stage == "flat_main_stat":
                enabled = bool(
                    getattr(
                        self.config, "Combat_RepeatCombatFlatMainStatExceptSpeed", True
                    )
                )
                if self._ensure_repeat_toggle(
                    enabled,
                    FLAT_MAIN_STAT_EXCEPT_SPEED_ON,
                    FLAT_MAIN_STAT_EXCEPT_SPEED_OFF,
                    "flat main stat except speed",
                ):
                    stage = "otherworld_legendary"
                continue

            if stage == "otherworld_legendary":
                enabled = bool(
                    getattr(
                        self.config,
                        "Combat_RepeatCombatExcludeOtherworldLegendary",
                        False,
                    )
                )
                if self._ensure_repeat_toggle(
                    enabled,
                    EXCLUDE_OTHERWORLD_LEGENDARY_ON,
                    EXCLUDE_OTHERWORLD_LEGENDARY_OFF,
                    "exclude otherworld legendary",
                ):
                    return True
                continue

    def _run_repeat_combat(self, skip_first_screenshot=True) -> bool:
        logger.info("Combat: start server repeat combat")
        timeout = Timer(self.COMBAT_RUN_TIMEOUT_SECONDS, count=240).start()
        start_clicked = False

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Combat: start server repeat combat timeout")
                return False

            self._raise_if_package_full()

            if start_clicked and self._has_repeat_combat_check():
                duration = getattr(
                    self, "_repeat_combat_estimated_duration", timedelta()
                )
                if duration.total_seconds() > 0:
                    self._repeat_combat_expected_finish_at = (
                        datetime.now()
                        + duration
                        + timedelta(minutes=self.REPEAT_FINISH_BUFFER_MINUTES)
                    )
                else:
                    self._repeat_combat_expected_finish_at = None
                logger.info("Combat: server repeat combat accepted")
                return True

            if self._is_repeat_menu_open():
                if self.appear(
                    REPEAT_START, interval=self.COMBAT_START_INTERVAL_SECONDS
                ):
                    # Preparation is read-only with respect to currencies.
                    # Only this potentially consuming action invalidates the
                    # snapshot, before dispatch so interrupted runs stay safe.
                    ResourceCoordinator(self.config).invalidate("stamina", "leif")
                    self.device.click(REPEAT_START)
                    logger.info("Combat: request server repeat combat")
                    start_clicked = True
                    timeout.reset()
                    continue

            if self.appear(POPUP_CONFIRM, interval=1):
                # A resumed invocation may begin at the confirmation dialog
                # without seeing its original start click in this process.
                ResourceCoordinator(self.config).invalidate("stamina", "leif")
                self.device.click(POPUP_CONFIRM)
                logger.info("Combat: confirm server repeat combat")
                start_clicked = True
                timeout.reset()
                continue

            if self.handle_ui_recovery():
                timeout.reset()
                continue

    def _is_repeat_result_window(self) -> bool:
        return self.match_template_luma(
            SETTLEMENT_WINDOW_CHECK,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _is_repeat_combat_running_window(self) -> bool:
        # The running detail and completed result share the same window title.
        # Only the Interrupt control proves this is still an active run; it is
        # a state marker here and must never be clicked to dismiss the window.
        return (
            self._uses_server_repeat_combat()
            and self._is_repeat_result_window()
            and self.match_template_luma(
                SETTLEMENT_INTERRUPT,
                similarity=self.COMBAT_CHECK_SIMILARITY,
            )
        )

    def _is_repeat_combat_over(self) -> bool:
        return self.match_template_luma(
            REPEAT_COMBAT_OVER,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _has_repeat_combat_check(self) -> bool:
        return self.match_template_luma(
            REPEAT_COMBAT_CHECK,
            similarity=self.COMBAT_CHECK_SIMILARITY,
        )

    def _repeat_combat_return_page(self):
        """Recognize a page that can open the background-repeat overlay.

        Callers must check result/reward overlays first: a page's own marker
        can remain visible behind them. Use the same explicit page capability
        as startup precheck, including the shop, instead of assuming that
        closing settlement always returns to main. Re-read the current image;
        ui_current may refer to a page visited by an earlier task.
        """
        for page in Page.iter_pages():
            if page.background_repeat_check and self.ui_page_appear(page, interval=0):
                return page
        return None

    def _refresh_repeat_combat_progress(self) -> bool:
        progress = read_repeat_combat_progress(self.device.image, self._ocr_lang())
        if progress is None:
            return False

        session = dict(self._combat_runtime_session())
        now = datetime.now()
        session["progress"] = {
            "completed": progress.completed,
            "total": progress.total,
            "elapsed_seconds": int(progress.elapsed.total_seconds()),
            "observed_at": now.isoformat(timespec="seconds"),
        }
        remaining = progress.estimated_remaining
        if remaining is not None:
            target = now + remaining + timedelta(minutes=self.REPEAT_FINISH_BUFFER_MINUTES)
            session["expected_finish_at"] = target.isoformat(timespec="seconds")
            logger.attr("RepeatCombatEstimatedRemaining", remaining)
            logger.attr("CombatRepeatExpectedFinishAt", target)
        else:
            session.pop("expected_finish_at", None)
            logger.info("Combat: repeat progress has no timing sample, use short polling")
        # Preserve ownership, urgent-task continuation and active status.
        # Neither a full counter nor a zero time may settle or clear a run.
        self._combat_runtime_set(session)
        return True

    def _repeat_combat_future_finish(self) -> datetime | None:
        raw = self._combat_runtime_session().get("expected_finish_at")
        if isinstance(raw, str):
            try:
                target = datetime.fromisoformat(raw)
            except ValueError:
                return None
            if target.tzinfo is None and target > datetime.now():
                return target
        return None

    def _watch_repeat_combat(self, skip_first_screenshot=True) -> str:
        """Settle a background run and confirm its underlying page is usable.

        Pages:
            in: A background-repeat toolbar page, or its settlement overlay.
            out: A recognized toolbar page after settlement, or an unfinished
                state when returning running/lost for the caller to handle.
        """
        logger.info("Combat: watch server repeat combat")
        timeout = Timer(self.COMBAT_WATCH_TIMEOUT_SECONDS, count=60).start()
        stage = "watch"
        processing_seen = False
        progress_read = False
        progress_retry = Timer(3, count=8).clear()
        finish_confirm = Timer(0.4, count=2).clear()
        missing_check_confirm = Timer(
            self.COMBAT_MISSING_CHECK_CONFIRM_SECONDS, count=2
        ).clear()

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning(
                    "Combat: server repeat watch timeout, keep session active"
                )
                return "running"

            if self._handle_dungeon_network_error(interval=1):
                # Keep the active session and original deadline. The first
                # clear frame can show settlement, the battle, or the title.
                finish_confirm.clear()
                missing_check_confirm.clear()
                continue

            # The same window title is used while running and after finishing.
            # Handle the positive Interrupt marker before any settlement click;
            # never press Interrupt and never infer completion from OCR alone.
            if self._is_repeat_combat_running_window():
                if stage != "running_detail":
                    stage = "running_detail"
                    progress_read = False
                    progress_retry.reset()
                    timeout.reset()
                finish_confirm.clear()
                missing_check_confirm.clear()
                if not progress_read:
                    progress_read = self._refresh_repeat_combat_progress()
                    if not progress_read and not progress_retry.reached():
                        continue
                    if not progress_read:
                        logger.warning("Combat: repeat progress OCR failed, keep existing schedule")
                        progress_read = True
                # This generic X is valid here only after the active-run
                # window is positively identified. Do not use it for rewards.
                if self.appear_then_click(AD_BUFF_X_CLOSE, interval=1):
                    logger.info("Combat: close running repeat detail")
                continue

            # The full 结算中 label also matches the shorter 结算 template,
            # even through the loading overlay. It owns the frame, including
            # when resuming a detail or waiting for the result to close. Once
            # accepted, this session must not resubmit on stale frames, nor
            # can repeated processing frames extend the watch indefinitely.
            if self.appear(SETTLEMENT_PROCESSING):
                if not processing_seen:
                    processing_seen = True
                    timeout.reset()
                stage = "settlement"
                finish_confirm.clear()
                continue

            if stage == "running_detail":
                if self._is_repeat_result_window() or self._is_repeat_combat_over():
                    stage = "settlement"
                    continue
                if (
                    self._has_repeat_combat_check()
                    and self._repeat_combat_return_page() is not None
                ):
                    return "running"
                continue

            if stage in ("watch", "open_detail"):
                if self.appear_then_click(REPEAT_COMBAT_OVER, interval=1):
                    logger.info("Combat: server repeat complete, open settlement")
                    stage = "settlement"
                    timeout.reset()
                    continue
                if self._is_repeat_result_window():
                    stage = "settlement"
                    timeout.reset()
                    continue
                if self._is_repeat_combat_running():
                    missing_check_confirm.clear()
                    if stage == "watch" and self._repeat_combat_future_finish() is not None:
                        logger.info("Combat: server repeat combat still running")
                        return "running"
                    # Adopted sessions have no menu duration; expired estimates
                    # also need a fresh sample. Keep screenshotting until the
                    # detail opens, including when a click is dropped.
                    if self.appear_then_click(REPEAT_COMBAT_CHECK, interval=1):
                        logger.info("Combat: open running repeat detail for progress")
                        stage = "open_detail"
                    continue
                if self.appear(TOUCH_TO_CLOSE):
                    missing_check_confirm.clear()
                    if self.appear_then_click(TOUCH_TO_CLOSE, interval=1):
                        timeout.reset()
                    continue
                # Opening the detail can temporarily hide both the toolbar
                # marker and the window title. A visible underlying page is
                # not evidence that this known active session disappeared.
                if stage == "open_detail":
                    continue
                if self._repeat_combat_return_page() is not None:
                    if not missing_check_confirm.started():
                        missing_check_confirm.start()
                    elif missing_check_confirm.reached():
                        logger.warning("Combat: server repeat marker disappeared")
                        return "lost"
                else:
                    missing_check_confirm.clear()
                if self._handle_dungeon_additional():
                    timeout.reset()
                    continue

            if stage == "settlement":
                # Only the enabled button may be retried before acceptance.
                if not processing_seen and self.match_template_color(SETTLEMENT_SETTLE, interval=1):
                    self.device.click(SETTLEMENT_SETTLE)
                    logger.info("Combat: settle server repeat rewards")
                    timeout.reset()
                    continue
                if self.appear_then_click(TOUCH_TO_CLOSE, interval=1):
                    logger.info("Combat: close server repeat settlement summary")
                    timeout.reset()
                    continue
                if self.appear_then_click(SETTLEMENT_CLOSE, interval=1):
                    logger.info("Combat: close server repeat settlement")
                    stage = "finish"
                    timeout.reset()
                    continue
                if self.appear_then_click(REPEAT_COMBAT_OVER, interval=1):
                    timeout.reset()
                    continue
                # Keep the settlement state scoped to the known result
                # controls and TOUCH_TO_CLOSE; generic popup handling may
                # incorrectly click an advertisement close asset here.

            if stage == "finish":
                # Recognition must remain active during a click cooldown.
                # The shop marker can still match behind a reward popup; a
                # throttled close click is not evidence that it disappeared.
                # Any visible overlay also invalidates earlier clean frames.
                if self.appear(TOUCH_TO_CLOSE):
                    finish_confirm.clear()
                    if self.appear_then_click(TOUCH_TO_CLOSE, interval=1):
                        logger.info("Combat: close server repeat settlement summary")
                        timeout.reset()
                    continue
                if self.appear(SETTLEMENT_SETTLE):
                    finish_confirm.clear()
                    stage = "settlement"
                    continue
                if self._is_repeat_result_window() or self.appear(SETTLEMENT_CLOSE):
                    finish_confirm.clear()
                    if self.appear_then_click(SETTLEMENT_CLOSE, interval=1):
                        timeout.reset()
                    continue
                if self._is_repeat_combat_over():
                    finish_confirm.clear()
                    stage = "settlement"
                    continue
                if self._is_repeat_combat_running():
                    return "running"
                return_page = self._repeat_combat_return_page()
                if return_page is not None:
                    if not finish_confirm.started():
                        finish_confirm.start()
                    elif finish_confirm.reached():
                        logger.info(f"Combat: server repeat settlement finished on {return_page}")
                        return "finished"
                    continue
                else:
                    finish_confirm.clear()
                if self._is_in_dungeon_context() and self.appear_then_click(
                    BACK, interval=1
                ):
                    timeout.reset()
                    continue

    def _combat_runtime_build(self) -> dict:
        session = super()._combat_runtime_build()
        if not self._uses_server_repeat_combat():
            return session
        session["mode"] = "repeat_server"
        expected = getattr(self, "_repeat_combat_expected_finish_at", None)
        if isinstance(expected, datetime):
            session["expected_finish_at"] = expected.isoformat(timespec="seconds")
        return session

    def _combat_runtime_build_detected_existing(self) -> dict:
        session = super()._combat_runtime_build_detected_existing()
        if self._uses_server_repeat_combat():
            session["mode"] = "repeat_server"
        return session

    def _delay_running_repeat_combat(self) -> None:
        if not self._uses_server_repeat_combat():
            self.config.task_delay(minute=self.COMBAT_BACKGROUND_CHECK_MINUTES)
            return

        target = self._repeat_combat_future_finish()
        if target is not None:
            logger.attr("CombatRepeatExpectedFinishAt", target)
            self.config.task_delay(target=target)
            return

        self.config.task_delay(minute=self.COMBAT_BACKGROUND_CHECK_MINUTES)
