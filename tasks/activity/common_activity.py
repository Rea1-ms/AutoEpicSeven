if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.activity.common_activity", "SpecialActivity",
             "打开常驻活动页，不执行活动领奖。", other_tasks=("LimitedActivity",))
    raise SystemExit(0)

from typing import ClassVar

from module.base.timer import Timer
from module.logger import logger
from module.ocr.ocr import OcrResultButton
from tasks.activity.assets.assets_activity_common import COMMON_ACTIVITY_LIST
from tasks.activity.assets.assets_activity_completion_record import (
    COMPLETION_RECORD_CHECK,
)
from tasks.activity.assets.assets_activity_epic_path import EPIC_PATH_CHECK
from tasks.activity.assets.assets_activity_nil_winter import NIL_WINTER_CHECK
from tasks.activity.assets.assets_activity_royal_maid import ROYAL_MAID_CHECK
from tasks.activity.assets.assets_activity_special_26_10_19 import SUPPORT_GATE_CHECK
from tasks.activity.completion_record import CompletionRecord
from tasks.activity.epic_path import EpicPath
from tasks.activity.navigation import ActivityListOcr, ActivityNavigationMixin
from tasks.activity.nil_winter import NIL_WINTER_TITLE, NilWinter
from tasks.activity.royal_maid import ROYAL_MAID_TITLE, RoyalMaid
from tasks.activity.scheduling import defer_missing_maid
from tasks.activity.support_reward import SupportReward
from tasks.base.page import page_common_activity
from tasks.base.ui import UI


