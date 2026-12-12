if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.redeem_code.redeem_code", "RedeemCode",
             "打开国服兑换码表单，不填写或提交兑换码。")
    raise SystemExit(0)

from enum import Enum

import numpy as np

from module.base.decorator import cached_property
from module.base.timer import Timer
from module.config.server import is_cn_server
from module.game_info.catalog import aware_time
from module.game_info.redeem_codes import load_redeem_codes
from module.logger import logger
from module.ocr.ocr import Ocr, OcrResultButton
from tasks.activity.assets.assets_activity_common import COMMON_ACTIVITY_LIST
from tasks.base.page import page_common_activity, page_main
from tasks.base.ui import UI
from tasks.redeem_code.assets.assets_redeem_code import (
    OCR_REDEEM_CODE,
    OCR_REDEEM_RESULT,
    REDEEM_ACTIVITY_HEADER,
    REDEEM_FORM,
    REDEEM_INPUT,
    REDEEM_NOT_FOUND,
    REDEEM_RESULT_CLOSE,
    REDEEM_SUBMIT,
    REDEEM_SUCCESS,
    REDEEM_TAB,
    REDEEM_WEB_CLOSE,
    REDEEM_WEB_MENU,
    REDEEM_WEB_OPEN,
)


class RedeemResult(str, Enum):
    SUCCESS = "success"
    ALREADY_REDEEMED = "already_redeemed"
    NOT_FOUND = "not_found"


ALREADY_REDEEMED_MESSAGES = frozenset({
    "礼包码已兑换", "该礼包码已兑换", "已兑换过该礼包码", "您已兑换过该礼包码",
    "礼包码已领取", "该礼包码已领取", "已领取过该礼包码", "您已领取过该礼包码",
    "礼包码已使用",
})


class RedeemInputOcr(Ocr):
    def pre_process(self, image):
        # The input fills most of the panel width. The recognizer truncates
        # short codes when it resizes that much white space with the text.
        y, x = np.where(np.max(image, axis=2) < 180)
        if not x.size:
            return image
        return image[max(0, y.min() - 5):y.max() + 6, max(0, x.min() - 5):x.max() + 6]

    def after_process(self, result):
        # The default normalizer would shorten a code that starts with "UID".
        return result


