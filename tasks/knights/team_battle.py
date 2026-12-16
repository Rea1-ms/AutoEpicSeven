import re

from module.base.button import ClickButton
from module.base.timer import Timer
from module.base.utils import area_offset
from module.exception import RequestHumanTakeover
from module.logger import logger
from module.ocr.ocr import DigitCounter
from tasks.base.assets.assets_base_popup import POPUP_CONFIRM, TOUCH_TO_CLOSE
from tasks.base.page import KNIGHTS_CREST_SIMILARITY, page_knights
from tasks.knights.assets.assets_knights_gvg import (
    KNIGHTS_CREST,
    OCR_KNIGHTS_CREST,
    KNIGHTS_NOT_ENOUGH_PEOPLE,
    TEAM_BATTLE_RESULT_CONFIRM,
)
from tasks.knights.assets.assets_knights_main_page import (
    KNIGHTS_CHECK,
    TEAM_BATTLE_LOCKED,
    TEAM_BATTLE_OPENING,
)
from tasks.knights.team_battle_status import (
    KnightsTeamBattleStatusMixin,
    TeamBattleCrestStatus,
)


class OcrKnightsCrest(DigitCounter):
    def after_process(self, result):
        result = super().after_process(result)
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1")
        result = result.replace("／", "/")
        return result

    def format_result(self, result):
        # Both fields are single digits. Do not extract a plausible substring
        # from icon noise or silently repair 31/34, 03/3, or trailing digits.
        # Ocr._log_change retains the raw text when this returns an invalid tuple.
        matched = re.fullmatch(r"\s*(\d)\s*/\s*(\d)\s*", result)
        if matched is None:
            return 0, 0, 0
        current, total = (int(value) for value in matched.groups())
        return current, total - current, total


