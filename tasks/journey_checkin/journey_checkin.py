"""Claim the highlighted daily reward in the English Record of the Journey event.

The event lives in the Event hub and has one free, highlighted grid cell per
server day. The paid "Catch-Up Check-In" action is deliberately never used.
"""

import module.config.server as server
from module.base.timer import Timer
from module.logger import logger
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.base.page import page_common_activity, page_main
from tasks.base.ui import UI
from tasks.journey_checkin.assets.assets_journey_checkin import (
    JOURNEY_CLAIMABLE,
    JOURNEY_SIDEBAR_SELECTED,
)


class JourneyCheckIn(ActivityNavigationMixin, UI):
    """Claim at most one highlighted free daily reward."""

    CLAIM_SIMILARITY = 0.9
    SETTLE_TIMEOUT_SECONDS = 10
    CONFIRM_TIMEOUT_SECONDS = 12
    EVENT_SIDEBAR_KEYWORD = "Journey"

    def _claim_highlight_visible(self) -> bool:
        return self.appear(JOURNEY_CLAIMABLE, similarity=self.CLAIM_SIMILARITY)

    def _return_home(self) -> None:
        self.ui_goto(page_main, skip_first_screenshot=True)

    def _wait_for_highlight(self) -> bool:
        """Return whether a claimable day is visible before the settle timeout."""
        timeout = Timer(self.SETTLE_TIMEOUT_SECONDS, count=20).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self._claim_highlight_visible():
                return True
            if timeout.reached():
                return False

    def _wait_for_claim_confirmation(self) -> bool:
        """Wait for any reward popup to clear and the highlight to stay gone."""
        timeout = Timer(self.CONFIRM_TIMEOUT_SECONDS, count=24).start()
        quiet_timer = Timer(1.2, count=2)
        quiet_started = False
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                quiet_started = False
                continue
            if self.handle_network_error():
                quiet_started = False
                continue
            if self._claim_highlight_visible():
                quiet_started = False
            else:
                if not quiet_started:
                    quiet_started = True
                    quiet_timer.reset()
                if quiet_timer.reached():
                    return True
            if timeout.reached():
                return False

    def run(self) -> bool:
        logger.hr("JourneyCheckIn", level=1)
        if server.lang != "global_en":
            logger.info(
                f"JourneyCheckIn: English client only, skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True
        if not getattr(self.config, "JourneyCheckIn_ClaimDailyReward", True):
            logger.info("JourneyCheckIn: ClaimDailyReward is disabled")
            self.config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        self.ui_goto(page_common_activity, skip_first_screenshot=True)
        if not self.select_activity(
            self.EVENT_SIDEBAR_KEYWORD, JOURNEY_SIDEBAR_SELECTED
        ):
            logger.warning("JourneyCheckIn: could not open Record of the Journey")
            self.config.task_delay(minute=30)
            return False

        if not self._wait_for_highlight():
            logger.info(
                "JourneyCheckIn: no highlighted daily reward (already claimed or unavailable)"
            )
            self._return_home()
            self.config.task_delay(server_update=True)
            return True

        self.device.click(JOURNEY_CLAIMABLE)
        logger.info("JourneyCheckIn: clicked the highlighted daily reward")
        if not self._wait_for_claim_confirmation():
            logger.warning("JourneyCheckIn: reward click was not confirmed")
            self._return_home()
            self.config.task_delay(minute=30)
            return False

        logger.info("JourneyCheckIn: daily reward claimed")
        self._return_home()
        self.config.task_delay(server_update=True)
        return True