class RedeemCode(UI):
    """Redeem currently active official codes through the CN activity panel."""

    TASK_NAME = "RedeemCode"

    @cached_property
    def activity_ocr(self):
        return Ocr(COMMON_ACTIVITY_LIST, lang="cn", name="RedeemActivityList")

    @cached_property
    def code_ocr(self):
        return RedeemInputOcr(OCR_REDEEM_CODE, lang="en")

    @cached_property
    def result_ocr(self):
        return Ocr(OCR_REDEEM_RESULT, lang="cn")

    def _in_web_panel(self) -> bool:
        return self.appear(REDEEM_FORM) or self.appear(REDEEM_WEB_MENU)

    def _open_form(self, skip_first_screenshot=True) -> bool:
        """Open the redemption tab from the native activity or the web menu.

        Pages:
            in: page_common_activity or REDEEM_WEB_MENU
            out: REDEEM_FORM
        """
        left_swipe = Timer(2)
        right_swipe = Timer(2)
        left_swipes = 0
        right_swipes = 0
        for image in self.loop(skip_first=skip_first_screenshot, timeout=45):
            if self.appear(REDEEM_FORM):
                return True

            if self.appear(REDEEM_WEB_MENU):
                if self.appear(REDEEM_TAB):
                    if self.appear_then_click(REDEEM_TAB, interval=2):
                        continue
                elif right_swipes < 6 and right_swipe.reached():
                    if right_swipes < 2:
                        self.device.swipe((1140, 451), (1140, 628))
                    else:
                        self.device.swipe((1140, 628), (1140, 451))
                    right_swipe.reset()
                    right_swipes += 1
                    continue
            elif self.appear(REDEEM_ACTIVITY_HEADER):
                if self.appear(REDEEM_WEB_OPEN):
                    if self.appear_then_click(REDEEM_WEB_OPEN, interval=3):
                        continue
                elif left_swipe.reached():
                    left_swipe.reset()
                    rows = self.activity_ocr.detect_and_ocr(image)
                    matching = [row for row in rows if "".join(row.ocr_text.split()) == "更多精彩活动"]
                    if len(matching) == 1:
                        self.device.click(OcrResultButton(matching[0], matched_keyword=None))
                        continue
                    if left_swipes < 4:
                        self.device.swipe((127, 152), (127, 610))
                        left_swipes += 1
                        continue

            if self.handle_network_error():
                return False
        logger.warning("RedeemCode: timed out opening the redemption form")
        return False

    def _keyboard_shown(self) -> bool:
        state = self.device.u2.shell(["dumpsys", "input_method"])
        return "mInputShown=true" in state.output.split()

    def _replace_input(self, code: str) -> bool:
        keyboard = self.device.u2
        field = keyboard(className="android.widget.EditText", focused=True)
        if field.exists and field.set_text(code, timeout=0):
            if self._keyboard_shown():
                keyboard.press("back")
            return True

        # A web field may be absent from the accessibility tree. Only type
        # through the IME when Android confirms the keyboard is open.
        if not self._keyboard_shown():
            return False
        previous_ime = keyboard.current_ime()
        try:
            keyboard.send_keys(code, clear=True)
        finally:
            try:
                # send_keys may already have hidden the keyboard. Another
                # Back in that state would close the redemption page itself.
                if self._keyboard_shown():
                    keyboard.press("back")
            finally:
                if previous_ime and previous_ime != "null" and keyboard.current_ime() != previous_ime:
                    keyboard.shell(["ime", "set", previous_ime])
        return True

    def _redeem_result(self, *, read_text=True) -> RedeemResult | None:
        if self.appear(REDEEM_SUCCESS, similarity=0.95):
            return RedeemResult.SUCCESS
        if self.appear(REDEEM_NOT_FOUND, similarity=0.95):
            return RedeemResult.NOT_FOUND
        if not read_text:
            return None
        text = "".join(self.result_ocr.ocr_single_line(self.device.image).split()).rstrip("。.!！")
        if text in ALREADY_REDEEMED_MESSAGES:
            return RedeemResult.ALREADY_REDEEMED
        return None

    def _redeem(self, code: str, cooldown: Timer, skip_first_screenshot=True) -> RedeemResult | None:
        """Submit one verified field value and wait for its result.

        Pages:
            in: REDEEM_FORM, may have a previous result popup
            out: REDEEM_FORM with the new result popup on confirmed outcomes
        """
        focus_pending = False
        input_attempts = 0
        entered = False
        submit_timeout = Timer(15)
        input_timeout = Timer(25).start()
        input_settle = Timer(1)
        focus_retry = Timer(3)
        poll_input = Timer(0.35)
        poll_result = Timer(1)
        last_input = last_result = None
        value = ""
        for image in self.loop(skip_first=skip_first_screenshot):
            in_form = self.appear(REDEEM_FORM)
            popup = in_form and self.appear(REDEEM_RESULT_CLOSE)
            if submit_timeout.started():
                if popup:
                    # The background may keep animating behind the popup. Only
                    # changes to its message can turn an unknown reply into a
                    # confirmed result. Never carry a sample to the next code.
                    pixels = self.image_crop(OCR_REDEEM_RESULT, copy=False).tobytes()
                    if pixels != last_result:
                        # Known templates can finish on the first changed
                        # frame even while OCR of an animating label is gated.
                        read_text = poll_result.reached()
                        result = self._redeem_result(read_text=read_text)
                        if result is not None:
                            return result
                        if read_text:
                            last_result = pixels
                            poll_result.reset()
                else:
                    last_result = None
                    poll_result.clear()
                # A missed or delayed response is ambiguous. Keep the code
                # pending without clicking submit again during this run.
                if submit_timeout.reached():
                    logger.warning(f"RedeemCode: no confirmed result for {code}")
                    return None
            elif input_timeout.reached():
                logger.warning(f"RedeemCode: could not verify input for {code}")
                return None
            elif popup:
                # A popup left over from a previous code or an interrupted run
                # cannot confirm this code. Close it before entering any text.
                entered = focus_pending = False
                if self.appear_then_click(REDEEM_RESULT_CLOSE, interval=2):
                    continue
            else:
                # The keyboard may move the form off its usual coordinates.
                # Check focus on fresh frames after tapping the verified input.
                if focus_pending and (in_form or self.appear(REDEEM_WEB_MENU)) and self._replace_input(code):
                    entered = True
                    focus_pending = False
                    input_attempts += 1
                    input_timeout.reset()
                    input_settle.reset()
                    last_input = None
                    poll_input.clear()
                    continue
                if in_form and self.appear(REDEEM_SUBMIT) and self.appear(REDEEM_INPUT):
                    if entered and cooldown.reached() and poll_input.reached():
                        # Verify the current field when submission is possible.
                        # A blinking caret may be read as a trailing '|'. Wait
                        # for the clean frame instead of stripping a character
                        # or typing the code again. In particular I and 1 are
                        # valid characters and must match exactly.
                        pixels = self.image_crop(OCR_REDEEM_CODE, copy=False).tobytes()
                        if pixels != last_input:
                            value = self.code_ocr.ocr_single_line(image).strip()
                            last_input = pixels
                            poll_input.reset()
                            if value == code:
                                self.device.click(REDEEM_SUBMIT)
                                cooldown.reset()
                                submit_timeout.start()
                                continue
                        if value != code + "|" and input_settle.reached() and input_attempts < 2:
                            entered = False
                    if not entered and (not focus_pending or focus_retry.reached()) and input_attempts < 2:
                        self.device.click(REDEEM_INPUT)
                        focus_pending = True
                        focus_retry.reset()
                        continue

            if self.handle_network_error():
                return None

    def _close_web_panel(self, skip_first_screenshot=True) -> bool:
        """Close the local result and web panel before shared navigation.

        Pages:
            in: REDEEM_WEB_MENU, REDEEM_FORM, or native activity
            out: page_common_activity or page_main
        """
        for _ in self.loop(skip_first=skip_first_screenshot, timeout=15):
            if self.appear(REDEEM_ACTIVITY_HEADER) or self.ui_page_appear(page_main):
                return True
            if self._in_web_panel():
                if self.appear(REDEEM_RESULT_CLOSE):
                    if self.appear_then_click(REDEEM_RESULT_CLOSE, interval=2):
                        continue
                elif self.appear_then_click(REDEEM_WEB_CLOSE, interval=2):
                    continue
            if self.handle_network_error():
                continue
        logger.warning("RedeemCode: timed out closing the activity panel")
        return False

    def run(self) -> bool:
        logger.hr("RedeemCode", level=1)
        config = self.task_config
        if not is_cn_server(config.Game.PackageName):
            config.task_delay(server_update=True)
            return True

        try:
            codes = load_redeem_codes()
        except (OSError, TypeError, ValueError) as exc:
            logger.warning(f"RedeemCode: could not load the official code list: {exc}")
            config.task_delay(success=False)
            return False

        results = config.read_receipt("RedeemCodeRuntime", "Results", default={})
        pending = [row for row in codes if row.needs_redemption(results)]
        if not pending:
            logger.info("RedeemCode: no unprocessed CN code")
            config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()
        self.device.screenshot()
        if not self._in_web_panel() and not self.appear(REDEEM_ACTIVITY_HEADER):
            self.ui_goto(page_common_activity)

        success = self._open_form()
        if success:
            cooldown = Timer(5)
            for row in pending:
                if row.expires_at <= aware_time():
                    continue
                # The player can mark a code while the worker is opening the
                # form or redeeming an earlier code in the same list.
                if not row.needs_redemption(config.read_receipt("RedeemCodeRuntime", "Results", default={})):
                    continue
                result = self._redeem(row.code, cooldown)
                if result is None:
                    success = False
                    if self.appear(REDEEM_RESULT_CLOSE):
                        # The next code can clear this known popup safely.
                        # A timeout with no popup leaves the response in flight.
                        continue
                    break
                logger.info(f"RedeemCode: {row.code}: {result.value}")
                config.write_receipt(
                    "RedeemCodeRuntime", "Results", (row.code,),
                    {"status": result.value, "checked_at": aware_time().isoformat()},
                    merge=True,
                )

        if self._close_web_panel():
            self.ui_goto(page_main)
        else:
            success = False
        if success:
            config.task_delay(server_update=True)
        else:
            config.task_delay(success=False)
        return success


def debug_step(config, device):
    if not is_cn_server(config.Emulator_PackageName):
        raise SystemExit("兑换码表单仅支持国服")
    task = RedeemCode(config, device=device)
    task.ui_goto(page_common_activity, skip_first_screenshot=True)
    if not task._open_form():
        raise SystemExit("未能打开兑换码表单")
