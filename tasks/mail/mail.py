"""
Epic Seven expiring mail collection task.

Flow:
    main -> mail -> sort by remaining time ascending -> claim mails within threshold -> main

Pages:
    in: page_main, page_mail
    out: page_main
"""
if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.mail.mail", "Mail",
             "进入邮箱，停在收件箱，不领取邮件。")
    raise SystemExit(0)

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

import module.config.server as server
from module.base.timer import Timer
from module.exception import ScriptError
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import OcrWhiteLetterOnComplexBackground
from tasks.base.page import page_mail, page_main
from tasks.base.ui import UI
from tasks.gacha.assets.assets_gacha import (
    SUMMON_FREE_CONTINUE,
    SUMMON_NEW,
    SUMMON_NEXT_PAGE,
    SUMMON_RESULT_BACK,
    SUMMON_SKIP,
)
from tasks.mail.assets.assets_mail import (
    GOTO_LINK,
    OCR_REMAINING_MAIL,
    OCR_REMAINING_TIME,
    POPUP_WINDOW,
    PREVIEW_LINK_CLOSE,
    RECEIVE,
    RECEIVE_CONFIRM,
    RECEIVE_CONFIRM_LINK,
    REMAINING_TIME_ASCENDING,
    REMAINING_TIME_DESCENDING,
    REMAINING_TIME_UNSELECTED,
    SORTING_CRITERIA,
)


@dataclass
class MailRemainingState:
    raw_text: str
    normalized_text: str
    unit: str | None = None
    value: int | None = None
    valid: bool = False
    unlimited: bool = False

    def __str__(self) -> str:
        if self.unlimited:
            return f"{self.raw_text} (unlimited)"
        if not self.valid:
            return f"{self.raw_text} (invalid)"
        return f"{self.raw_text} ({self.value}{self.unit})"


@dataclass
class MailRemainingCountState:
    raw_text: str
    normalized_text: str
    value: int | None = None
    valid: bool = False

    def __str__(self) -> str:
        if not self.valid:
            return f"{self.raw_text} (invalid)"
        return f"{self.raw_text} ({self.value})"


class OcrMailRemainingTime(OcrWhiteLetterOnComplexBackground):
    def after_process(self, result):
        result = super().after_process(result)
        result = result.replace(" ", "")
        result = result.replace("剩余", "")
        result = result.replace("剩", "")
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1")
        result = result.replace("小時", "小时")
        result = result.replace("分鐘", "分钟")
        result = re.sub(r"(\d{1,3})时(?!间|辰)", r"\1小时", result)
        result = re.sub(r"(\d{1,3})分(?!钟)", r"\1分钟", result)
        result = re.sub(r"(\d{1,3})\s*days?", r"\1d", result, flags=re.IGNORECASE)
        result = re.sub(r"(\d{1,3})\s*hours?", r"\1h", result, flags=re.IGNORECASE)
        result = re.sub(r"(\d{1,3})\s*minutes?", r"\1m", result, flags=re.IGNORECASE)
        result = re.sub(r"(\d{1,3})\s*seconds?", r"\1s", result, flags=re.IGNORECASE)
        return result


class OcrMailRemainingCount(OcrWhiteLetterOnComplexBackground):
    def after_process(self, result):
        result = super().after_process(result)
        result = result.replace(" ", "")
        result = result.replace("剩余", "")
        result = result.replace("剩", "")
        result = result.replace("封", "")
        result = result.replace("件", "")
        result = result.replace("／", "/")
        result = result.replace("O", "0").replace("o", "0")
        result = result.replace("I", "1").replace("l", "1").replace("|", "1")
        return result