class KnightsTeamBattleMixin(KnightsTeamBattleStatusMixin):
    TEAM_BATTLE_HOME_SIMILARITY = KNIGHTS_CREST_SIMILARITY
    TEAM_BATTLE_LOCKED_SIMILARITY = 0.8
    TEAM_BATTLE_FLOW_TIMEOUT_SECONDS = 120
    TEAM_BATTLE_ENTRY_PENDING_SECONDS = 8
    TEAM_BATTLE_OCR_MAX_ATTEMPTS = 3
    TEAM_BATTLE_CREST_TEXT_GAP = 6

    def _is_knights_home(self, interval=0) -> bool:
        return self.appear(KNIGHTS_CHECK, interval=interval)

    def _is_team_battle_home(self, interval=0) -> bool:
        return self.appear(KNIGHTS_CREST, interval=interval, similarity=self.TEAM_BATTLE_HOME_SIMILARITY)

    def _is_team_battle_locked(self, interval=0) -> bool:
        self.device.stuck_record_add(TEAM_BATTLE_LOCKED)

        if interval and not self.interval_is_reached(TEAM_BATTLE_LOCKED, interval=interval):
            return False

        appear = TEAM_BATTLE_LOCKED.match_template_luma(
            self.device.image, similarity=self.TEAM_BATTLE_LOCKED_SIMILARITY
        )

        if appear and interval:
            self.interval_reset(TEAM_BATTLE_LOCKED, interval=interval)

        return appear

    def _is_team_battle_member_insufficient(self, interval=0) -> bool:
        """
        Detect if there are not enough people for team battle.
        """
        self.device.stuck_record_add(KNIGHTS_NOT_ENOUGH_PEOPLE)

        if interval and not self.interval_is_reached(KNIGHTS_NOT_ENOUGH_PEOPLE, interval=interval):
            return False

        appear = False
        if KNIGHTS_NOT_ENOUGH_PEOPLE.match_template_luma(self.device.image):
            appear = True

        if appear and interval:
            self.interval_reset(KNIGHTS_NOT_ENOUGH_PEOPLE, interval=interval)

        return appear

    def _ocr_knights_crest(self) -> TeamBattleCrestStatus | None:
        # The legacy OCR asset spans both toolbar layouts and includes the
        # crest (and sometimes another counter). Locate the crest on this frame
        # and read only the text to its right; a cached offset is not evidence.
        if not KNIGHTS_CREST.match_template_luma(
            self.device.image, similarity=self.TEAM_BATTLE_HOME_SIMILARITY
        ):
            logger.warning("Guild war crest not found; skip counter OCR")
            return None
        left, top, right, bottom = OCR_KNIGHTS_CREST.area
        left = max(left, KNIGHTS_CREST.area[2] + self.TEAM_BATTLE_CREST_TEXT_GAP)
        area = area_offset((left, top, right, bottom), KNIGHTS_CREST.button_offset)
        region = ClickButton(area=area, name="OCR_KNIGHTS_CREST")
        logger.attr("KnightsCrestArea", area)
        lang = self.config.Emulator_GameLanguage
        if lang not in ("cn", "en", "jp", "tw"):
            lang = "cn"
        ocr = OcrKnightsCrest(region, lang=lang, name="KnightsCrest")
        current, _, total = ocr.ocr_single_line(self.device.image)
        status = TeamBattleCrestStatus(current=current, remain=current, total=total)
        if status.is_valid():
            logger.attr("KnightsCrest", f"{current}/{total}")
            # Guild war counter is remaining_attacks / total_attacks.
            return status

        logger.warning(f"Knights crest OCR invalid: {current}/{total}")
        return None

    def _back_to_knights_from_team_battle(self, skip_first_screenshot=True) -> bool:
        """
        Return to knights home via the page graph.

        Team battle can currently land on two exit-visible states:
            1. the normal crest page
            2. the "not enough people" page

        Both are intentionally registered as `page_knights_team_battle` in
        `tasks/base/page.py`. Using `ui_goto(page_knights)` keeps the exit
        logic aligned with the shared BACK route instead of maintaining a
        second bespoke state loop here, which already drifted once and missed
        the insufficient-members branch.
        """
        self.ui_goto(page_knights, skip_first_screenshot=skip_first_screenshot)
        return True

    def run_team_battle(self, skip_first_screenshot=True) -> bool:
        logger.info("Knights: team battle")
        timeout = Timer(self.TEAM_BATTLE_FLOW_TIMEOUT_SECONDS, count=360).start()
        entry_pending = Timer(self.TEAM_BATTLE_ENTRY_PENDING_SECONDS, count=0)
        entry_clicked = False
        ocr_attempts = 0
        self._reset_team_battle_status_runtime()

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if self.appear(POPUP_CONFIRM):
                raise RequestHumanTakeover(
                    "Detected an unfinished Guild War battle. "
                    "Please complete it manually, restart AES, "
                    "or disable GVG-related tasks."
                )

            # Entering Guild War on the global client first shows an English
            # "You will be redirected to the Guild War Defense Team page."
            # popup with the shared Tap to close graphic. Without dismissing
            # it the old flow waited out the full 120-second timeout.
            if self.appear(TOUCH_TO_CLOSE, interval=0.5):
                self.device.click(TOUCH_TO_CLOSE)
                timeout.reset()
                continue

            if self._is_team_battle_member_insufficient():
                logger.info("Team battle: not enough people, skip for now")
                self._update_team_battle_dashboard_not_enough_people()
                return self._back_to_knights_from_team_battle(skip_first_screenshot=True)

            if timeout.reached():
                logger.warning("Team battle flow timeout")
                return False

            if self._is_team_battle_home(interval=1):
                status = self._ocr_knights_crest()
                if status is None:
                    ocr_attempts += 1
                    if ocr_attempts < self.TEAM_BATTLE_OCR_MAX_ATTEMPTS:
                        logger.info(f"Retry guild war counter OCR on a new frame: {ocr_attempts}")
                        continue
                    self._update_team_battle_dashboard_invalid()
                else:
                    self._update_team_battle_dashboard_counter(status)
                    self._send_or_schedule_team_battle_reminder(status)
                logger.info("Team battle home reached")
                return self._back_to_knights_from_team_battle(skip_first_screenshot=True)

            if self.appear_then_click(TEAM_BATTLE_RESULT_CONFIRM, interval=1):
                timeout.reset()
                continue

            if self.handle_network_error():
                timeout.reset()
                continue

            if self._is_knights_home(interval=1):
                if self._is_team_battle_locked(interval=1):
                    logger.info("Team battle is locked, skip for now")
                    self._update_team_battle_dashboard_locked()
                    return True

                if self.appear_then_click(TEAM_BATTLE_OPENING, interval=1):
                    logger.info("Team battle: knights home -> team battle")
                    entry_clicked = True
                    entry_pending.reset()
                    timeout.reset()
                    continue

                if entry_clicked:
                    if entry_pending.reached():
                        logger.warning("Team battle entry did not leave knights page in time")
                        return False
                    continue
