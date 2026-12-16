"""Advance the English Artera's Idle Forge event with manual Strike presses.

The event is an idle crafting mini-game. This task only uses the free Strike
button a bounded number of times; it does not sell inventory, spend event
currency, buy upgrades, or complete Challenge conditions.
"""

import module.config.server as server
from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from tasks.artera_idle_forge.assets.assets_artera_idle_forge import (
    ARTERA_FORGE_LEVEL_UP,
    ARTERA_IDLE_FORGE_CHECK,
    ARTERA_IDLE_FORGE_ENTRY,
    ARTERA_STRIKE,
)
from tasks.base.assets.assets_base_page import BACK
from tasks.base.page import page_main
from tasks.base.ui import UI


DEFAULT_STRIKE_COUNT = 30
MAX_STRIKE_COUNT = 200


def resolve_strike_count(value) -> int:
    """Return a bounded non-negative Strike count from a config value."""
    try:
        count = int(value)
    except (TypeError, ValueError):
        count = DEFAULT_STRIKE_COUNT
    return max(0, min(MAX_STRIKE_COUNT, count))


class ArteraIdleForge(UI):
    """Open the forge, press Strike repeatedly, then leave the event page."""

    OPEN_TIMEOUT_SECONDS = 30
    STRIKE_INTERVAL_SECONDS = 0.65
    PROGRESS_LOG_INTERVAL = 10
    STRIKE_CLICK = ClickButton((1120, 590, 1225, 685), name="ARTERA_STRIKE_CLICK")
    LEVEL_UP_CLOSE = ClickButton((560, 655, 720, 715), name="ARTERA_LEVEL_UP_CLOSE")

    def _is_event_page(self) -> bool:
        return self.appear(ARTERA_IDLE_FORGE_CHECK)

    def _close_level_up_if_present(self) -> bool:
        """Close the Forge Level Up overlay; a run may also start on it."""
        timeout = Timer(8, count=30).start()
        while self.appear(ARTERA_FORGE_LEVEL_UP):
            logger.info("ArteraIdleForge: closing Forge Level Up popup")
            self.device.click(self.LEVEL_UP_CLOSE)
            if timeout.reached():
                return False
            self.device.screenshot()
        return True

    def _open_event(self) -> bool:
        if self._is_event_page():
            return True
        if self.appear(ARTERA_FORGE_LEVEL_UP):
            if not self._close_level_up_if_present():
                return False
            if self._is_event_page():
                return True
        self.ui_goto(page_main, skip_first_screenshot=True)
        timeout = Timer(self.OPEN_TIMEOUT_SECONDS, count=120).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self._is_event_page():
                return True
            if self.appear_then_click(ARTERA_IDLE_FORGE_ENTRY, interval=1.5):
                logger.info("ArteraIdleForge: clicked lobby entry")
                continue
            if timeout.reached():
                logger.warning("ArteraIdleForge: event page did not open")
                return False

    def _return_home(self) -> bool:
        if self.appear(ARTERA_FORGE_LEVEL_UP):
            self._close_level_up_if_present()
        if not self._is_event_page():
            return True
        timeout = Timer(12, count=50).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.appear(ARTERA_FORGE_LEVEL_UP):
                self.device.click(self.LEVEL_UP_CLOSE)
                continue
            if self.appear(ARTERA_IDLE_FORGE_ENTRY):
                return True
            if self.appear_then_click(BACK, interval=1.0):
                continue
            if timeout.reached():
                logger.warning("ArteraIdleForge: could not return to lobby")
                return False

    def _strike(self, target_count: int) -> tuple[int, bool]:
        clicked = 0
        click_timer = Timer(self.STRIKE_INTERVAL_SECONDS, count=0).start()
        timeout = Timer(
            max(45, target_count * 2 + 30),
            count=max(180, target_count * 8),
        ).start()
        while clicked < target_count:
            self.device.screenshot()
            if timeout.reached():
                logger.warning(
                    f"ArteraIdleForge: strike flow timeout at {clicked}/{target_count}"
                )
                return clicked, False
            if self.handle_touch_to_close(interval=1):
                click_timer.reset()
                continue
            if self.handle_network_error():
                click_timer.reset()
                continue
            if self.appear(ARTERA_FORGE_LEVEL_UP):
                logger.info("ArteraIdleForge: closing Forge Level Up popup")
                self.device.click(self.LEVEL_UP_CLOSE)
                click_timer.reset()
                continue
            if not self._is_event_page():
                logger.warning("ArteraIdleForge: left the event page while striking")
                return clicked, False
            if self.appear(ARTERA_STRIKE) and click_timer.reached():
                # The Strike button is intentionally pressed many times in a
                # row; without clearing its own record the generic anti-loop
                # guard raises GameTooManyClickError after ten clicks.
                self.device.click_record_remove(self.STRIKE_CLICK)
                self.device.click(self.STRIKE_CLICK)
                clicked += 1
                click_timer.reset()
                if clicked % self.PROGRESS_LOG_INTERVAL == 0:
                    logger.info(
                        f"ArteraIdleForge: pressed Strike {clicked}/{target_count}"
                    )
        return clicked, True

    def run(self) -> bool:
        logger.hr("ArteraIdleForge", level=1)
        if server.lang != "global_en":
            logger.info(
                f"ArteraIdleForge: English client only, skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True

        raw_count = getattr(
            self.config, "ArteraIdleForge_StrikeCount", DEFAULT_STRIKE_COUNT
        )
        target_count = resolve_strike_count(raw_count)
        if target_count <= 0:
            logger.info("ArteraIdleForge: StrikeCount is 0, skip")
            self.config.task_delay(server_update=True)
            return True
        if str(raw_count) != str(target_count):
            logger.info(
                f"ArteraIdleForge: bounded StrikeCount {raw_count!r} -> {target_count}"
            )

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if not self._open_event():
            self.config.task_delay(minute=30)
            return False

        clicked, success = self._strike(target_count)
        logger.info(f"ArteraIdleForge: Strike pressed {clicked}/{target_count} times")
        self._return_home()
        if not success:
            self.config.task_delay(minute=30)
            return False
        self.config.task_delay(server_update=True)
        return True