class Mail(UI):
    TASK_NAME = 'Mail'

    SORT_TIMEOUT_SECONDS = 20
    RECEIVE_FLOW_TIMEOUT_SECONDS = 45
    RECEIVE_DONE_CONFIRM_SECONDS = 1.5
    RECEIVE_POPUP_IDLE_SECONDS = 6
    CLICK_INTERVAL_SECONDS = 1
    NEXT_DAY_CHECK_DELAY = timedelta(hours=23, minutes=55)
    SAME_DAY_COARSE_CHECK = timedelta(hours=12)
    SAME_DAY_MEDIUM_CHECK = timedelta(hours=6)
    SAME_DAY_SHORT_CHECK = timedelta(hours=3)
    SAME_DAY_FINE_CHECK = timedelta(hours=1)
    SAME_DAY_LAST_MILE_CHECK = timedelta(minutes=20)
    SAME_LABEL_RECORD_VALIDITY = timedelta(days=3)
    SAME_LABEL_FINE_BOUNDARY = timedelta(hours=18)
    SAME_LABEL_SHORT_BOUNDARY = timedelta(hours=12)
    SAME_LABEL_MEDIUM_BOUNDARY = timedelta(hours=6)

    def _clear_click_history_after_claim_progress(self) -> None:
        """
        Clear anti-loop click history after one mail is confirmed collected.

        Mail can legitimately click RECEIVE many times in succession when a
        large batch of expiring mails stacks at the top. Once one claim is
        confirmed and the mailbox advances, these repeated RECEIVE clicks are
        expected progress rather than a dead loop. Reset click history here so
        the next mail starts from a clean baseline.
        """
        self.device.click_record_clear()

    def _ocr_lang(self) -> str:
        return resolve_ocr_lang(self.config)

    def _mail_threshold(self) -> str:
        return self.task_config.Mail.CollectWithin

    @staticmethod
    def _button_available(button) -> bool:
        for trial in (server.lang, "share", "cn"):
            if trial not in button.data_buttons:
                continue
            assets = button.data_buttons[trial]
            if assets is None:
                continue
            if isinstance(assets, list):
                if assets:
                    return True
                continue
            return True
        return False

    @staticmethod
    def _mail_has_link_asset() -> bool:
        return any(True for _ in GOTO_LINK.iter_buttons())

    @staticmethod
    def _skip_goto_link_recognition() -> bool:
        return not Mail._button_available(GOTO_LINK)

    def _record_remaining_observation(self, normalized_text: str, now: datetime | None = None) -> None:
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
        config = self.task_config
        last_text = config.Mail.LastRemainingText
        last_since = config.Mail.LastRemainingSince.astimezone(timezone.utc)

        if (
            normalized_text
            and normalized_text == last_text
            and now >= last_since
            and now - last_since <= self.SAME_LABEL_RECORD_VALIDITY
        ):
            same_since = last_since.replace(microsecond=0)
        else:
            same_since = now

        with config.batch_set():
            config.Mail.LastCheckAt = now
            config.Mail.LastRemainingText = normalized_text
            config.Mail.LastRemainingSince = same_since

    def _clear_remaining_observation(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        config = self.task_config
        with config.batch_set():
            config.Mail.LastCheckAt = now
            config.Mail.LastRemainingText = ""
            config.Mail.LastRemainingSince = now

    def _same_label_age(self, normalized_text: str, now: datetime | None = None) -> timedelta | None:
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
        mail = self.task_config.Mail
        if normalized_text != mail.LastRemainingText:
            return None
        last_since = mail.LastRemainingSince.astimezone(timezone.utc)
        if last_since > now:
            return None
        age = now - last_since
        if age > self.SAME_LABEL_RECORD_VALIDITY:
            return None
        return age

    def _enter_mail(self, skip_first_screenshot=True) -> bool:
        logger.info("Mail: enter mailbox")
        self.ui_goto(page_mail, skip_first_screenshot=skip_first_screenshot)
        return True

    def _receive_available(self, interval=0) -> bool:
        return self.appear(RECEIVE, interval=interval)

    def _ensure_remaining_time_ascending(self, skip_first_screenshot=True) -> bool:
        logger.info("Mail: ensure sorting is remaining time ascending")
        timeout = Timer(self.SORT_TIMEOUT_SECONDS, count=60).start()

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Mail: sorting setup timeout")
                return False

            if self.appear(REMAINING_TIME_ASCENDING):
                logger.info("Mail: sorting already set to remaining time ascending")
                self.device.click(SORTING_CRITERIA)
                return True

            if self.appear(REMAINING_TIME_DESCENDING):
                logger.info("Mail: switch remaining time from descending to ascending")
                self.device.click(REMAINING_TIME_DESCENDING)
                timeout.reset()
                continue

            if self.appear(REMAINING_TIME_UNSELECTED):
                logger.info("Mail: switch sorting key to remaining time")
                self.device.click(REMAINING_TIME_UNSELECTED)
                timeout.reset()
                continue

            if self.appear_then_click(SORTING_CRITERIA, interval=self.CLICK_INTERVAL_SECONDS):
                timeout.reset()
                continue

            if self.ui_additional():
                timeout.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                continue

    def _ocr_top_remaining_text(self) -> str:
        text = OcrMailRemainingTime(
            OCR_REMAINING_TIME,
            lang=self._ocr_lang(),
            name="MailRemainingTimeOCR",
        ).ocr_single_line(self.device.image)
        return text

    def _parse_remaining_text(self, text: str) -> MailRemainingState:
        normalized = text.replace(" ", "")
        normalized = normalized.replace("剩余", "")
        normalized = normalized.replace("剩", "")

        if not normalized:
            return MailRemainingState(raw_text=text, normalized_text=normalized)

        if "无限制" in normalized:
            return MailRemainingState(
                raw_text=text,
                normalized_text="无限制",
                valid=True,
                unlimited=True,
            )

        patterns = (
            (r"(?P<value>\d{1,3})天", "d"),
            (r"(?P<value>\d{1,3})(?:小时|h)", "h"),
            (r"(?P<value>\d{1,3})(?:分钟|m)", "m"),
            (r"(?P<value>\d{1,3})(?:秒|s)", "s"),
        )
        for pattern, unit in patterns:
            matched = re.search(pattern, normalized, flags=re.IGNORECASE)
            if matched:
                value = int(matched.group("value"))
                return MailRemainingState(
                    raw_text=text,
                    normalized_text=normalized,
                    unit=unit,
                    value=value,
                    valid=True,
                )

        return MailRemainingState(raw_text=text, normalized_text=normalized)

    def _ocr_top_remaining_state(self) -> MailRemainingState:
        text = self._ocr_top_remaining_text()
        state = self._parse_remaining_text(text)
        logger.attr("MailRemainingText", state.raw_text)
        if state.valid and not state.unlimited:
            logger.attr("MailRemainingParsed", f"{state.value}{state.unit}")
        elif state.unlimited:
            logger.info("Mail: top mail has unlimited remaining time")
        else:
            logger.warning(f"Mail: failed to parse remaining time: {state.raw_text}")
        return state

    @staticmethod
    def _parse_remaining_mail_count_text(text: str) -> MailRemainingCountState:
        normalized = text.replace(" ", "")
        normalized = normalized.replace("剩余", "")
        normalized = normalized.replace("剩", "")
        normalized = normalized.replace("封", "")
        normalized = normalized.replace("件", "")
        normalized = normalized.replace("／", "/")

        if not normalized:
            return MailRemainingCountState(raw_text=text, normalized_text=normalized)

        matched = re.search(r"(?P<value>\d+)", normalized)
        if matched is None:
            return MailRemainingCountState(raw_text=text, normalized_text=normalized)

        return MailRemainingCountState(
            raw_text=text,
            normalized_text=normalized,
            value=int(matched.group("value")),
            valid=True,
        )

    def _ocr_remaining_mail_count_state(self) -> MailRemainingCountState:
        text = OcrMailRemainingCount(
            OCR_REMAINING_MAIL,
            lang=self._ocr_lang(),
            name="MailRemainingCountOCR",
        ).ocr_single_line(self.device.image)
        state = self._parse_remaining_mail_count_text(text)
        logger.attr("MailRemainingCountText", state.raw_text)
        if state.valid:
            logger.attr("MailRemainingCount", state.value)
        else:
            logger.warning(f"Mail: failed to parse remaining mail count: {state.raw_text}")
        return state

    @staticmethod
    def _resolve_mail_claim_result(
        before_count: MailRemainingCountState,
        after_count: MailRemainingCountState,
        before_state: MailRemainingState,
        after_state: MailRemainingState,
        receive_available: bool,
    ) -> bool | None:
        if before_count.valid and after_count.valid:
            if after_count.value < before_count.value:
                return True
            if after_count.value > before_count.value:
                return None

        if not receive_available:
            return True

        if (
            before_state.normalized_text
            and after_state.normalized_text
            and after_state.normalized_text != before_state.normalized_text
        ):
            return True

        if (
            before_count.valid
            and after_count.valid
            and after_count.value == before_count.value
            and before_state.normalized_text == after_state.normalized_text
            and receive_available
        ):
            return False

        return None

    def _mail_popup_open(self) -> bool:
        return self.match_template_luma(POPUP_WINDOW)

    def _mail_claim_result(
        self,
        before_state: MailRemainingState,
        before_count: MailRemainingCountState,
    ) -> bool | None:
        after_count = self._ocr_remaining_mail_count_state()
        after_state = self._ocr_top_remaining_state()
        receive_available = self._receive_available(interval=0)
        return self._resolve_mail_claim_result(
            before_count=before_count,
            after_count=after_count,
            before_state=before_state,
            after_state=after_state,
            receive_available=receive_available,
        )

    def _is_within_threshold(self, state: MailRemainingState) -> bool:
        if not state.valid or state.unlimited:
            return False

        threshold = self._mail_threshold()
        if threshold == "1d":
            if state.unit == "d":
                return state.value <= 1
            return state.unit in ("h", "m", "s")

        if threshold == "1h":
            if state.unit == "h":
                return state.value <= 1
            return state.unit in ("m", "s")

        raise ScriptError(f"Unknown mail threshold: {threshold}")

    def _predict_next_check_target(self, state: MailRemainingState) -> datetime | None:
        if not state.valid or state.unlimited:
            return None

        now = datetime.now(timezone.utc).replace(microsecond=0)
        threshold = self._mail_threshold()

        def cap_target(target: datetime) -> datetime:
            return min(target.replace(microsecond=0), now + self.NEXT_DAY_CHECK_DELAY)

        if threshold == "1d":
            if state.unit == "d" and state.value > 1:
                return cap_target(now + timedelta(days=state.value - 1))
            return None

        if threshold == "1h":
            if state.unit == "h" and state.value > 1:
                return cap_target(now + timedelta(hours=state.value - 1))

            if state.unit == "d":
                if state.value > 1:
                    return cap_target(now + self.NEXT_DAY_CHECK_DELAY)

                label_age = self._same_label_age(state.normalized_text, now=now)
                if label_age is None:
                    return cap_target(now + self.SAME_DAY_COARSE_CHECK)
                if label_age < self.SAME_LABEL_MEDIUM_BOUNDARY:
                    return cap_target(now + self.SAME_DAY_MEDIUM_CHECK)
                if label_age < self.SAME_LABEL_SHORT_BOUNDARY:
                    return cap_target(now + self.SAME_DAY_SHORT_CHECK)
                if label_age < self.SAME_LABEL_FINE_BOUNDARY:
                    return cap_target(now + self.SAME_DAY_FINE_CHECK)
                return cap_target(now + self.SAME_DAY_LAST_MILE_CHECK)

            return None

        raise ScriptError(f"Unknown mail threshold: {threshold}")

    def _schedule_after_no_receive(self) -> None:
        logger.info("Mail: no RECEIVE button, wait for next server update")
        with self.task_config.batch_set():
            self._clear_remaining_observation()
            self.task_config.task_delay(server_update=True)

    def _schedule_after_ineligible(self, state: MailRemainingState) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        target = self._predict_next_check_target(state)
        with self.task_config.batch_set():
            self._record_remaining_observation(state.normalized_text, now=now)
            if target is None:
                logger.info("Mail: remaining time not collectible yet, fallback to next server update")
                self.task_config.task_delay(server_update=True)
            else:
                logger.info(
                    f"Mail: top mail not within threshold {self._mail_threshold()}, "
                    f"delay to {target.astimezone()} from {state.raw_text}"
                )
                self.task_config.task_delay(target=target)

    def _handle_mail_reward_flow(
        self,
        before_state: MailRemainingState,
        before_count: MailRemainingCountState,
        skip_first_screenshot=True,
    ) -> bool:
        logger.info("Mail: handle receive reward flow")
        timeout = Timer(self.RECEIVE_FLOW_TIMEOUT_SECONDS, count=120).start()
        done_confirm = Timer(self.RECEIVE_DONE_CONFIRM_SECONDS, count=4).start()
        popup_idle = Timer(self.RECEIVE_POPUP_IDLE_SECONDS, count=18).start()
        preview_requested = False
        preview_close_requested = False

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if timeout.reached():
                logger.warning("Mail: receive reward flow timeout")
                return False

            if preview_requested and self.appear(PREVIEW_LINK_CLOSE):
                if self.interval_is_reached(PREVIEW_LINK_CLOSE, interval=self.CLICK_INTERVAL_SECONDS):
                    logger.info("Mail: close preview link")
                    self.device.click(PREVIEW_LINK_CLOSE)
                    self.interval_reset(PREVIEW_LINK_CLOSE, interval=self.CLICK_INTERVAL_SECONDS)
                    preview_close_requested = True
                continue

            normal_confirm_open = self.appear(RECEIVE_CONFIRM, interval=0)
            link_confirm_open = False
            if self._button_available(RECEIVE_CONFIRM_LINK):
                link_confirm_open = self.appear(RECEIVE_CONFIRM_LINK, interval=0)

            if preview_requested and not link_confirm_open:
                # Loading frames have no close button. Keep waiting for the
                # browser or the mail popup without clicking through them.
                continue

            popup_open = normal_confirm_open or link_confirm_open or self._mail_popup_open()
            if not popup_open:
                popup_idle.reset()

            if link_confirm_open and not preview_close_requested:
                if self._skip_goto_link_recognition() or not self._mail_has_link_asset():
                    logger.warning(
                        f"Mail: preview popup requires GOTO_LINK, but asset is unavailable for {server.lang}"
                    )
                    return False

                if self.appear_then_click(GOTO_LINK, interval=self.CLICK_INTERVAL_SECONDS):
                    logger.info("Mail: open preview link before receive confirm")
                    if not preview_requested:
                        timeout.reset()
                    preview_requested = True
                    done_confirm.reset()
                    popup_idle.reset()
                    continue

            if link_confirm_open and preview_close_requested:
                # The template also matches the disabled button before the
                # preview opens. Confirm the enabled state before claiming.
                if not self.match_color(RECEIVE_CONFIRM_LINK, threshold=30):
                    continue
                preview_requested = False
                if self.interval_is_reached(RECEIVE_CONFIRM_LINK, interval=self.CLICK_INTERVAL_SECONDS):
                    logger.info("Mail: confirm link receive popup")
                    self.device.click(RECEIVE_CONFIRM_LINK)
                    self.interval_reset(RECEIVE_CONFIRM_LINK, interval=self.CLICK_INTERVAL_SECONDS)
                done_confirm.reset()
                popup_idle.reset()
                continue

            if normal_confirm_open:
                if self.interval_is_reached(RECEIVE_CONFIRM, interval=self.CLICK_INTERVAL_SECONDS):
                    logger.info("Mail: confirm receive popup")
                    self.device.click(RECEIVE_CONFIRM)
                    self.interval_reset(RECEIVE_CONFIRM, interval=self.CLICK_INTERVAL_SECONDS)
                done_confirm.reset()
                popup_idle.reset()
                continue

            if self.appear(SUMMON_NEW, interval=self.CLICK_INTERVAL_SECONDS):
                logger.info("Mail: close summon new overlay")
                self.device.click(SUMMON_NEW)
                timeout.reset()
                done_confirm.reset()
                continue

            if self.appear_then_click(SUMMON_SKIP, interval=self.CLICK_INTERVAL_SECONDS):
                logger.info("Mail: skip summon animation")
                timeout.reset()
                done_confirm.reset()
                continue

            if SUMMON_NEXT_PAGE is not None and self.appear_then_click(
                SUMMON_NEXT_PAGE, interval=self.CLICK_INTERVAL_SECONDS
            ):
                logger.info("Mail: continue summon result pages")
                timeout.reset()
                done_confirm.reset()
                continue

            summon_back = self.appear(SUMMON_RESULT_BACK)
            summon_continue = self.appear(SUMMON_FREE_CONTINUE)
            if summon_back and summon_continue:
                logger.info("Mail: continue summon reward result")
                self.device.click(SUMMON_FREE_CONTINUE)
                timeout.reset()
                done_confirm.reset()
                continue
            if summon_back:
                logger.info("Mail: return from summon reward result")
                self.device.click(SUMMON_RESULT_BACK)
                timeout.reset()
                done_confirm.reset()
                continue

            if popup_open:
                if popup_idle.reached():
                    logger.warning("Mail: popup window is open but no actionable mail button was handled")
                    return False
                continue

            if self.handle_touch_to_close(interval=0.5):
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

            if self.ui_page_appear(page_mail) and done_confirm.reached():
                result = self._mail_claim_result(before_state=before_state, before_count=before_count)
                if result is True:
                    logger.info("Mail: receive reward flow settled")
                    return True
                if result is False:
                    # The initial RECEIVE may have been dropped. Keep the same
                    # pre-claim count/time and retry only on a recognized mail
                    # page whose count and top row are still unchanged. Do not
                    # reset the deadline or clear click history without receipt.
                    if self._receive_available(interval=self.CLICK_INTERVAL_SECONDS):
                        logger.info("Mail: unchanged top mail, retry receive")
                        self.device.click(RECEIVE)
                        done_confirm.reset()
                    continue

    def _claim_top_mail(self, state: MailRemainingState, skip_first_screenshot=True) -> bool:
        logger.info("Mail: claim top mail")
        before_count = self._ocr_remaining_mail_count_state()
        claimed = False

        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            receive_available = self._receive_available(interval=0)
            if not receive_available:
                if claimed:
                    return True

            if receive_available and self.interval_is_reached(RECEIVE, interval=self.CLICK_INTERVAL_SECONDS):
                from tasks.base.resource_scheduling import ResourceCoordinator

                ResourceCoordinator(self.task_config).request("Mail")
                logger.info("Mail: click RECEIVE on top mail")
                self.device.click(RECEIVE)
                claimed = True
                self.interval_reset(RECEIVE, interval=self.CLICK_INTERVAL_SECONDS)
                return self._handle_mail_reward_flow(
                    before_state=state,
                    before_count=before_count,
                    skip_first_screenshot=True,
                )

            if self.ui_additional():
                continue
            if self.handle_network_error():
                continue

    def run(self) -> bool:
        logger.hr("Mail", level=1)

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        if self._skip_goto_link_recognition():
            logger.info(
                f"Mail: GOTO_LINK asset is unavailable for current server language {server.lang}. "
                "Normal mails still work, but preview mails will fail fast until the asset is added."
            )

        self._enter_mail(skip_first_screenshot=False)

        if not self._receive_available(interval=0):
            self.ui_goto(page_main, skip_first_screenshot=True)
            self._schedule_after_no_receive()
            return True

        if not self._ensure_remaining_time_ascending(skip_first_screenshot=True):
            self.ui_goto(page_main, skip_first_screenshot=True)
            self.task_config.task_delay(success=False)
            return False

        while 1:
            self.device.screenshot()

            if not self._receive_available(interval=0):
                self.ui_goto(page_main, skip_first_screenshot=True)
                self._schedule_after_no_receive()
                return True

            state = self._ocr_top_remaining_state()
            if not state.valid or state.unlimited:
                self.ui_goto(page_main, skip_first_screenshot=True)
                self._schedule_after_ineligible(state)
                return True

            if not self._is_within_threshold(state):
                self.ui_goto(page_main, skip_first_screenshot=True)
                self._schedule_after_ineligible(state)
                return True

            self._clear_remaining_observation()
            if not self._claim_top_mail(state=state, skip_first_screenshot=True):
                self.ui_goto(page_main, skip_first_screenshot=True)
                self.task_config.task_delay(success=False)
                return False
            self._clear_click_history_after_claim_progress()


def debug_step(config, device):
    task = Mail(config, device=device)
    task._enter_mail()
