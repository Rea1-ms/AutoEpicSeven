import re
from copy import copy

from module.base.button import ClickButton
from module.base.timer import Timer
from module.base.utils import (
    area_in_area,
    area_limit,
    area_offset,
    color_similar,
    get_color,
    image_size,
)
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_epic_path import (
    EPIC_PATH_CHECK,
    EPIC_PATH_DAILY_TASK_CHECK,
    EPIC_PATH_REWARD_POPUP_CHECK,
    EPIC_PATH_TASK_CLOSE,
    EPIC_PATH_TASK_ENTRY,
    EPIC_PATH_TASK_LIST,
    EPIC_PATH_TASK_RECEIVED,
    OCR_EPIC_PATH_COUNTDOWN,
    OCR_EPIC_PATH_TASK,
)
from tasks.activity.calendar import active_activities
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.activity.scheduling import mark_activity_checked, mark_activity_completed
from tasks.base.page import page_common_activity
from tasks.base.ui import UI


class EpicPath(ActivityNavigationMixin, UI):
    """Collect the four daily tasks without opening the season or reward shop."""

    CLAIM_FLOW_TIMEOUT_SECONDS = 45
    DAILY_TASKS = frozenset((("arena", 3), ("arena", 5), ("stamina", 100), ("stamina", 200)))

    def __init__(self, config, device=None, task=None, activity_id="epic_path_2026_10_29"):
        super().__init__(config=config, device=device, task=task)
        self.activity_id = activity_id

    def _received_in_row(self, area):
        # Claimed tasks move below unfinished tasks and have a check icon,
        # not a text label. A different row's receipt must never authorize
        # completion of the currently read task. Keep the search local.
        marker = copy(EPIC_PATH_TASK_RECEIVED.matched_button)
        marker.load_search(area)
        return marker.match_template_color(self.device.image)

    def _daily_rows(self, results, offset=(0, 0)):
        rows = {}
        # The four captured label bands have different heights. Intersect
        # each with the receipt column before applying the dialog offset.
        column = EPIC_PATH_TASK_RECEIVED.search
        for frame in OCR_EPIC_PATH_TASK.buttons:
            task = copy(frame)
            task.load_offset(offset)
            label_area = area_offset(task.area, offset)
            band = (column[0], task.area[1], column[2], task.area[3])
            control_area = area_offset(area_limit(band, column), offset)
            label = "".join(row.ocr_text for row in results if area_in_area(row.box, label_area, threshold=0))
            label = "".join(label.split())
            count = re.search(r"(\d+)\s*/\s*(\d+)", label)
            family = "arena" if "竞技场" in label else "stamina" if "消耗行动力" in label else None
            if not count or family is None:
                return None
            current, total = map(int, count.groups())
            identity = (family, total)
            if identity not in self.DAILY_TASKS or identity in rows:
                return None
            controls = [row for row in results if row.score >= 0.85 and area_in_area(row.box, control_area, threshold=0)]
            texts = ["".join(row.ocr_text.split()) for row in controls]
            received = self._received_in_row(control_area)
            claim = any(text in ("领取", "领取奖励") for text in texts)
            if claim and not received and current >= total and "前往" not in texts:
                state = "pending"
            elif "前往" in texts and not claim and not received and current < total:
                state = "incomplete"
            elif received and current >= total and not claim and "前往" not in texts:
                state = "received"
            else:
                return None
            rows[identity] = (state, ClickButton(control_area, button=task.button, name=f"EPIC_CLAIM_{family}_{total}"))
        return rows if rows.keys() == self.DAILY_TASKS else None

    def _daily_tasks_closed(self, lang):
        area = area_offset(OCR_EPIC_PATH_COUNTDOWN.area, EPIC_PATH_CHECK.button_offset)
        if not area_in_area(area, (0, 0, *image_size(self.device.image)), threshold=0):
            return False
        countdown = Ocr(OCR_EPIC_PATH_COUNTDOWN, lang=lang, name="EpicPathCountdown").ocr_single_line(
            self.image_crop(area, copy=False), direct_ocr=True,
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
        # A direct visit has no batch to supply the period. Require the
        # same active event even when the caller already selected its tab.
        if self.activity_window is None:
            self.activity_window = next((event for event in active_activities(self.config, task="LimitedActivity")
                                         if event.event_id == self.activity_id and event.mode == "epic_path"), None)
        if self.activity_window is None or not self._activity_in_window():
            return True
        if navigate:
            self.ui_goto(page_common_activity, skip_first_screenshot=skip_first_screenshot)
            if not self.select_activity("史诗之路", EPIC_PATH_CHECK):
                return not self._activity_in_window()
            skip_first_screenshot = True
        else:
            if not skip_first_screenshot:
                self.device.screenshot()
                skip_first_screenshot = True
            if not self.match_template_color(EPIC_PATH_CHECK):
                return False
        lang = resolve_ocr_lang(self.config)
        task_list = copy(EPIC_PATH_TASK_LIST.matched_button)
        ocr = Ocr(task_list, lang=lang, name="EpicPathDailyTasks")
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

            at_event = pending_task is None and self.match_template_color(EPIC_PATH_CHECK)
            if at_event and not self._activity_in_window():
                logger.info("LimitedActivity: epic path window closed")
                return True
            if at_event and result is not None:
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
                # Only an outstanding request owns a popup after expiry.
                if reward_seen or self._activity_in_window():
                    self.handle_touch_to_close()
                continue
            if self.match_template_color(EPIC_PATH_DAILY_TASK_CHECK):
                offset = EPIC_PATH_DAILY_TASK_CHECK.button_offset
                task_list.area = area_offset(EPIC_PATH_TASK_LIST.area, offset)
                rows = self._daily_rows(ocr.detect_and_ocr(self.device.image), offset)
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
                            button = rows[identity][1]
                            if self.interval_is_reached(button, interval=2) and self._activity_in_window():
                                self.device.click(button)
                                self.interval_reset(button, interval=2)
                                # Retain the task identity while its reward popup
                                # is delayed. Reordered rows never authorize a
                                # second reward before the first is confirmed.
                                pending_task = identity
                                continue
                # OCR can span the cutoff. Finish an in-flight receipt
                # above, but never start or retry a claim after expiry.
                if pending_task is None and not self._activity_in_window():
                    result = False
                if result is not None and self.appear_then_click(EPIC_PATH_TASK_CLOSE, interval=2):
                    continue
            if at_event and result is None and self.appear(EPIC_PATH_TASK_ENTRY):
                # The grace period keeps the same label visible on a dimmed
                # button. A dimmed button alone could also be an overlay, so
                # require this account's complete countdown before retiring
                # this event's daily checks.
                entry = area_offset(EPIC_PATH_TASK_ENTRY.area, EPIC_PATH_TASK_ENTRY.button_offset)
                if color_similar(get_color(self.device.image, entry), EPIC_PATH_TASK_ENTRY.color, threshold=30):
                    if self.interval_is_reached(EPIC_PATH_TASK_ENTRY, interval=2) and self._activity_in_window():
                        self.device.click(EPIC_PATH_TASK_ENTRY)
                        self.interval_reset(EPIC_PATH_TASK_ENTRY, interval=2)
                        continue
                elif countdown_retry.reached():
                    countdown_retry.reset()
                    if self._daily_tasks_closed(lang):
                        if not self._activity_in_window():
                            return True
                        mark_activity_completed(self.config, self.activity_id, reason="daily_tasks_closed")
                        logger.info("LimitedActivity: epic daily tasks closed for the reward-only period")
                        return True
            if (result is None and pending_task is None
                    and not self.match_template_color(EPIC_PATH_DAILY_TASK_CHECK)
                    and self.match_template_color(EPIC_PATH_TASK_CLOSE, threshold=10)
                    and self.match_template_luma(EPIC_PATH_DAILY_TASK_CHECK, interval=2)):
                # A previous manual visit may have left the season tab open.
                # Its fixed close control must have its normal usable color:
                # luma alone (or the broad template-color tolerance) also
                # accepts this dark control under a reward/loading overlay.
                # Only the daily label is a navigation target; never process
                # season rows using the four-task daily completion contract.
                if self._activity_in_window():
                    self.device.click(EPIC_PATH_DAILY_TASK_CHECK)
                else:
                    self.appear_then_click(EPIC_PATH_TASK_CLOSE, interval=2)
                continue
            if self.handle_network_error():
                continue
