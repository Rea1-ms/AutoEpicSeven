"""Claim the free daily summon on the English Golden Destiny event board.

The event has one free summon per server day. Paid summons (shown with a
numeric price on the same button) are deliberately never pressed.
"""

import re

import module.config.server as server
from module.base.timer import Timer
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import Ocr
from tasks.base.assets.assets_base_page import BACK
from tasks.base.page import page_main
from tasks.base.ui import UI
from tasks.golden_destiny.assets.assets_golden_destiny import (
    GOLDEN_DESTINY_CHECK,
    GOLDEN_DESTINY_ENTRY,
    GOLDEN_DESTINY_FREE_SUMMON_BUTTON,
    OCR_GOLDEN_DESTINY_SUMMON,
)


def parse_summon_state(text: str) -> str | None:
    """Return ``free`` or ``paid`` from the summon button label.

    OCR may miss letters (for example ``Fre sumon``), so the free check only
    needs the visible word stem. Anything that is neither a Free label nor a
    priced Summon button is treated as unreadable.
    """
    flat = re.sub(r"[^a-z0-9]", "", (text or "").lower())
    if not flat:
        return None
    if "fre" in flat:
        return "free"
    if "sum" in flat and re.search(r"\d", flat):
        return "paid"
    return None


class GoldenDestiny(UI):
    """Open the event, use only the free summon, then return to the lobby."""

    OPEN_TIMEOUT_SECONDS = 30
    SUMMON_SETTLE_TIMEOUT_SECONDS = 20
    READ_TIMEOUT_SECONDS = 10

    def _is_event_page(self) -> bool:
        return self.appear(GOLDEN_DESTINY_CHECK)

    def _summon_state(self) -> str | None:
        text = Ocr(
            OCR_GOLDEN_DESTINY_SUMMON,
            lang=resolve_ocr_lang(self.config),
            name="GoldenDestinySummon",
        ).ocr_single_line(self.device.image)
        state = parse_summon_state(text)
        logger.attr("GoldenDestinySummon", f"{text!r} -> {state}")
        return state

    def _open_event(self) -> bool:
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
            if self.appear_then_click(GOLDEN_DESTINY_ENTRY, interval=1.5):
                logger.info("GoldenDestiny: clicked lobby entry")
                continue
            if timeout.reached():
                logger.warning("GoldenDestiny: event page did not open")
                return False

    def _read_settled_state(self) -> str | None:
        timeout = Timer(self.READ_TIMEOUT_SECONDS, count=50).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self._is_event_page():
                state = self._summon_state()
                if state is not None:
                    return state
            if timeout.reached():
                return None

    def _wait_for_summon_consumed(self) -> bool:
        """Wait until the button is visibly the paid state and stays so."""
        timeout = Timer(self.SUMMON_SETTLE_TIMEOUT_SECONDS, count=100).start()
        quiet_timer = Timer(1.0, count=3)
        quiet_started = False
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                quiet_started = False
                continue
            if self.handle_network_error():
                quiet_started = False
                continue
            state = self._summon_state() if self._is_event_page() else None
            if state == "paid":
                if not quiet_started:
                    quiet_started = True
                    quiet_timer.reset()
                elif quiet_timer.reached():
                    return True
            else:
                quiet_started = False
            if timeout.reached():
                logger.warning(
                    f"GoldenDestiny: free summon was not confirmed, "
                    f"last button state={state}"
                )
                return False

    def _return_home(self) -> bool:
        if not self._is_event_page():
            return True
        timeout = Timer(12, count=50).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.appear(GOLDEN_DESTINY_ENTRY):
                return True
            if self.appear_then_click(BACK, interval=1.0):
                continue
            if timeout.reached():
                logger.warning("GoldenDestiny: could not return to lobby")
                return False

    def run(self) -> bool:
        logger.hr("GoldenDestiny", level=1)
        if server.lang != "global_en":
            logger.info(
                f"GoldenDestiny: English client only, skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True
        if not getattr(self.config, "GoldenDestiny_ClaimFreeSummon", True):
            logger.info("GoldenDestiny: ClaimFreeSummon is disabled")
            self.config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if not self._open_event():
            self.config.task_delay(minute=30)
            return False

        state = self._read_settled_state()
        if state is None:
            logger.warning("GoldenDestiny: summon button state could not be read")
            self._return_home()
            self.config.task_delay(minute=30)
            return False

        if state == "paid":
            logger.info("GoldenDestiny: free daily summon already used, nothing to press")
            self._return_home()
            self.config.task_delay(server_update=True)
            return True

        self.device.click(GOLDEN_DESTINY_FREE_SUMMON_BUTTON)
        logger.info("GoldenDestiny: clicked free summon")
        if not self._wait_for_summon_consumed():
            self._return_home()
            self.config.task_delay(minute=30)
            return False

        logger.info("GoldenDestiny: free daily summon claimed")
        self._return_home()
        self.config.task_delay(server_update=True)
        return True
