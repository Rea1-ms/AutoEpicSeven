from copy import copy

from module.base.button import ClickButton
from module.base.timer import Timer
from module.logger import logger
from tasks.activity.assets.assets_activity_nil_winter import (
    NIL_WINTER_CHECK,
    NIL_WINTER_LOCKED,
    NIL_WINTER_READY,
    NIL_WINTER_RECEIVED,
    NIL_WINTER_STOCKING_RECEIVED,
)
from tasks.activity.navigation import ActivityNavigationMixin
from tasks.activity.scheduling import mark_activity_checked
from tasks.base.ui import UI

NIL_WINTER_TITLE = "共度温暖冬日"


class NilWinter(ActivityNavigationMixin, UI):
    """Collect earned leaves and stockings without entering the gift exchange."""

    def __init__(self, config, device=None, task=None, *, activity_id):
        super().__init__(config=config, device=device, task=task)
        self.activity_id = activity_id

    SLOTS = tuple((x, y) for y in (337, 448, 559) for x in (798, 888))

    def _rewards(self, locked, ready, *receipts):
        # The translucent tick has a different background in each column.
        # Only a receipt on the tapped card can settle that tap.
        image = self.device.image
        for index, (x, y) in enumerate(self.SLOTS):
            received = receipts[index % 2]
            locked.load_search((x + 12, y - 46, x + 43, y - 10))
            ready.load_search((x - 45, y - 43, x - 21, y - 19))
            received.load_search((x - 20, y - 18, x + 20, y + 18))
            if locked.match_template_color(image):
                yield 'locked'
            elif ready.match_template_color(image):
                yield 'ready'
            elif received.match_template_color(image):
                yield 'received'
            else:
                yield 'unknown'

    def run_claim(self, skip_first_screenshot=True, *, navigate=False) -> bool:
        """Check the selected tab within the calendar window bound by CommonActivityBatch.

        Pages:
            in: page_common_activity, winter tasks selected
            out: same tab after all currently available receipts, or current page on failure
        """
        if self.activity_window is None:
            raise ValueError('Nil Winter requires an active calendar entry')
        if navigate and not self.select_activity(NIL_WINTER_TITLE, NIL_WINTER_CHECK, skip_first_screenshot):
            return False
        markers = tuple(copy(asset.matched_button) for asset in
                        (NIL_WINTER_LOCKED, NIL_WINTER_READY, NIL_WINTER_RECEIVED, NIL_WINTER_STOCKING_RECEIVED))
        timeout = Timer(35).start()
        pending = None
        popup_seen = False
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            candidate = None
            if self.match_template_color(NIL_WINTER_CHECK):
                if not self._activity_in_window():
                    return True
                states = tuple(self._rewards(*markers))
                # A tap can settle several cards. Re-read every card, but do
                # not switch targets on a stale frame or a missing receipt.
                if pending is not None and states[pending] == 'received':
                    pending = None
                    popup_seen = False
                if 'unknown' not in states:
                    if pending is None and 'ready' not in states:
                        if 'locked' not in states and self._activity_in_window():
                            mark_activity_checked(self.config, self.activity_id)
                        return True
                    if pending is None:
                        candidate = states.index('ready')
                    elif not popup_seen and states[pending] == 'ready':
                        candidate = pending

            if timeout.reached():
                logger.warning(f'LimitedActivity: {self.activity_id} unconfirmed reward, slot={pending}')
                return False
            if candidate is not None:
                # Only the small top-left notification badge is a claim target.
                x, y = self.SLOTS[candidate]
                button = ClickButton((x - 36, y - 34, x - 29, y - 27), name=f'NIL_WINTER_CLAIM_{candidate}')
                if self.interval_is_reached(button, interval=2) and self._activity_in_window():
                    self.device.click(button)
                    self.interval_reset(button, interval=2)
                    pending = candidate
                    continue
            if self.handle_network_error():
                continue
            if pending is not None and self.handle_touch_to_close():
                popup_seen = True
                continue