class CommonActivityBatch(ActivityNavigationMixin, UI):
    """Handle visible pending events before moving the shared sidebar."""

    entered_activity_page = False
    ACTIVITIES: ClassVar[dict] = {
        "support_reward": ("应援任务", SUPPORT_GATE_CHECK, SupportReward),
        "completion_record": ("完成记录", COMPLETION_RECORD_CHECK, CompletionRecord),
        "epic_path": ("史诗之路", EPIC_PATH_CHECK, EpicPath),
        "royal_maid": (ROYAL_MAID_TITLE, ROYAL_MAID_CHECK, RoyalMaid),
        "nil_winter": (NIL_WINTER_TITLE, NIL_WINTER_CHECK, NilWinter),
    }

    @staticmethod
    def _has_live_event(pending) -> bool:
        return any(handler._activity_in_window() for _, _, handler in pending.values())

    def run(self, activities) -> bool:
        """Process enabled, unchecked calendar entries supplied by the entry.

        Pages:
            in: page_main, any
            out: page_common_activity after checks; current page on failure
        """
        self.entered_activity_page = False
        pending = {}
        for event in activities:
            keyword, selected, worker = self.ACTIVITIES[event.mode]
            handler = worker(self.config, device=self.device, activity_id=event.event_id)
            handler.activity_window = event
            pending[event.event_id] = (self._activity_text(keyword), selected, handler)

        # Probing the app and logging in can each outlast the last event.
        # A skipped visit must not schedule a return trip to the lobby.
        if not self._has_live_event(pending):
            return True
        if not self.device.app_is_running():
            from tasks.login.login import Login

            login = Login(self.config, device=self.device)
            if not self._has_live_event(pending):
                return True
            login.app_start()
        if not self._has_live_event(pending):
            return True
        self.ui_goto(page_common_activity, skip_first_screenshot=True)
        self.entered_activity_page = True
        success = self._run_pending(pending)
        if not success:
            self.config.task_delay(success=False)
        return success

    def _run_pending(self, pending, skip_first_screenshot=True) -> bool:
        lang = self.config.Emulator_GameLanguage
        if not lang or lang == "auto":
            lang = "cn"
        ocr = ActivityListOcr(COMMON_ACTIVITY_LIST, lang=lang, name="ActivityList")
        timeout = Timer(self.ACTIVITY_NAVIGATION_TIMEOUT_SECONDS, count=180).start()
        previous = None
        before_scroll = None
        search_later = True
        scrolls = 0
        clicked_id = None
        maid_id = next((key for key, (_, _, worker) in pending.items() if isinstance(worker, RoyalMaid)), None)
        # Prove absence with a stable sweep to both boundaries. A timeout,
        # a scroll budget or a fleeting sighting cannot retire a tab.
        reliable_sweep = True
        saw_exchange = False
        saw_maid = False
        list_wait = None

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            # Admission precedes login and the sidebar's stability check.
            # Expiry retires only this period, without writing a receipt.
            # Release a pending tap as well, or it blocks every remaining tab.
            for event_id, (_, _, handler) in tuple(pending.items()):
                if not handler._activity_in_window():
                    logger.info(f"LimitedActivity: window closed for {event_id}")
                    del pending[event_id]
                    if clicked_id == event_id:
                        clicked_id = previous = None
            if not pending:
                return True
            if self.ui_page_appear(page_common_activity):
                selected = [event_id for event_id, (_, button, _) in pending.items()
                            if self._activity_selected(button)]
                if len(selected) == 1 and clicked_id in (None, selected[0]):
                    event_id = selected[0]
                    logger.info(f"SpecialActivity: handle selected event {event_id}")
                    # These short child loops own their reward popups and return
                    # to a verified event page. They must not navigate the shared
                    # sidebar: the parent retains the sweep direction and budget.
                    handler = pending[event_id][2]
                    if handler._activity_in_window() and not handler.run_claim(navigate=False):
                        return False
                    # Local completion is separate from the daily record. Meirin
                    # with no available reward must leave this batch once, while
                    # remaining eligible for another check after later battles.
                    del pending[event_id]
                    if not pending:
                        return True
                    if maid_id in pending:
                        search_later = True
                        scrolls = 0
                        reliable_sweep = True
                        saw_exchange = False
                    clicked_id = None
                    previous = before_scroll = None
                    list_wait = None
                    timeout.reset()
                    continue

                if len(selected) <= 1:
                    rows = ocr.read(self.device.image, consecutive=previous is not None)
                    # Recognition can cross a deadline even with no matching
                    # row. Retire expired tabs above before counting this
                    # observation or scrolling for the remaining activities.
                    if any(not handler._activity_in_window() for _, _, handler in pending.values()):
                        skip_first_screenshot = True
                        continue
                    results = sorted(rows, key=lambda row: row.box[1])
                    matches = {
                        event_id: [row for row in results if keyword in self._activity_text(row.ocr_text)]
                        for event_id, (keyword, _, _) in pending.items()
                    }
                    visible = [event_id for event_id, rows in matches.items() if rows]
                    if maid_id in visible:
                        saw_maid = True
                    candidates = [event_id for event_id in visible if len(matches[event_id]) == 1]
                    if clicked_id is not None:
                        candidates = [clicked_id] if len(matches[clicked_id]) == 1 else []
                    target = min(candidates, key=lambda event_id: matches[event_id][0].box[1]) if candidates else None
                    observed = matches[target] if target is not None else results
                    signature = tuple((self._activity_text(row.ocr_text), tuple(row.box)) for row in observed)
                    stable = bool(signature) and self._activity_list_stable(previous, signature)
                    searching = not visible and clicked_id is None
                    can_scroll = searching and previous is not None
                    previous = signature
                    labels = {text for text, _ in signature if text}
                    if maid_id in pending and searching:
                        # A partial first read says nothing about coverage. Re-read
                        # it even on identical pixels and keep the last verified
                        # pre-swipe view for overlap checks. Moving now would turn
                        # a transient OCR miss into a gap for the entire sweep.
                        if len(labels) < 2:
                            previous = None
                        can_scroll = stable and len(labels) >= 2
                        if can_scroll:
                            list_wait = None
                        elif list_wait is None:
                            list_wait = Timer(8, count=3).start()
                        elif list_wait.reached():
                            logger.warning("LimitedActivity: could not verify a stable sidebar before scrolling")
                            return False

                    if target is not None and stable:
                        button = pending[target][1]
                        if self.interval_is_reached(button, interval=2):
                            destination = OcrResultButton(matches[target][0], matched_keyword=None)
                            if not pending[target][2]._activity_in_window():
                                skip_first_screenshot = True
                                continue
                            self.device.click(destination)
                            self.interval_reset(button, interval=2)
                            # A tap is not confirmation. Keep retrying this target
                            # until its selected marker arrives; never chase another
                            # visible tab or scroll during a delayed transition.
                            clicked_id = target
                            previous = None
                            continue
                    elif can_scroll and self.interval_is_reached(COMMON_ACTIVITY_LIST, interval=2):
                        limit = self.ACTIVITY_SCROLL_DOWN_LIMIT if search_later else self.ACTIVITY_SCROLL_UP_LIMIT
                        if maid_id in pending:
                            # A jump with no common row could skip the target.
                            overlap = not before_scroll or any(text in labels for text, _ in before_scroll)
                            reliable_sweep &= overlap
                            saw_exchange |= any("招领处" in text for text in labels)
                        if scrolls >= limit or self._activity_scroll_unchanged(before_scroll, signature):
                            reliable_sweep &= self._activity_list_stable(before_scroll, signature)
                            if not search_later:
                                if (maid_id in pending and len(pending) == 1 and reliable_sweep
                                        and saw_exchange and not saw_maid
                                        and defer_missing_maid(self.config, maid_id)):
                                    del pending[maid_id]
                                    return True
                                logger.warning(f"SpecialActivity: sidebar search exhausted, pending={list(pending)}")
                                return False
                            search_later = False
                            scrolls = 0
                            logger.info("SpecialActivity: reverse shared sidebar search toward earlier entries")
                        left, top, right, bottom = COMMON_ACTIVITY_LIST.area
                        x = (left + right) // 2
                        upper, lower = (x, top + 100), (x, bottom - 100)
                        start, end = (lower, upper) if search_later else (upper, lower)
                        # A positive interval check does not extend a period.
                        # Keep this observation for any still-active companion.
                        if not self._has_live_event(pending):
                            return True
                        self.device.swipe(start, end, duration=(0.3, 0.4))
                        self.interval_reset(COMMON_ACTIVITY_LIST, interval=2)
                        scrolls += 1
                        before_scroll = signature
                        previous = None
                        continue
                else:
                    previous = None
            else:
                previous = None

            if timeout.reached():
                logger.warning(f"SpecialActivity: sidebar navigation timeout, pending={list(pending)}")
                return False
            if self.handle_network_error():
                previous = None


def debug_step(config, device):
    task = CommonActivityBatch(config, device=device)
    task.ui_goto(page_common_activity, skip_first_screenshot=True)
