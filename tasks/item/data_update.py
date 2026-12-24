if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.item.data_update", "DataUpdate",
             "进入装备背包并读取已用格数和容量，不更新统计。")
    raise SystemExit(0)

from module.config.config import TaskDeferred
from module.game_info.context import level_cap
from module.logger import logger
from module.ocr.ocr import Digit, DigitCounter
from tasks.arena.dashboard import ArenaDashboardMixin
from tasks.arena.entry import ArenaEntryMixin
from tasks.base.page import (
    Page,
    page_combat_season,
    page_inventory_equipment,
    page_main,
    page_store,
)
from tasks.base.resource_bar import (
    RESOURCE_BAR_LAYOUT_COMBAT,
)
from tasks.base.resource_scheduling import ResourceCoordinator
from tasks.base.ui import UI
from tasks.dungeon.assets.assets_dungeon_configs_combat_entry import OCR_SEASON_CHECK
from tasks.item.assets.assets_item_inventory import OCR_EQUIPMENT_COUNT
from tasks.store.purchase import dismiss_store_purchase


class E7Digit(Digit):
    def after_process(self, result):
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1").replace("|", "1")
        result = result.replace(" ", "")
        return super().after_process(result)


def normalize_e7_counter_text(result: str) -> str:
    result = result.replace("O", "0").replace("o", "0")
    result = result.replace("I", "1").replace("l", "1").replace("|", "1")
    result = result.replace(" ", "")
    result = result.replace(",", "").replace("，", "")
    result = result.replace("／", "/")
    return result


class E7DigitCounter(DigitCounter):
    def after_process(self, result):
        return normalize_e7_counter_text(result)


class DataUpdate(ArenaEntryMixin, ArenaDashboardMixin, UI):
    DATAUPDATE_COMBAT_RESOURCE_BAR_TIMEOUT_SECONDS = 1
    DATAUPDATE_COMBAT_RESOURCE_BAR_TIMEOUT_COUNT = 2

    def _ocr_equipment_inventory_count(self) -> tuple[int, int, int]:
        current, remain, total = E7DigitCounter(
            OCR_EQUIPMENT_COUNT,
            lang=self._ocr_lang(),
            name="EquipmentInventoryCount",
        ).ocr_single_line(self.device.image)
        if total > 0:
            logger.attr("EquipmentInventoryCount", f"{current}/{total}")
        else:
            logger.warning(f"Equipment inventory OCR invalid: {current}/{total}")
        return current, remain, total

    def _update_equipment_inventory(self, skip_first_screenshot=True) -> bool:
        logger.hr("DataUpdate EquipmentInventory", level=2)
        self.ui_goto(page_inventory_equipment, skip_first_screenshot=skip_first_screenshot)
        current, _, total = self._ocr_equipment_inventory_count()

        updated = False
        if total > 0:
            self.config.stored.EquipmentInventory.set(current, total)
            updated = True

        self.ui_goto(page_main, skip_first_screenshot=True)
        return updated

    def _ocr_shadow_commission_level(self) -> int:
        level = E7Digit(
            OCR_SEASON_CHECK,
            lang=self._ocr_lang(),
            name="ShadowCommissionLevel",
        ).ocr_single_line(self.device.image)
        logger.attr("ShadowCommissionLevel", level)
        maximum = level_cap(self.config, "shadow_commission")
        if 0 < level <= maximum:
            self.config.stored.ShadowCommission.set(level, maximum)
        return level

    def _update_combat_status(self, skip_first_screenshot=True) -> bool:
        logger.hr("DataUpdate Combat", level=2)
        self.ui_goto(page_combat_season, skip_first_screenshot=skip_first_screenshot)
        updated = False
        parsed = self.ocr_resource_bar_status(
            layout=RESOURCE_BAR_LAYOUT_COMBAT,
            layout_name="Combat",
            skip_first_screenshot=True,
            timeout_seconds=self.DATAUPDATE_COMBAT_RESOURCE_BAR_TIMEOUT_SECONDS,
            timeout_count=self.DATAUPDATE_COMBAT_RESOURCE_BAR_TIMEOUT_COUNT,
        )
        if self.write_resource_bar_status(parsed):
            updated = True
        if self._ocr_shadow_commission_level() > 0:
            updated = True
        return updated

    def _update_arena_status(self, skip_first_screenshot=True) -> bool:
        if not self.config.is_task_enabled("Arena"):
            logger.info("DataUpdate: arena task disabled, skip arena snapshot")
            return False

        logger.hr("DataUpdate Arena", level=2)
        status = self.arena_goto(skip_first_screenshot=skip_first_screenshot)
        if status not in {"entered", "settling_npc"}:
            return False
        return self._update_arena_dashboard_snapshot(skip_first_screenshot=True)

    def _known_non_store_page(self) -> bool:
        # Reuse the same page checks as navigation, without clicking or running recovery.
        return any(
            self.ui_page_appear(page) for page in Page.iter_pages()
            if page != page_store and page.links and page.check_button is not None
        )

    def run(self):
        logger.hr("Data Update", level=1)
        coordinator = ResourceCoordinator(self.config)
        # Login can reach home and satisfy the pending read itself. Preserve
        # why this invocation was queued before login clears that evidence;
        # otherwise a cheap refresh unexpectedly becomes a full page tour.
        lightweight = coordinator.lightweight_refresh()

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()

        # A store request may have merged with an earlier claim. Its
        # original source does not identify the page we actually inherited.
        if coordinator.pending and not dismiss_store_purchase(self.device, other_page=self._known_non_store_page):
            logger.warning("DataUpdate: could not confirm a clear page before navigation")
            return False

        if lightweight:
            self.ui_goto(page_main, skip_first_screenshot=False)
            if not coordinator.pending:
                return True
            if not self.is_in_main(interval=0):
                logger.warning("DataUpdate: home no longer confirmed during resource sync")
                return False
            # A full scan may have become due during login/navigation. Do
            # not postpone it for another half hour or charge it as a failure.
            if coordinator.lightweight_refresh():
                target = coordinator.finish_refresh()
                if target:
                    raise TaskDeferred(f"Pending resources {sorted(coordinator.pending)}; retry at {target}")
                logger.warning("DataUpdate: resource retry not scheduled")
                return False

        updated_any = False

        updated_any |= self._update_equipment_inventory(skip_first_screenshot=False)
        updated_any |= self._update_combat_status(skip_first_screenshot=True)
        updated_any |= self._update_arena_status(skip_first_screenshot=True)

        self.ui_goto(page_main, skip_first_screenshot=True)

        if updated_any:
            self.config.task_delay(server_update=True)
            coordinator.finish_refresh(full=True)
            return True

        self.config.task_delay(success=False)
        coordinator.finish_refresh(full=True)
        return False


def debug_step(config, device):
    task = DataUpdate(config, device=device)
    task.ui_goto(page_inventory_equipment, skip_first_screenshot=True)
    used, _, capacity = task._ocr_equipment_inventory_count()
    if capacity <= 0:
        raise SystemExit("装备背包容量未能识别")
    print("装备背包", f"{used}/{capacity}")
