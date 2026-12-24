import re

from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_royal_maid import (
    MAID_REWARD_AVAILABLE,
    MAID_REWARD_NOTICE,
    MAID_REWARD_RECEIVED,
    OCR_MAID_POINTS,
    ROYAL_MAID_CHECK,
)
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.base.page import page_common_activity
from tasks.base.ui import UI

ROYAL_MAID_TITLE = "王宫女仆的日常"


class RoyalMaid(ActivityNavigationMixin, UI):
    """Collect the earned point rewards on the selected Royal Maid page."""

    CLAIM_TIMEOUT = 35
    REWARD_CAP = 400
    # Keep both rewards of the last three tiers independent when verifying
    # receipts. The upper and lower cards share a threshold, not a receipt.
    REWARDS = (
        (50, 396, 480), (100, 506, 480), (150, 616, 480),
        (200, 726, 480), (250, 835, 480),
        (300, 945, 430), (300, 946, 530),
        (350, 1055, 430), (350, 1056, 530),
        (400, 1165, 430), (400, 1166, 530),
    )

    def __init__(self, config, device=None, task=None, activity_id="royal_maid_2026_11_26"):
        super().__init__(config=config, device=device, task=task)
        self.activity_id = activity_id

    def _reward_state(self, x, y):
        for asset, dx, dy, state in (
            (MAID_REWARD_RECEIVED, 0, 0, "received"),
            (MAID_REWARD_AVAILABLE, -36, -36, "available"),
        ):
            cx, cy = x + dx, y + dy
            search = (cx - 20, cy - 17, cx + 20, cy + 17)
            frame = next(asset.iter_buttons())
            original_search = frame.search
            try:
                frame.load_search(search)
                if self.match_template_color(asset):
                    if state == "received":
                        return state, None
                    # Click the small notification marker itself. The tile can
                    # show item details, and blank space may dismiss a popup.
                    left, top, right, bottom = frame.button
                    cx, cy = (left + right) // 2, (top + bottom) // 2
                    return state, ClickButton((cx - 3, cy - 3, cx + 4, cy + 4),
                                              name="MAID_CLAIM_ALL")
            finally:
                frame.load_search(original_search)
                frame.clear_offset()
        return None, None

    def run_claim(self, skip_first_screenshot=True, *, navigate=True) -> bool:
        """Claim all currently earned rewards with one tap and verify each receipt.

        Pages:
            in: any page, or the selected Royal Maid tab when navigate=False
            out: the same tab with its earned rewards received, or current page on failure
        """
        if navigate:
            self.ui_goto(page_common_activity, skip_first_screenshot=skip_first_screenshot)
            if not self.select_activity(ROYAL_MAID_TITLE, ROYAL_MAID_CHECK):
                return False
            skip_first_screenshot = True

        lang = self.config.Emulator_GameLanguage or "cn"
        ocr = Ocr(OCR_MAID_POINTS, lang="cn" if lang == "auto" else lang, name="RoyalMaidPoints")
        timeout = Timer(self.CLAIM_TIMEOUT).start()
        pending = None
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            candidate = None
            if self.match_template_color(ROYAL_MAID_CHECK):
                counter = re.fullmatch(r"\s*(\d+)\s*/\s*400\s*", ocr.ocr_single_line(self.device.image))
                points = int(counter[1]) if counter else None
                if points is not None and 0 <= points <= self.REWARD_CAP:
                    eligible = [self._reward_state(x, y) for tier, x, y in self.REWARDS if tier <= points]
                    states = [state for state, _ in eligible]
                    # One successful request claims every then-eligible slot.
                    # New points must not redirect its retry while those
                    # original receipts are still missing. An already-received
                    # page also finishes safely without a tap.
                    if pending is not None and len(states) >= pending[1] and all(
                        state == "received" for state in states[:pending[1]]
                    ):
                        pending = None
                    if pending is None and all(state == "received" for state in states):
                        # Progress spans the event. Receiving the currently
                        # earned rewards never records a daily completion.
                        return True
                    for index, (state, button) in enumerate(eligible):
                        if state == "available" and (pending is None or pending[0] == index):
                            candidate = index, len(states), button
                            break

            if timeout.reached():
                logger.warning(f"LimitedActivity: {self.activity_id} rewards could not be confirmed")
                return False
            if candidate is not None:
                index, count, button = candidate
                if self.interval_is_reached(button, interval=2):
                    self.device.click(button)
                    self.interval_reset(button, interval=2)
                    if pending is None:
                        pending = index, count
                    continue
            if self.handle_network_error():
                continue
            if self.appear_then_click(MAID_REWARD_NOTICE, interval=2):
                continue
            if pending is not None and self.handle_touch_to_close():
                continue
