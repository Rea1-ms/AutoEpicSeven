if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.pets.pets_gift", "PetsGift",
             "打开宠物礼物所在的菜单，不领取礼物。")
    raise SystemExit(0)

from datetime import datetime, timedelta, timezone

import module.config.server as server_
from module.base.timer import Timer
from module.config.utils import get_server_next_update
from module.logger import logger
from tasks.base.page import page_main, page_menu
from tasks.base.ui import UI


class PetsGift(UI):
    """
    Collect the periodic pets gift from menu.
    """

    TASK_NAME = "PetsGift"

    PETS_GIFT_COOLDOWN = timedelta(hours=22)
    PETS_GIFT_BUFFER = timedelta(minutes=5)
    PETS_GIFT_LAST_CLAIM_VALIDITY = timedelta(days=7)
    PETS_GIFT_FUTURE_TOLERANCE = timedelta(hours=1)
    PETS_GIFT_TIMEOUT_SECONDS = 12
    PETS_GIFT_DONE_CONFIRM_SECONDS = 1.5

    def _enter_menu(self, skip_first_screenshot=True) -> bool:
        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()
        self.ui_goto(page_menu, skip_first_screenshot=skip_first_screenshot)
        return True

    def _claim_menu_pets_gift(self, skip_first_screenshot=True) -> bool:
        logger.info("Pets gift: check menu reward")
        timeout = Timer(self.PETS_GIFT_TIMEOUT_SECONDS, count=36).start()
        done_confirm = Timer(self.PETS_GIFT_DONE_CONFIRM_SECONDS, count=4).start()
        claimed = False

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Pets gift: menu reward timeout")
                return claimed

            if not self.appear(page_menu.check_button):
                if self.ui_additional():
                    timeout.reset()
                    done_confirm.reset()
                    continue
                if self.handle_network_error():
                    timeout.reset()
                    done_confirm.reset()
                    continue

            if self.handle_menu_pets_gift():
                claimed = True
                timeout.reset()
                done_confirm.reset()
                continue

            if self.ui_additional():
                timeout.reset()
                done_confirm.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                done_confirm.reset()
                continue

            if done_confirm.reached():
                return claimed

    def _get_last_claim_at(self) -> datetime | None:
        last_claim = self.task_config.PetsGift.LastClaimAt.astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if last_claim > now + self.PETS_GIFT_FUTURE_TOLERANCE:
            logger.warning(f"Pets gift last claim is in the future, ignore: {last_claim}")
            return None
        if now - last_claim > self.PETS_GIFT_LAST_CLAIM_VALIDITY:
            logger.info(f"Pets gift last claim expired, ignore: {last_claim}")
            return None

        return last_claim

    def _get_next_ready_time(self, last_claim: datetime | None) -> datetime | None:
        if last_claim is None:
            return None
        return (last_claim + self.PETS_GIFT_COOLDOWN + self.PETS_GIFT_BUFFER).replace(microsecond=0)

    def _schedule_after_claim(self, claim_time: datetime) -> None:
        claim_time = claim_time.astimezone(timezone.utc).replace(microsecond=0)
        target = self._get_next_ready_time(claim_time)
        logger.attr("PetsGiftLastClaimAt", claim_time)
        logger.attr("PetsGiftNextReady", target)
        config = self.task_config
        # The queue listener can reopen the database as soon as it receives
        # the schedule event, so persist the claim and its deadline together.
        with config.batch_set():
            config.PetsGift.LastClaimAt = claim_time
            config.Scheduler.NextRun = target

    def _schedule_after_miss(self) -> None:
        now = datetime.now(timezone.utc)
        last_claim = self._get_last_claim_at()
        target = self._get_next_ready_time(last_claim)

        if target is not None and target > now:
            logger.info("Pets gift not ready yet, keep waiting for predicted ready time")
            logger.attr("PetsGiftLastClaimAt", last_claim)
            logger.attr("PetsGiftNextReady", target)
            self.task_config.task_delay(target=target)
            return

        if target is not None:
            logger.info("Pets gift predicted ready time already passed, fallback to server update")
            logger.attr("PetsGiftLastClaimAt", last_claim)
            logger.attr("PetsGiftPredictedReady", target)

        # The reset hour is chosen at runtime from the E7 package. The
        # persisted scheduler default is shared by both game servers.
        reset = server_.get_server_update(self.task_config.Game.PackageName)
        self.task_config.task_delay(target=get_server_next_update(reset))

    def run(self):
        logger.hr("Pets Gift", level=1)

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if not self._enter_menu(skip_first_screenshot=True):
            self.task_config.task_delay(minute=30)
            return False

        claimed = self._claim_menu_pets_gift(skip_first_screenshot=True)

        if claimed:
            self.ui_goto(page_main, skip_first_screenshot=True)
            self._schedule_after_claim(datetime.now(timezone.utc))
        else:
            self._schedule_after_miss()

        return True


def debug_step(config, device):
    task = PetsGift(config, device=device)
    task._enter_menu()
