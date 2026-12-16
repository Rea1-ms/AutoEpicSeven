"""Claim completed daily missions in the English Epic Road event.

The task only presses a claim button on a row whose counter is complete and
whose English control reads like Claim/Receive. It never presses Go and never
opens the season or shop panes. If the page or any row cannot be read safely,
the dialog is left for the next check.
"""

import re

import module.config.server as server
from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_epic_path import EPIC_PATH_TASK_LIST
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.base.page import page_common_activity, page_main
from tasks.base.ui import UI
from tasks.epic_road_daily.assets.assets_epic_road_daily import (
    EPIC_ROAD_DAILY_TASK_CHECK,
    EPIC_ROAD_SIDEBAR_SELECTED,
    EPIC_ROAD_TASK_CLOSE,
    EPIC_ROAD_TASK_ENTRY,
)


class EpicRoadDaily(ActivityNavigationMixin, UI):
    """Read and claim the four English Epic Road daily missions."""

    CLAIM_FLOW_TIMEOUT_SECONDS = 60
    SETTLE_TIMEOUT_SECONDS = 10
    RETRY_CLICK_SECONDS = 4
    MAX_CLICK_ATTEMPTS = 3
    EVENT_SIDEBAR_KEYWORD = "Epic Road"
    DAILY_TASKS = frozenset(
        (("arena", 3), ("arena", 5), ("stamina", 100), ("stamina", 200))
    )
    ROW_AREAS = (
        (193, 189, 1098, 290),
        (193, 308, 1098, 410),
        (193, 427, 1098, 530),
        (193, 547, 1098, 650),
    )
    GO_LABELS = frozenset(("go", "goto", "move", "play"))
    CLAIM_PREFIXES = ("claim", "receive", "reward")
    RECEIVED_LABELS = frozenset(("received", "claimed", "done", "completed"))

    @staticmethod
    def _normalise_text(text: str) -> str:
        return "".join(text.lower().split())

    def _daily_rows(self, results):
        """Map each expected task to (state, clickable control area).

        The returned identity is (family, target): arena/3, arena/5,
        stamina/100 and stamina/200. Unknown rows make the whole read fail;
        partial OCR must never authorize a claim.
        """
        rows = {}
        for area in self.ROW_AREAS:
            _, top, _, bottom = area
            matches = [
                row
                for row in results
                if top <= row.box[1] and row.box[3] <= bottom
            ]
            label_parts = sorted(
                (row for row in matches if row.box[0] < 850),
                key=lambda row: (row.box[1], row.box[0]),
            )
            label = " ".join(row.ocr_text for row in label_parts)
            flat = self._normalise_text(label)
            counts = re.findall(r"\((\d+)\s*/\s*(\d+)\)", label)
            if not counts:
                counts = re.findall(r"\((\d+)/(\d+)\)", flat)
            if "playarena" in flat:
                family = "arena"
            elif "consumeenergy" in flat:
                family = "stamina"
            else:
                return None
            if not counts:
                return None
            current, total = map(int, counts[-1])
            identity = (family, total)
            if identity not in self.DAILY_TASKS or identity in rows:
                return None

            controls = [
                row
                for row in matches
                if row.box[0] >= 880 and row.score >= 0.8
            ]
            control_labels = [
                re.sub(r"[^a-z]", "", row.ocr_text.lower()) for row in controls
            ]
            control_area = (904, top + 16, 1080, bottom - 15)
            has_claim = any(
                text.startswith(self.CLAIM_PREFIXES) for text in control_labels
            )
            has_go = any(text in self.GO_LABELS for text in control_labels)
            has_received_text = any(
                text in self.RECEIVED_LABELS for text in control_labels
            )
            if current >= total and has_claim:
                state = "pending"
            elif current < total and has_go:
                state = "incomplete"
            elif current >= total and not has_go and (not control_labels or has_received_text):
                # A claimed row loses its text button and shows a check mark.
                state = "received"
            else:
                return None
            rows[identity] = (state, control_area)
        return rows if rows.keys() == self.DAILY_TASKS else None

    def _read_rows(self):
        ocr = Ocr(
            EPIC_PATH_TASK_LIST,
            lang=resolve_ocr_lang(self.config),
            name="EpicRoadDailyTasks",
        )
        results = ocr.detect_and_ocr(self.device.image)
        rows = self._daily_rows(results)
        if rows is None:
            logger.warning(
                "EpicRoadDaily: daily mission rows could not be read safely; retrying"
            )
        return rows

    def _open_daily_dialog(self) -> bool:
        timeout = Timer(self.SETTLE_TIMEOUT_SECONDS, count=20).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self.match_template_color(EPIC_ROAD_DAILY_TASK_CHECK):
                return True
            if self.appear_then_click(EPIC_ROAD_TASK_ENTRY, interval=1):
                continue
            if timeout.reached():
                return False

    def _close_daily_dialog(self) -> bool:
        timeout = Timer(8, count=16).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if not self.match_template_color(EPIC_ROAD_DAILY_TASK_CHECK):
                return True
            if self.appear_then_click(EPIC_ROAD_TASK_CLOSE, interval=1):
                continue
            if timeout.reached():
                logger.warning("EpicRoadDaily: task dialog did not close")
                return False

    def _claim_daily_rewards(self):
        """Return (success, all_four_tasks_received) while leaving the dialog open."""
        timeout = Timer(self.CLAIM_FLOW_TIMEOUT_SECONDS, count=180).start()
        pending = None
        click_attempts = 0
        click_timer = Timer(self.RETRY_CLICK_SECONDS, count=8).start()

        while 1:
            self.device.screenshot()
            if timeout.reached():
                logger.warning("EpicRoadDaily: daily reward flow timed out")
                return False, False

            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if not self.match_template_color(EPIC_ROAD_DAILY_TASK_CHECK):
                # A delayed transition or a popup can briefly hide the header.
                continue

            rows = self._read_rows()
            if rows is None:
                continue

            if pending is not None:
                state, _ = rows[pending]
                if state == "received":
                    logger.info(f"EpicRoadDaily: reward received for {pending}")
                    pending = None
                    click_attempts = 0
                    click_timer.reset()
                    continue
                if state == "pending" and click_timer.reached():
                    if click_attempts >= self.MAX_CLICK_ATTEMPTS:
                        logger.warning(
                            f"EpicRoadDaily: claim was not confirmed for {pending}"
                        )
                        return False, False
                    button = ClickButton(
                        rows[pending][1],
                        name=f"EPIC_ROAD_CLAIM_{pending[0]}_{pending[1]}",
                    )
                    self.device.click(button)
                    click_attempts += 1
                    click_timer.reset()
                elif state == "incomplete":
                    logger.warning(
                        f"EpicRoadDaily: task {pending} became incomplete while claiming"
                    )
                    return False, False
                continue

            candidates = [
                key for key, (state, _) in rows.items() if state == "pending"
            ]
            if candidates:
                identity = candidates[0]
                button = ClickButton(
                    rows[identity][1],
                    name=f"EPIC_ROAD_CLAIM_{identity[0]}_{identity[1]}",
                )
                self.device.click(button)
                pending = identity
                click_attempts = 1
                click_timer.reset()
                logger.info(f"EpicRoadDaily: clicked claim for {identity}")
                continue

            all_done = all(state == "received" for state, _ in rows.values())
            if not all_done:
                logger.info(
                    "EpicRoadDaily: daily missions still in progress: "
                    + ", ".join(
                        f"{family}/{total}={state}"
                        for (family, total), (state, _) in sorted(rows.items())
                    )
                )
            return True, all_done

    def run(self) -> bool:
        logger.hr("EpicRoadDaily", level=1)
        if server.lang != "global_en":
            logger.info(
                f"EpicRoadDaily: English client only, skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True
        if not getattr(self.config, "EpicRoadDaily_ClaimDailyRewards", True):
            logger.info("EpicRoadDaily: ClaimDailyRewards is disabled")
            self.config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        self.ui_goto(page_common_activity, skip_first_screenshot=True)
        if not self.select_activity(
            self.EVENT_SIDEBAR_KEYWORD, EPIC_ROAD_SIDEBAR_SELECTED
        ):
            logger.warning("EpicRoadDaily: could not open Epic Road")
            self.config.task_delay(minute=30)
            return False

        if not self._open_daily_dialog():
            logger.warning("EpicRoadDaily: could not open the daily mission dialog")
            self.config.task_delay(minute=30)
            return False

        success, all_done = self._claim_daily_rewards()
        self._close_daily_dialog()
        self.ui_goto(page_main, skip_first_screenshot=True)
        if not success:
            self.config.task_delay(minute=30)
            return False
        if all_done:
            self.config.task_delay(server_update=True)
        else:
            # Arena/Combat can finish the same event missions later today.
            self.config.task_delay(minute=60)
        return True
