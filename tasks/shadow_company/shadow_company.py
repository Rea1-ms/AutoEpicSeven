"""Claim available rank rewards in the English Shadow Company event.

The event shares progress with Strategic Archive, which is not automated yet.
This task only enters the Request Rewards tab, checks the visible rank columns
and claims any unlocked reward that answers with the Receive Reward popup.
Locked and already-claimed columns are safe no-ops.
"""

import module.config.server as server
from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from tasks.base.assets.assets_base_page import BACK
from tasks.base.page import page_combat_season, page_main
from tasks.base.ui import UI
from tasks.shadow_company.assets.assets_shadow_company import (
    SHADOW_COMPANY_CHECK,
    SHADOW_COMPANY_ENTRY,
    SHADOW_RECEIVE_REWARD_TITLE,
    SHADOW_REQUEST_REWARDS_TAB,
)


class ShadowCompany(UI):
    """Claim visible Shadow Company rank rewards without fighting."""

    OPEN_TIMEOUT_SECONDS = 30
    # A successful claim answers with a late popup; a locked/claimed column
    # only shows a short toast. Wait long enough to catch the popup reliably.
    COLUMN_SETTLE_SECONDS = 2.5
    POPUP_CLOSE_TIMEOUT_SECONDS = 8
    REWARD_COLUMN_X = (278, 405, 532, 659, 786, 912, 1039)
    REWARD_ROW_Y = 470
    POPUP_CLOSE_BUTTON = ClickButton(
        (550, 485, 730, 575), name="SHADOW_REWARD_POPUP_CLOSE"
    )

    def _is_event_page(self) -> bool:
        return self.appear(SHADOW_COMPANY_CHECK)

    def _reward_button(self, column: int) -> ClickButton:
        left = self.REWARD_COLUMN_X[column] - 34
        top = self.REWARD_ROW_Y - 32
        return ClickButton(
            (left, top, left + 68, top + 64),
            name=f"SHADOW_REWARD_COLUMN_{column + 1}",
        )

    def _open_event(self) -> bool:
        if self._is_event_page():
            return True
        self.ui_goto(page_combat_season, skip_first_screenshot=True)
        timeout = Timer(self.OPEN_TIMEOUT_SECONDS, count=120).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self._is_event_page():
                return True
            if self.appear_then_click(SHADOW_COMPANY_ENTRY, interval=1.5):
                logger.info("ShadowCompany: clicked Battle -> Seasonal entry")
                continue
            if timeout.reached():
                logger.warning("ShadowCompany: event page did not open")
                return False

    def _show_request_rewards(self) -> bool:
        timeout = Timer(10, count=40).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if not self._is_event_page():
                if timeout.reached():
                    return False
                continue
            if self.appear(SHADOW_REQUEST_REWARDS_TAB):
                self.device.click(SHADOW_REQUEST_REWARDS_TAB)
                logger.info("ShadowCompany: opened Request Rewards tab")
                # Let the reward grid render after the tab change.
                settle = Timer(1.0, count=3).start()
                while not settle.reached():
                    self.device.screenshot()
                    if self.handle_touch_to_close(interval=1):
                        settle.reset()
                return True
            if timeout.reached():
                logger.warning("ShadowCompany: Request Rewards tab not found")
                return False

    def _close_reward_popup(self) -> bool:
        timeout = Timer(self.POPUP_CLOSE_TIMEOUT_SECONDS, count=30).start()
        click_timer = Timer(1.0, count=0).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if not self.appear(SHADOW_RECEIVE_REWARD_TITLE):
                return True
            if click_timer.reached():
                self.device.click(self.POPUP_CLOSE_BUTTON)
                click_timer.reset()
                continue
            if timeout.reached():
                logger.warning("ShadowCompany: reward popup did not close")
                return False

    def _click_column(self, column: int) -> bool | None:
        """Click one column; return True if a reward popup was claimed.

        None means the popup could not be closed and the flow must stop.
        """
        self.device.click(self._reward_button(column))
        wait = Timer(self.COLUMN_SETTLE_SECONDS, count=6).start()
        while not wait.reached():
            self.device.screenshot()
            if self.appear(SHADOW_RECEIVE_REWARD_TITLE):
                logger.info(
                    f"ShadowCompany: claimed rank reward in column {column + 1}"
                )
                if not self._close_reward_popup():
                    return None
                settle = Timer(0.6, count=2).start()
                while not settle.reached():
                    self.device.screenshot()
                return True
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
        return False

    def _return_home(self) -> bool:
        timeout = Timer(15, count=60).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.appear(page_main.check_button):
                return True
            if self.appear(SHADOW_COMPANY_CHECK) or self.appear(SHADOW_COMPANY_ENTRY):
                if self.appear_then_click(BACK, interval=1.2):
                    continue
            if timeout.reached():
                logger.warning("ShadowCompany: could not return to lobby")
                return False

    def run(self) -> bool:
        logger.hr("ShadowCompany", level=1)
        if server.lang != "global_en":
            logger.info(
                f"ShadowCompany: English client only, skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True
        if not getattr(self.config, "ShadowCompany_ClaimRequestRewards", True):
            logger.info("ShadowCompany: ClaimRequestRewards is disabled")
            self.config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if not self._open_event():
            self.config.task_delay(minute=30)
            return False
        if not self._show_request_rewards():
            self._return_home()
            self.config.task_delay(minute=30)
            return False

        claimed = 0
        for column in range(len(self.REWARD_COLUMN_X)):
            if not self._is_event_page():
                logger.warning("ShadowCompany: event page closed while claiming")
                self.config.task_delay(minute=30)
                return False
            result = self._click_column(column)
            if result is None:
                self._return_home()
                self.config.task_delay(minute=30)
                return False
            if result:
                claimed += 1

        logger.info(
            f"ShadowCompany: visible rank reward columns checked, claimed={claimed}"
        )
        self._return_home()
        self.config.task_delay(server_update=True)
        return True
