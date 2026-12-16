from module.base.button import ClickButton
from module.base.timer import Timer
from module.config import server
from module.logger import logger
from tasks.base.assets.assets_base_page import BACK
from tasks.base.page import page_knights_weekly_task
from tasks.knights.assets.assets_knights_activity_weekly_task import RECEIVE
from tasks.knights.assets.assets_knights_activity_weekly_task_entry import (
    WEEKLY_TASK_CHECK,
    WEEKLY_TASK_GO,
)
from tasks.knights.assets.assets_knights_activity_weekly_task_weekly_points import (
    WEEKLY_POINTS_1,
    WEEKLY_POINTS_2,
    WEEKLY_POINTS_3,
    WEEKLY_POINTS_4,
)


class KnightsWeeklyTaskMixin:
    WEEKLY_TASK_ENTRY_TIMEOUT_SECONDS = 20
    WEEKLY_TASK_ENTRY_CLICK_INTERVAL_SECONDS = 1.2
    RECEIVE_MATCH_THRESHOLD = 40
    RECEIVE_CLICK_INTERVAL_SECONDS = 0.8
    WEEKLY_TASK_TIMEOUT_SECONDS = 30
    WEEKLY_TASK_DONE_CONFIRM_SECONDS = 1.5
    WEEKLY_POINTS_ACTION = "knights_WEEKLY_POINTS_ACTION"
    WEEKLY_POINTS_CLICK_INTERVAL_SECONDS = 1
    WEEKLY_POINTS_LUMA_SIMILARITY = 0.8
    WEEKLY_POINTS_COLOR_THRESHOLD = 30
    WEEKLY_GO_ROW_CENTERS = (313, 443, 574)
    WEEKLY_POINTS_BUTTONS = (
        WEEKLY_POINTS_1,
        WEEKLY_POINTS_2,
        WEEKLY_POINTS_3,
        WEEKLY_POINTS_4,
    )

    def _enter_weekly_task(self, skip_first_screenshot=True) -> bool:
        """Navigate directly from the current activity tab when possible.

        Pages:
            in: a registered game page.
            out: page_knights_weekly_task.
        """
        logger.info("Knights: enter weekly task")
        self.ui_goto(page_knights_weekly_task, skip_first_screenshot=skip_first_screenshot)
        return True

    @staticmethod
    def _button_top(button: ClickButton) -> int:
        return button.area[1]

    def _find_receive_buttons(self) -> list[ClickButton]:
        buttons = RECEIVE.match_multi_template(self.device.image, threshold=self.RECEIVE_MATCH_THRESHOLD)
        if not buttons:
            return []
        buttons.sort(key=self._button_top)
        return buttons

    def _get_ready_weekly_points_button(self, interval=0):
        if interval and not self.interval_is_reached(self.WEEKLY_POINTS_ACTION, interval=interval):
            return None

        for button in self.WEEKLY_POINTS_BUTTONS:
            self.device.stuck_record_add(button)
            if button.match_template_color(
                self.device.image,
                similarity=self.WEEKLY_POINTS_LUMA_SIMILARITY,
                threshold=self.WEEKLY_POINTS_COLOR_THRESHOLD,
            ):
                if interval:
                    self.interval_reset(self.WEEKLY_POINTS_ACTION, interval=interval)
                return button

        return None

    def run_weekly_task(self, skip_first_screenshot=True) -> bool:
        logger.hr("Knights Weekly Task", level=2)

        if not self._enter_weekly_task(skip_first_screenshot=skip_first_screenshot):
            return False

        timeout = Timer(self.WEEKLY_TASK_TIMEOUT_SECONDS, count=90).start()
        no_receive_confirm = Timer(self.WEEKLY_TASK_DONE_CONFIRM_SECONDS, count=4).start()
        wait_touch_timeout = Timer(2, count=6)
        wait_touch_close = False

        self.interval_clear(RECEIVE, interval=self.RECEIVE_CLICK_INTERVAL_SECONDS)

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Knights weekly task receive phase timeout")
                return False

            if wait_touch_close:
                if self.handle_touch_to_close(interval=0.5):
                    wait_touch_close = False
                    timeout.reset()
                    continue
                if wait_touch_timeout.reached():
                    wait_touch_close = False
                else:
                    continue

            if self.handle_touch_to_close(interval=0.5):
                timeout.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                continue

            receive_buttons = self._find_receive_buttons()
            if receive_buttons:
                if not self.interval_is_reached(RECEIVE, interval=self.RECEIVE_CLICK_INTERVAL_SECONDS):
                    continue
                self.device.click(receive_buttons[0])
                self.interval_reset(RECEIVE, interval=self.RECEIVE_CLICK_INTERVAL_SECONDS)
                wait_touch_close = True
                wait_touch_timeout.reset()
                timeout.reset()
                no_receive_confirm.reset()
                continue

            if no_receive_confirm.reached():
                logger.info("Knights weekly task: receive phase done")
                break

        timeout.reset()
        no_points_confirm = Timer(self.WEEKLY_TASK_DONE_CONFIRM_SECONDS, count=4).start()
        self.interval_clear(self.WEEKLY_POINTS_ACTION, interval=self.WEEKLY_POINTS_CLICK_INTERVAL_SECONDS)

        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning("Knights weekly task points phase timeout")
                return False

            if self.handle_touch_to_close(interval=0.5):
                timeout.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                continue

            ready_button = self._get_ready_weekly_points_button(interval=self.WEEKLY_POINTS_CLICK_INTERVAL_SECONDS)
            if ready_button is not None:
                logger.info(f"Knights weekly task: claim weekly points via {ready_button.name}")
                self.device.click(ready_button)
                timeout.reset()
                no_points_confirm.reset()
                continue

            if no_points_confirm.reached():
                logger.info("Knights weekly task points phase done")
                return self._visit_weekly_mission_goals()

    def _weekly_go_buttons(self) -> list:
        buttons = WEEKLY_TASK_GO.match_multi_template(
            self.device.image, similarity=0.85
        )
        buttons.sort(key=self._button_top)
        return buttons

    def _weekly_go_row(self, button) -> int:
        center = (button.area[1] + button.area[3]) // 2
        return min(
            range(len(self.WEEKLY_GO_ROW_CENTERS)),
            key=lambda index: abs(center - self.WEEKLY_GO_ROW_CENTERS[index]),
        )

    def _wait_weekly_go_destination(self):
        settle = Timer(1.5, count=15).start()
        while not settle.reached():
            self.device.screenshot()
        timeout = Timer(6, count=24).start()
        while 1:
            self.device.screenshot()
            if self.appear(WEEKLY_TASK_CHECK):
                return
            if self.handle_touch_to_close(interval=0.5):
                timeout.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                continue
            if timeout.reached():
                return

    def _visit_weekly_mission_goals(self) -> bool:
        """Open each incomplete weekly objective using the English Go button.

        Guild Check-In is credited on entering the guild; Aid is already
        handled by the support flow; Collect Weapons opens Hunt, whose progress
        comes from the normal Combat task.
        """
        if server.lang != "global_en":
            return True
        visited = set()
        for _ in range(len(self.WEEKLY_GO_ROW_CENTERS)):
            self.device.screenshot()
            if not self.appear(WEEKLY_TASK_CHECK):
                if not self._enter_weekly_task(skip_first_screenshot=True):
                    return False
                continue
            buttons = [
                button for button in self._weekly_go_buttons()
                if self._weekly_go_row(button) not in visited
            ]
            if not buttons:
                break
            button = buttons[0]
            row = self._weekly_go_row(button)
            visited.add(row)
            logger.info(f"Knights weekly task: open objective row {row + 1}")
            self.device.click(button)
            self._wait_weekly_go_destination()
            if (
                row == len(self.WEEKLY_GO_ROW_CENTERS) - 1
                and not self.appear(WEEKLY_TASK_CHECK)
            ):
                # Collect Weapons opens the Hunt stage list, which is outside
                # the guild page graph. One Back reaches the combat hub and a
                # second returns to the lobby; the scheduler then returns to
                # Guild home through the normal route.
                for _ in range(2):
                    self.device.click(BACK)
                    settle = Timer(1.2, count=12).start()
                    while not settle.reached():
                        self.device.screenshot()
                break
            self._enter_weekly_task(skip_first_screenshot=True)
        return True
