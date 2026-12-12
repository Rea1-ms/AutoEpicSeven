import re

from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_epic_path import (
    EPIC_PATH_CHECK,
    EPIC_PATH_DAILY_TASK_CHECK,
    EPIC_PATH_REWARD_POPUP_CHECK,
    EPIC_PATH_TASK_CLOSE,
    EPIC_PATH_TASK_ENTRY,
    EPIC_PATH_TASK_LIST,
    EPIC_PATH_TASK_RECEIVED,
)
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.activity.scheduling import mark_activity_checked, mark_activity_completed
from tasks.base.page import page_common_activity
from tasks.base.ui import UI


class EpicPath(ActivityNavigationMixin, UI):
    """Collect the four daily tasks without opening the season or reward shop."""

    CLAIM_FLOW_TIMEOUT_SECONDS = 45
    COUNTDOWN_AREA = (1060, 64, 1279, 91)
    DAILY_TASKS = frozenset((("arena", 3), ("arena", 5), ("stamina", 100), ("stamina", 200)))
    ROW_AREAS = ((193, 189, 1098, 290), (193, 308, 1098, 410),
                 (193, 427, 1098, 530), (193, 547, 1098, 650))

    def __init__(self, config, device=None, task=None, activity_id="epic_path_2026_10_29"):
        super().__init__(config=config, device=device, task=task)
        self.activity_id = activity_id

    def _received_in_row(self, area):
        # Claimed tasks move below unfinished tasks and have a check icon,
        # not a text label. A different row's receipt must never authorize
        # completion of the currently read task. Restore shared asset state.
        searches = tuple(frame.search for frame in EPIC_PATH_TASK_RECEIVED.iter_buttons())
        try:
            EPIC_PATH_TASK_RECEIVED.load_search(area)
            return self.match_template_color(EPIC_PATH_TASK_RECEIVED)
        finally:
            for frame, search in zip(EPIC_PATH_TASK_RECEIVED.iter_buttons(), searches):
                frame.load_search(search)
                frame.clear_offset()

    def _daily_rows(self, results):
        rows = {}
        for area in self.ROW_AREAS:
            _, top, _, bottom = area
            matches = [row for row in results if top <= row.box[1] and row.box[3] <= bottom]
            label = "".join(row.ocr_text for row in matches if row.box[2] < 810)
            label = "".join(label.split())
            count = re.search(r"(\d+)\s*/\s*(\d+)", label)
            family = "arena" if "竞技场" in label else "stamina" if "消耗行动力" in label else None
            if not count or family is None:
                return None
            current, total = map(int, count.groups())
            identity = (family, total)
            if identity not in self.DAILY_TASKS or identity in rows:
                return None
            controls = [row for row in matches if row.box[0] > 900 and row.score >= 0.85]
            texts = ["".join(row.ocr_text.split()) for row in controls]
            control_area = (904, top + 16, 1080, bottom - 15)
            if any(text in ("领取", "领取奖励") for text in texts) and current >= total:
                state = "pending"
            elif "前往" in texts and current < total:
                state = "incomplete"
            elif current >= total and self._received_in_row(control_area):
                state = "received"
            else:
                return None
            rows[identity] = (state, control_area)
        return rows if rows.keys() == self.DAILY_TASKS else None

    def _daily_tasks_closed(self, lang):
        countdown = Ocr(EPIC_PATH_CHECK, lang=lang, name="EpicPathCountdown").ocr_single_line(
            self.image_crop(self.COUNTDOWN_AREA, copy=False), direct_ocr=True,
        )
        remaining = re.fullmatch(r"剩余(?:(\d{1,2})天)?(\d{1,2})小时(\d{1,2})分(?:钟)?", "".join(countdown.split()))
        if remaining is None:
            return False
        days, hours, minutes = (int(value or 0) for value in remaining.groups())
        return days < 7 and hours < 24 and minutes < 60

    def run_claim(self, skip_first_screenshot=True, *, navigate=True) -> bool:
        """Read and claim daily tasks, returning with the task dialog closed.

        Pages:
            in: any; epic path selected when navigate=False
            out: page_common_activity, epic path, task and reward dialogs closed
        """
        if navigate:
            self.ui_goto(page_common_activity, skip_first_screenshot=skip_first_screenshot)
            if not self.select_activity("史诗之路", EPIC_PATH_CHECK):
                return False
            skip_first_screenshot = True
        else:
            if not skip_first_screenshot:
                self.device.screenshot()
                skip_first_screenshot = True
            if not self.match_template_color(EPIC_PATH_CHECK):
                return False
        lang = self.config.Emulator_GameLanguage or "cn"
        if lang == "auto":
            lang = "cn"
        ocr = Ocr(EPIC_PATH_TASK_LIST, lang=lang, name="EpicPathDailyTasks")
        timeout = Timer(self.CLAIM_FLOW_TIMEOUT_SECONDS).start()
        countdown_retry = Timer(2)
        pending_task = None
        reward_seen = False
        result = None
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if result is not None and self.match_template_color(EPIC_PATH_CHECK):
                if result:
                    mark_activity_checked(self.config, self.activity_id)
                else:
                    logger.info("LimitedActivity: epic daily tasks unfinished, recheck after battle")
                return True
            if timeout.reached():
                logger.warning("LimitedActivity: epic daily reward timeout")
                return False
            if self.match_template_color(EPIC_PATH_REWARD_POPUP_CHECK):
                # A reward can overlay the daily label and the task close
                # button. Handle it exclusively, including while its close
                # retry is on cooldown; neither dimmed control is navigation.
                # A close click is only a request. Keep this task latched until
                # a fresh usable daily page also shows its own receipt below.
                if pending_task is not None:
                    reward_seen = True
                self.handle_touch_to_close()
                continue
            if self.match_template_color(EPIC_PATH_DAILY_TASK_CHECK):
                rows = self._daily_rows(ocr.detect_and_ocr(self.device.image))
                if rows is not None and result is None:
                    if pending_task is not None and reward_seen:
                        # Old claimable rows can persist after reward dismissal.
                        # The popup proves a reward, not an updated list. Do not
                        # repeat that claim or switch tasks until this identity's
                        # received mark arrives; unrelated rows cannot release it.
                        if rows[pending_task][0] != "received":
                            continue
                        pending_task = None
                        reward_seen = False
                    if pending_task is None and all(state != "pending" for state, _ in rows.values()):
                        result = all(state == "received" for state, _ in rows.values())
                    else:
                        candidates = [key for key, (state, _) in rows.items() if state == "pending"]
                        if pending_task is not None:
                            candidates = [pending_task] if pending_task in candidates else []
                        if candidates:
                            identity = candidates[0]
                            button = ClickButton(rows[identity][1], name=f"EPIC_CLAIM_{identity[0]}_{identity[1]}")
                            if self.interval_is_reached(button, interval=2):
                                self.device.click(button)
                                self.interval_reset(button, interval=2)
                                # Retain the task identity while its reward popup
                                # is delayed. Reordered rows never authorize a
                                # second reward before the first is confirmed.
                                pending_task = identity
                                continue
                if result is not None and self.appear_then_click(EPIC_PATH_TASK_CLOSE, interval=2):
                    continue
            if (result is None and pending_task is None and self.match_template_color(EPIC_PATH_CHECK)
                    and self.appear(EPIC_PATH_TASK_ENTRY)):
                # The grace period keeps the same label visible on a dimmed
                # button. A dimmed button alone could also be an overlay, so
                # require this account's complete countdown before retiring
                # this event's daily checks.
                if self.match_color(EPIC_PATH_TASK_ENTRY, threshold=30):
                    if self.interval_is_reached(EPIC_PATH_TASK_ENTRY, interval=2):
                        self.device.click(EPIC_PATH_TASK_ENTRY)
                        self.interval_reset(EPIC_PATH_TASK_ENTRY, interval=2)
                        continue
                elif countdown_retry.reached():
                    countdown_retry.reset()
                    if self._daily_tasks_closed(lang):
                        mark_activity_completed(self.config, self.activity_id, reason="daily_tasks_closed")
                        logger.info("LimitedActivity: epic daily tasks closed for the reward-only period")
                        return True
            if (result is None and pending_task is None
                    and not self.match_template_color(EPIC_PATH_DAILY_TASK_CHECK)
                    and self.match_template_luma(EPIC_PATH_TASK_CLOSE)
                    and self.match_color(EPIC_PATH_TASK_CLOSE)
                    and self.match_template_luma(EPIC_PATH_DAILY_TASK_CHECK, interval=2)):
                # A previous manual visit may have left the season tab open.
                # Its fixed close control must have its normal usable color:
                # luma alone (or the broad template-color tolerance) also
                # accepts this dark control under a reward/loading overlay.
                # Only the daily label is a navigation target; never process
                # season rows using the four-task daily completion contract.
                self.device.click(EPIC_PATH_DAILY_TASK_CHECK)
                continue
            if self.handle_network_error():
                continue
