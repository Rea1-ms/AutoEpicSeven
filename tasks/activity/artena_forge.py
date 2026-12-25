"""Artena's forge, entered from the CN or overseas Simplified Chinese lobby."""

if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path

        sys.path[0] = str(Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.activity.artena_forge", "SpecialActivity",
             "国服和国际服简中阿蒂娜的铁匠之路，制作、出售活动装备，用活动银币升级。")
    raise SystemExit

import re
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations

import numpy as np

from module.base.button import ClickButton
from module.base.timer import Timer
from module.base.utils import (
    area_center,
    area_in_area,
    area_offset,
    crop,
    image_size,
)
from module.config import server
from module.exception import GameStuckError
from module.game_info.catalog import aware_time
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_artena_forge import (
    ARTENA_AFFORDABLE,
    ARTENA_ANVIL,
    ARTENA_AUTO,
    ARTENA_BAG,
    ARTENA_BEGIN,
    ARTENA_BOX,
    ARTENA_BOX_EMPTY,
    ARTENA_BOX_FIRST_ITEM,
    ARTENA_BREAKTHROUGH,
    ARTENA_CARD,
    ARTENA_CHALLENGE,
    ARTENA_CHECK,
    ARTENA_COMPLETE,
    ARTENA_CRITICAL,
    ARTENA_DAILY,
    ARTENA_DAILY_CHECK,
    ARTENA_DELIVERY,
    ARTENA_DELIVERY_BORDER,
    ARTENA_DISMISS,
    ARTENA_DOT,
    ARTENA_DOUBLE,
    ARTENA_FAILED,
    ARTENA_FEVER,
    ARTENA_FIRE,
    ARTENA_FIRE_UP,
    ARTENA_FOOTWORK,
    ARTENA_FULL,
    ARTENA_HAMMER,
    ARTENA_HIT_COUNT,
    ARTENA_INFO,
    ARTENA_INTRO,
    ARTENA_JUMP,
    ARTENA_JUMP_UP,
    ARTENA_LEVEL_UP,
    ARTENA_LIGHTNING,
    ARTENA_LIGHTNING_UP,
    ARTENA_LOCK,
    ARTENA_NOTICE,
    ARTENA_ORDERS,
    ARTENA_PASSION,
    ARTENA_POWER,
    ARTENA_PRECISION,
    ARTENA_PRICE_DIGITS,
    ARTENA_QUEST,
    ARTENA_QUEST_READY,
    ARTENA_RECOVERY,
    ARTENA_REQUIREMENTS,
    ARTENA_RETRY,
    ARTENA_RETRY_RESULT,
    ARTENA_RETURN,
    ARTENA_SELL,
    ARTENA_SILVER,
    ARTENA_SILVER_BALANCE,
    ARTENA_SKIP,
    ARTENA_SKIP_CONFIRM,
    ARTENA_SNACK,
    ARTENA_SPEED,
    ARTENA_STAMINA,
    ARTENA_STORAGE,
    ARTENA_STRIKE,
    ARTENA_SUCCESS,
    ARTENA_SUCCESS_CONFIRM,
    ARTENA_UPGRADE,
    ARTENA_UPGRADES,
    ARTENA_WORKSHOP_WALL,
    ARTENA_ZERO,
    MAIN_ARTENA_CAPACITY,
    MAIN_ARTENA_FULL,
    MAIN_GOTO_ARTENA,
    OCR_ARTENA_AUTOMATIC,
    OCR_ARTENA_BOX_VALUE,
    OCR_ARTENA_COUNTDOWN,
    OCR_ARTENA_PRICE,
    OCR_ARTENA_RATE,
    OCR_ARTENA_SILVER,
    OCR_ARTENA_STORAGE,
)
from tasks.activity.calendar import active_activities
from tasks.base.ui import UI


def lobby_storage_full(image, config=None):
    """Both Simplified Chinese clients show a red count above the anvil only at capacity."""
    if image is None:
        return False
    screen = (0, 0, *image_size(image))
    if not area_in_area(MAIN_GOTO_ARTENA.search, screen, threshold=0) or not MAIN_GOTO_ARTENA.match_template_color(image):
        return False
    # The separator follows the anvil but only locates the count. Preserve
    # both sides in a single read: a clipped badge can retain the separator
    # and several white strokes long after the stock has disappeared.
    badge = copy(MAIN_ARTENA_FULL.matched_button)
    badge.load_search(area_offset(badge.search, MAIN_GOTO_ARTENA.button_offset))
    if not area_in_area(badge.search, screen, threshold=0) or not badge.match_template_color(image):
        return False
    digits = area_offset(MAIN_ARTENA_CAPACITY.area, badge._button_offset)
    if not area_in_area(digits, screen, threshold=0):
        return False
    count = Ocr(MAIN_ARTENA_CAPACITY, lang=resolve_ocr_lang(config), name="ArtenaLobbyStorage").ocr_single_line(
        crop(image, digits, copy=False), direct_ocr=True,
    )
    # As in _storage, allow up to four digits. A full box requires a
    # positive capacity and the identical quantity, without leading zeroes.
    return re.fullmatch(r"([1-9][0-9]{0,3})/\1", "".join(count.split())) is not None


@dataclass(frozen=True)
class _UpgradeQuote:
    """Bounds for displayed silver values, including abbreviated balances."""

    wallet: tuple[float, float]
    costs: dict[str, tuple[float, float]]

    def missed(self, current, sent, pending):
        """The actual debit must uniquely identify the paid subset, even with rounding."""
        paid = set(sent) - set(pending)
        if not paid or not pending or any(self.costs[n] != current.costs[n] for n in pending):
            return False
        spent_min = self.wallet[0] - current.wallet[1]
        spent_max = self.wallet[1] - current.wallet[0]
        if spent_min <= 0:
            return False
        # At most five buttons. Equal prices and a sum of cheaper skills
        # can explain the same debit, so checking the total alone is unsafe.
        matches = []
        for count in range(1, len(sent) + 1):
            for group in combinations(sent, count):
                if (sum(self.costs[n][0] for n in group) <= spent_max
                        and sum(self.costs[n][1] for n in group) >= spent_min):
                    matches.append(set(group))
        return matches == [paid]


class ArtenaForge(UI):
    _UNREAD_QUOTE = object()
    UPGRADES = (
        ARTENA_AUTO, ARTENA_POWER, ARTENA_HAMMER, ARTENA_SPEED, ARTENA_FIRE_UP, ARTENA_LIGHTNING_UP,
        ARTENA_JUMP_UP, ARTENA_DOUBLE, ARTENA_PRECISION, ARTENA_CRITICAL, ARTENA_BAG, ARTENA_ANVIL,
        ARTENA_BREAKTHROUGH, ARTENA_FOOTWORK, ARTENA_SNACK, ARTENA_STAMINA, ARTENA_RECOVERY, ARTENA_PASSION,
    )

    def _story(self):
        image = self.device.image
        if ARTENA_LEVEL_UP.match_template_color(image) and ARTENA_DISMISS.match_template_color(image):
            # ui_goto runs generic ad recovery on this same frame. Refresh
            # first so the level-up close hint cannot trigger two clicks.
            timeout = Timer(5).start()
            while ARTENA_LEVEL_UP.match_template_color(image) and ARTENA_DISMISS.match_template_color(image):
                if timeout.reached():
                    raise GameStuckError("Artena level-up")
                self._tap(ARTENA_DISMISS)
                self.device.screenshot()
                image = self.device.image
            return True
        if server.lang == "global_cn":
            from tasks.dungeon.assets.assets_dungeon_episode_story import (
                EPISODE_STORY_SKIP,
                EPISODE_STORY_SKIP_CHECK,
                EPISODE_STORY_SKIP_CONFIRM,
            )

            if (EPISODE_STORY_SKIP_CHECK.match_template_color(image)
                    and EPISODE_STORY_SKIP_CONFIRM.match_template_color(image)):
                return self._tap(EPISODE_STORY_SKIP_CONFIRM)
            if ARTENA_INTRO.match_template_color(image) and EPISODE_STORY_SKIP.match_template_color(image):
                return self._tap(EPISODE_STORY_SKIP)
            return False
        if ARTENA_SKIP_CONFIRM.match_template_color(image):
            return self._tap(ARTENA_SKIP_CONFIRM)
        if ARTENA_INTRO.match_template_color(image) and ARTENA_SKIP.match_template_color(image):
            return self._tap(ARTENA_SKIP)
        return False

    def run(self, seconds=300, *, idle=None, mode="accelerated", schedule=None):
        """Play only during the current server and account windows.

        Pages:
            in: page_main or page_artena_forge
            out: page_main
        """
        now = aware_time()
        period = next((p for p in active_activities(self.config, now, task="SpecialActivity")
                       if p.mode == "artena_idle_forge"), None)
        if not period:
            logger.info("Artena: forge is closed")
            return False
        from tasks.base.page import page_artena_forge, page_main

        self.ui_goto(page_artena_forge, recover=self._story)
        personal = self._read_window()
        remaining = (period.end - aware_time()).total_seconds()
        if personal is None:
            logger.warning("Artena: unreadable personal countdown, leaving without forging")
        elif personal > 0:
            limit = min(remaining, personal)
            if schedule is not None:
                schedule.storage = self._storage()
                if mode == "smart":
                    schedule.arrive(datetime.now(), schedule.storage, **self._production())
                if idle and idle.report:
                    idle.report("forging", storage=schedule.storage)
            self.forge(limit if idle else min(seconds, limit), idle=idle, mode=mode)
            if schedule is not None and mode != "smart":
                schedule.storage = self._storage()
            if schedule is not None and mode == "smart":
                closes = self.config.Optimization_WhenTaskQueueEmpty in {"close_game", "close_emulator"}
                schedule.depart(datetime.now(), self._storage(), close_game=closes, **self._production())
                logger.info(f"Artena: next storage check at {schedule.ready_at:%H:%M:%S}")
        else:
            from tasks.activity.scheduling import mark_activity_completed

            mark_activity_completed(self.config, period.event_id, reason="forge reward-only period")
        self.ui_goto(page_main)
        return personal is not None

    def _read_window(self, skip_first_screenshot=True):
        # The left-hand clock slides in after the title. Never parse a
        # clipped hour/minute suffix as an account's final day.
        timeout = Timer(8).start()
        while True:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()
            image = self.device.image
            if ARTENA_LEVEL_UP.match_template_color(image) and ARTENA_DISMISS.match_template_color(image):
                self._tap(ARTENA_DISMISS)
            elif ARTENA_CHECK.match_template_color(image) and ARTENA_UPGRADES.match_template_color(image):
                # A previous session can leave the upgrade panel covering
                # the workshop controls. Restore the normal view first.
                if timeout.reached():
                    return None
                self._close_upgrades()
                continue
            elif ARTENA_CHECK.match_template_color(image) and ARTENA_INFO.match_template_color(image):
                remaining = self._play_time()
                if remaining is not None:
                    return remaining
            if timeout.reached():
                return None
            self.handle_ui_recovery()

    def _close_upgrades(self):
        # The drawer has no X. Both clients dismiss it on the exposed wall,
        # clear of the timer, challenge and quest. Check both on every retry:
        # a wall without a header is also present on the normal workshop.
        if not ARTENA_UPGRADES.match_template_color(self.device.image):
            return
        wall = copy(ARTENA_WORKSHOP_WALL.matched_button)
        wall.load_search(area_offset(wall.area, ARTENA_UPGRADES.button_offset))
        if wall.match_template_color(self.device.image, threshold=10):
            self._tap(ClickButton(area_offset(ARTENA_UPGRADES.area, ARTENA_UPGRADES.button_offset),
                                  button=ARTENA_UPGRADES.button, name="ARTENA_CLOSE_UPGRADES"))

    def _play_time(self):
        """Conservatively omit the unshown seconds and seven reward-only days."""
        lang = resolve_ocr_lang(self.config)
        text = Ocr(OCR_ARTENA_COUNTDOWN, lang=lang, name="ArtenaCountdown").ocr_single_line(self.device.image)
        # The client omits zero units, including the hour for the entire
        # last hour of a day. Keep a day or hour anchor to reject clipped text.
        match = re.fullmatch(
            r"剩余(?:(\d{1,2})天)?(?:(\d{1,2})小时)?(?:(\d{1,2})分(?:钟)?)?[。.]?", "".join(text.split()),
        )
        if not match or not (match[1] or match[2]):
            return None
        days, hours, minutes = (int(value or 0) for value in match.groups())
        if days > 49 or hours >= 24 or minutes >= 60:
            return None
        return max(0, ((days - 7) * 24 + hours) * 3600 + minutes * 60)

    def _sale_confirmed(self, from_full):
        image = self.device.image
        if ARTENA_FULL.match_template_color(image):
            return False
        if ARTENA_ZERO.match_template_color(image):
            return True
        if not from_full:
            return False
        # Automatic forging can refill the first slots before we get the
        # first workshop frame. Only a known full box can use this receipt.
        storage = self._storage()
        return storage is not None and storage[0] < storage[1]

    def _storage(self):
        image = self.device.image
        count = Ocr(OCR_ARTENA_STORAGE, lang=resolve_ocr_lang(self.config), name="ArtenaStorage").ocr_single_line(image)
        match = re.fullmatch(r"(\d{1,4})/(\d{1,4})", "".join(count.split()))
        if match and 0 <= int(match[1]) <= int(match[2]) and int(match[2]) > 0:
            return int(match[1]), int(match[2])
        return None

    def _production(self):
        """Read these only on arrival and departure, never while hammering."""
        image = self.device.image
        lang = resolve_ocr_lang(self.config)
        rate = Ocr(OCR_ARTENA_RATE, lang=lang, name="ArtenaHitRate").ocr_single_line(image)
        value = Ocr(OCR_ARTENA_BOX_VALUE, lang=lang, name="ArtenaBoxValue").ocr_single_line(image)
        return {"hit_rate": self._number(rate, suffix="/秒"), "box_value": self._number(value)}

    @staticmethod
    def _number(text, suffix=""):
        raw = "".join(text.split()).upper()
        if not raw.endswith(suffix):
            return None
        match = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d{1,6}(?:\.\d{1,2})?)([KMB]?)", raw.removesuffix(suffix))
        if not match:
            return None
        units = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
        return float(match[1].replace(",", "")) * units[match[2]]

    def _automatic(self):
        # Level 12 makes the upgrade available. Only the caption proves
        # it was purchased. Both clients use the same hammer before and after.
        lang = resolve_ocr_lang(self.config)
        text = Ocr(OCR_ARTENA_AUTOMATIC, lang=lang, name="ArtenaAuto").ocr_single_line(self.device.image)
        return "自动锻造" in "".join(text.split())

    def _upgrade_choice(self, offset=(0, 0)):
        """Return eligible cards in skill priority order, or None while the row is moving."""
        # During fade-in the titles can match by shape well before their
        # prices are rendered. Require dark strokes from a complete title.
        if not self.image_color_count(area_offset(ARTENA_CARD.area, offset), (60, 48, 39), threshold=38, count=24):
            return None
        # After a purchase any slot can lock before the cards to its
        # right slide left. Never click across a gap, even when the first
        # card still has a valid price. The upgrade flash can hide a lock.
        gap = False
        available = {}
        # Five complete cards, pitch measured between successive silver
        # icons on both clients. The grid limits searches, never taps.
        for slot in range(6):
            origin = (offset[0] + slot * 225, offset[1])
            # The sixth card exposes only the currency/lock. It must
            # never be clicked, but its coin proves that the five newly
            # locked cards have not yet moved out of the way.
            if self._card_marker(ARTENA_LOCK, origin):
                gap = True
                continue
            coin = self._card_marker(ARTENA_SILVER, origin)
            if gap or coin is None:
                return None
            if slot == 5:
                break
            price = area_offset(ARTENA_PRICE_DIGITS.area, coin._button_offset)
            if (self._card_marker(ARTENA_AFFORDABLE, coin._button_offset)
                    and self.image_color_count(price, (255, 221, 93), count=12)):
                available[slot] = coin
            elif not self.image_color_count(price, (245, 87, 33), count=12):
                # A covered/pulsing arrow is not a red price. Wait for
                # positive evidence before discarding a pending request.
                return None
        if not available:
            return []
        # A red price only rules out this card. Later cards can cost less.
        choices = []
        for title in self.UPGRADES:
            for slot, coin in available.items():
                aligned = self._matches_title(title, coin._button_offset)
                if aligned is None:
                    # A known label sliding across the price cannot be
                    # treated as an unknown skill in the first slot.
                    return None
                if aligned:
                    choices.append(ClickButton(area_offset(OCR_ARTENA_PRICE.area, coin._button_offset),
                                               button=coin.button, name=title.name))
                    del available[slot]
                    break
            if not available:
                break
        # New skills can appear before we have a localized title. Only the
        # aligned first slot with silver, gold digits and a lit arrow qualifies.
        if not choices and 0 in available:
            coin = available[0]
            choices.append(ClickButton(area_offset(OCR_ARTENA_PRICE.area, coin._button_offset),
                                       button=coin.button, name="ARTENA_FIRST_UPGRADE"))
        return choices or None

    def _matches_title(self, title, offset) -> bool | None:
        """False for a different skill, None for a moving label."""
        label = copy(title.matched_button)
        # Cache only the static template, never the result or slot offset.
        label.image_luma = title.matched_button.image_luma
        label.load_search(area_offset(ARTENA_CARD.area, offset))
        if not label.match_template_color(self.device.image):
            return False
        center = area_center(area_offset(label.area, label._button_offset))
        if abs(center[0] - area_center(label.search)[0]) > 6:
            return None
        return True

    def _silver_digits(self):
        """Isolate the silver amount. The adjacent gold counter shifts both icons."""
        image = self.device.image
        if not ARTENA_SILVER_BALANCE.match_template_color(image):
            return None
        coin = area_offset(ARTENA_SILVER_BALANCE.area, ARTENA_SILVER_BALANCE.button_offset)
        left = coin[2] + 4
        _, top, limit, bottom = OCR_ARTENA_SILVER.area
        strip = self.image_crop((left, coin[1] + 1, limit, coin[3]), copy=False)
        # White strokes form one group, separated from the next coin by
        # a wider gap than the spaces around a comma or decimal point.
        white = (strip.min(axis=2) > 125) & (np.ptp(strip, axis=2) < 32)
        columns = np.flatnonzero(white.any(axis=0))
        if not columns.size or columns[0] > 14:
            return None
        gaps = np.flatnonzero(np.diff(columns) > 8)
        right = columns[gaps[0] if len(gaps) else -1] + 6
        # A clipped suffix can turn a completely different amount into
        # valid digits. Require space beyond the last stroke.
        if right > strip.shape[1] or not strip[:16, :right].any(axis=(0, 2)).all():
            return None
        return self.image_crop((left, top, left + right, bottom), copy=False)

    def _upgrade_quote(self, choices):
        balance = self._silver_digits()
        if balance is None:
            return None
        # Lit arrows prove individual affordability only. Read all costs
        # and the wallet in one pass, never between taps or on stale frames.
        fields = [balance]
        fields.extend(self.image_crop(choice, copy=False) for choice in choices)
        ocr = Ocr(ARTENA_SILVER_BALANCE, lang=resolve_ocr_lang(self.config), name="ArtenaUpgradeSilver")
        readings = ocr.ocr_multi_lines(fields)
        if len(readings) != len(fields):
            return None
        amounts = []
        for text, score in readings:
            raw = text.strip().upper()
            value = self._number(raw)
            if score < 0.85 or value is None or (amounts and not value) or ("." in raw and raw[-1] not in "KMB"):
                return None
            # Abbreviated amounts have lost precision. Reserve a display
            # unit on either side instead of spending a rounded balance.
            unit = 0
            if raw[-1] in "KMB":
                decimals = len(raw[:-1].partition(".")[2])
                unit = {"K": 1000, "M": 10**6, "B": 10**9}[raw[-1]] / 10**decimals
            amounts.append((max(0, value - unit), value + unit))
        return _UpgradeQuote(amounts[0], dict(zip((c.name for c in choices), amounts[1:])))

    def _upgrade_batch(self, choices, pending=(), *, quote=_UNREAD_QUOTE):
        """Budget one level per visible card, then tap from right to left."""
        if len(choices) == len(pending):
            return []
        if quote is self._UNREAD_QUOTE:
            if len(choices) < 2:
                return choices
            quote = self._upgrade_quote(choices)
        if quote is None:
            return [] if pending else choices[:1]
        # A late payment may still debit the displayed balance. Reserve it
        # before selecting new levels, without issuing that request again.
        remaining = quote.wallet[0] - sum(quote.costs[name][1] for name in pending)
        selected = []
        for choice in choices:
            cost = quote.costs[choice.name][1]
            if choice.name not in pending and cost <= remaining:
                selected.append(choice)
                remaining -= cost
        # Locking a slot pulls only the cards to its right forward. Those
        # slots must already have been tapped before we touch this one.
        return sorted(selected, key=lambda choice: choice.area[0], reverse=True)

    def _partial_upgrade_row(self, slots, choices):
        """Every original skill must still occupy its slot, including the locked ones."""
        pending = {c.name for c in choices}
        if any(slots.get(c.name) != c.area for c in choices):
            return False
        titles = {t.name: t for t in self.UPGRADES}
        for name, area in slots.items():
            if name in pending:
                continue
            offset = (area[0] - OCR_ARTENA_PRICE.area[0], area[1] - OCR_ARTENA_PRICE.area[1])
            lock = self._card_marker(ARTENA_LOCK, offset)
            if name not in titles or lock is None or not self._matches_title(titles[name], lock._button_offset):
                return False
        return True

    def _card_marker(self, template, offset):
        # Each successful match owns its offset. Later slots and failed
        # searches mutate their own copies, never a previously priced card.
        for frame in template.buttons:
            marker = copy(frame)
            marker.image_luma = frame.image_luma
            marker.load_search(area_offset(marker.search, offset))
            if marker.match_template_color(self.device.image):
                if template is ARTENA_AFFORDABLE:
                    dx, dy = marker._button_offset - offset
                    if abs(dx) > 6 or abs(dy) > 12:
                        continue
                return marker
        return None

    def _delivery_ready(self):
        # Each fully visible card needs its own delivery caption, red dot
        # and illuminated border. Ignore the clipped fifth card.
        image = self.device.image
        for dx in range(0, 4 * 211, 211):
            caption = copy(ARTENA_DELIVERY.matched_button)
            caption.load_search(area_offset(caption.search, (dx, 0)))
            if not caption.match_template_color(image):
                continue
            border = area_offset(ARTENA_DELIVERY_BORDER.area, caption._button_offset)
            if not any(self.image_color_count(border, color, threshold=27, count=44)
                       for color in ((255, 213, 139), (255, 220, 171))):
                continue
            dot = copy(ARTENA_DOT.matched_button)
            dot.load_search(area_offset(dot.search, caption._button_offset))
            if dot.match_template_color(image):
                return ClickButton(area_offset(caption.area, caption._button_offset),
                                   button=caption.button, name="ARTENA_CLAIM")
        return None

    def _completed_deliveries(self):
        # Count the visible labels, including the partially clipped
        # fifth card. A sixth card can move off screen after a reorder.
        count = 0
        for dx in range(0, 5 * 211, 211):
            marker = copy(ARTENA_COMPLETE.matched_button)
            # The overseas sample has the stamp in column three.
            shift = int(area_center(ARTENA_DELIVERY.area)[0] - area_center(marker.area)[0])
            marker.load_search(area_offset(marker.search, (shift + dx, 0)))
            if marker.match_template_color(self.device.image):
                count += 1
        return count

    def _challenge_ready(self):
        # The same button pulses between dark and gold. Only four green
        # stars indicate a complete set, not a match to the button outline.
        stars = self.image_crop(ARTENA_CHALLENGE, copy=False)
        return all(self.image_color_count(star, (121, 155, 47), threshold=65, count=8)
                   for star in np.array_split(stars, 4, axis=1))

    def _strike(self, image, last_progress):
        progress = (crop(image, ARTENA_HIT_COUNT.area, copy=False)[:, :, 0] > 220).tobytes()
        if progress != last_progress and last_progress is not None:
            self.device.click_record_remove(ARTENA_STRIKE)
        self._tap(ARTENA_STRIKE, interval=0.36)
        return progress

    def _price(self, choice):
        # OCR needs padding. Comparing that padding would also count
        # flickering pixels at the edge of the animated upgrade arrow.
        offset = (choice.area[0] - OCR_ARTENA_PRICE.area[0], choice.area[1] - OCR_ARTENA_PRICE.area[1])
        digits = area_offset(ARTENA_PRICE_DIGITS.area, offset)
        return self.image_crop(digits, copy=False)[:, :, 1].copy()

    @staticmethod
    def _same_price(old, new):
        # Identical digits in different columns have slightly different
        # antialiasing. Require a stroke to replace actual background (or
        # vice versa), not just an edge crossing the brightness threshold.
        changed = ((old < 120) & (new > 180)) | ((old > 180) & (new < 120))
        return np.count_nonzero(changed) < 6

    def _tap(self, button, interval=2):
        if self.interval_is_reached(button, interval=interval):
            self.device.click(button)
            self.interval_reset(button, interval=interval)
            return True
        return False

    def forge(self, seconds, skip_first_screenshot=True, *, idle=None, mode="accelerated"):
        """Run for a finite play session and finish any pending sale.

        Pages:
            in: page_artena_forge
            out: page_artena_forge
        """
        budget = Timer(seconds).start()
        stalled = Timer(15).start()
        pending_sale = False
        from_full = False
        sale_settling = None
        automatic = None
        check_upgrades = True
        closing = False
        opening_panel = None
        closing_orders = False
        daily_pending = None
        daily_checked = False
        challenge_finished = False
        challenge_attempted = False
        challenge_retry = None
        leaving = False
        # Key pending requests by skill and price, never by a slot that
        # another card can occupy after the batch compacts.
        payment = {}
        sent_slots = {}
        before_payment = None
        checked_row = None
        quote_refresh = Timer(0.4)
        panel_timeout = Timer(6)
        next_offer = None
        settling = Timer(0.4)
        last_progress = None
        sample = Timer(15).start() if idle and idle.report else None
        while True:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()
            image = self.device.image
            forge_visible = ARTENA_CHECK.match_template_color(image)
            workshop = forge_visible and ARTENA_INFO.match_template_color(image)
            storage_visible = workshop and ARTENA_STORAGE.match_template_color(image)
            upgrades = forge_visible and ARTENA_UPGRADES.match_template_color(image)
            orders = ARTENA_DAILY_CHECK.match_template_color(image)
            if idle is not None and not leaving:
                # Reserve navigation time. Once interrupted we only close
                # panels, confirm outstanding clicks or finish a timed round.
                leaving = budget.reached() or idle.should_yield(reserve=5)
                if leaving and idle.report:
                    idle.report("yielding")
            # A slow order dismissal, purchase and return can together exceed
            # 15s. Give each confirmed transition its own stall window, not
            # each tap or repeated panel frame. Closing clears panel_timeout,
            # so a fading drawer must not be mistaken for a new visit.
            if upgrades and not closing and not panel_timeout.started():
                panel_timeout.start()
                stalled.reset()
            if orders and opening_panel is not None:
                stalled.reset()
            if opening_panel is not None and opening_panel.reached():
                opening_panel = None
            if storage_visible:
                if closing or closing_orders:
                    stalled.reset()
                closing = False
                closing_orders = False
                if pending_sale and self._sale_confirmed(from_full):
                    logger.info("Artena: sale confirmed, storage cleared or refilling")
                    pending_sale = False
                    from_full = False
                    sale_settling = Timer(3).start()
                    daily_checked = False
                    check_upgrades = True
                    stalled.reset()
                    if sample:
                        sample.clear()
                if sample and not leaving and sample.reached():
                    idle.report("forging", storage=self._storage())
                    sample.reset()
                if leaving and opening_panel is None and not pending_sale and daily_pending is None:
                    return True
            if stalled.reached():
                logger.warning(f"Artena: no confirmed progress for 15s, workshop={workshop}, "
                               f"orders={orders}, upgrades={upgrades}, closing={closing or closing_orders}, "
                               f"pending={list(payment)}")
                raise GameStuckError("Artena forge")
            # A new quest or order can light up on the old workshop
            # frame just as a panel opens. Don't tap through its animation.
            if orders:
                opening_panel = None
                # The old list briefly reappears after a dismissal. Its
                # reward dots are no longer actionable.
                if closing_orders or (leaving and daily_pending is None):
                    if ARTENA_DISMISS.match_template_color(image):
                        self._tap(ARTENA_DISMISS)
                    continue
                # The claimed card moves to the end. Never carry its old
                # position over to the next reward or tap a moving card.
                # The reward toast covers the tab header while the
                # completion labels are visible in their original slots.
                if daily_pending is not None:
                    completed = self._completed_deliveries()
                    if completed <= daily_pending:
                        continue
                    logger.info(f"Artena: confirmed {completed - daily_pending} daily deliveries")
                    stalled.reset()
                    daily_pending = None
                    daily_checked = True
                if leaving:
                    if ARTENA_DISMISS.match_template_color(image):
                        self._tap(ARTENA_DISMISS)
                    continue
                if not ARTENA_DAILY.match_template_color(image):
                    continue
                # Card outlines and captions match during the fade-in,
                # before the red dots become visible.
                if not self.image_color_count(area_offset(ARTENA_DELIVERY.area, ARTENA_DAILY.button_offset),
                                              (107, 96, 88), threshold=35, count=30):
                    continue
                target = self._delivery_ready()
                if target:
                    before = self._completed_deliveries()
                    if self._tap(target):
                        daily_pending = before
                elif ARTENA_DELIVERY.match_template_color(image) and ARTENA_DISMISS.match_template_color(image):
                    daily_checked = True
                    closing_orders = self._tap(ARTENA_DISMISS)
                continue
            if ARTENA_SUCCESS.match_template_color(image) and ARTENA_SUCCESS_CONFIRM.match_template_color(image):
                # A result is confirmed progress. A slow reward animation
                # should not inherit the time since the last hammer strike.
                if not challenge_finished:
                    stalled.reset()
                challenge_finished = True
                self._tap(ARTENA_SUCCESS_CONFIRM)
                challenge_attempted = True
                check_upgrades = True
                continue
            if (ARTENA_RETURN.match_template_color(image)
                    and (ARTENA_RETRY_RESULT.match_template_color(image) if server.lang == "global_cn"
                         else ARTENA_FAILED.match_template_color(image))):
                if not challenge_finished:
                    stalled.reset()
                challenge_finished = True
                self._tap(ARTENA_RETURN)
                challenge_attempted = True
                check_upgrades = True
                continue
            if ARTENA_REQUIREMENTS.match_template_color(image) and ARTENA_BEGIN.match_template_color(image):
                opening_panel = None
                if leaving:
                    if ARTENA_DISMISS.match_template_color(image):
                        self._tap(ARTENA_DISMISS)
                    continue
                if self._tap(ARTENA_BEGIN):
                    challenge_attempted = True
                    challenge_retry = Timer(180).start()
                continue
            if forge_visible and ARTENA_RETRY.match_template_color(image):
                # The challenge background briefly returns underneath a
                # dismissed result. Its cooldown icons cannot start a new run.
                if challenge_finished:
                    continue
                challenge_attempted = True
                if any(skill.match_template_color(image) and self._tap(skill, interval=4)
                       for skill in (ARTENA_FIRE, ARTENA_LIGHTNING, ARTENA_JUMP)):
                    continue
                if ARTENA_STRIKE.match_template_color(image, threshold=65):
                    progress = self._strike(image, last_progress)
                    if progress != last_progress:
                        stalled.reset()
                        last_progress = progress
                continue
            if ARTENA_LEVEL_UP.match_template_color(image) and ARTENA_DISMISS.match_template_color(image):
                self._tap(ARTENA_DISMISS)
                check_upgrades = True
                continue
            if ARTENA_BOX.match_template_color(image):
                if pending_sale:
                    continue
                # The overseas close hint appears before the sale button.
                # A populated first slot rules out an empty box during fade-in.
                empty = (ARTENA_BOX_EMPTY.match_template_color(image) if server.lang == "cn" else
                         opening_panel is None and ARTENA_DISMISS.match_template_color(image)
                         and self.image_color_count(area_offset(ARTENA_BOX_FIRST_ITEM.area, ARTENA_BOX.button_offset),
                                                    (248, 248, 246), threshold=20, count=4000))
                if leaving or empty:
                    if not ARTENA_DISMISS.match_template_color(image):
                        continue
                    from_full = False
                    opening_panel = None
                    self._tap(ARTENA_DISMISS)
                elif ARTENA_SELL.match_template_color(image):
                    opening_panel = None
                    pending_sale = self._tap(ARTENA_SELL)
                continue
            if upgrades:
                opening_panel = None
                # The old carousel stays visible as it fades out. A click
                # on a stale offer could land on storage underneath it.
                if closing:
                    self._close_upgrades()
                    continue
                # Never repeat a payment on timeout. A lost tap or an
                # unreadable transition must not force a full game restart.
                timed_out = panel_timeout.reached()
                choices = [] if timed_out or (leaving and not payment) else self._upgrade_choice(
                    ARTENA_UPGRADES.button_offset,
                )
                if choices is None:
                    next_offer = None
                    continue
                prices = {choice.name: self._price(choice) for choice in choices}
                current = [(c.name, c.area, (prices[c.name] > 180).tobytes()) for c in choices]
                unchanged = {}
                if payment and not timed_out:
                    # Moving a card or lighting up an unrelated offer does
                    # not prove any requested upgrade has taken effect.
                    unchanged = {name: old for name, old in payment.items()
                                 if name in prices and self._same_price(old, prices[name])}
                    if len(unchanged) == len(payment):
                        next_offer = None
                        continue
                    # A price can update before its neighbours slide. Check
                    # every actionable slot across the reorder, once per
                    # batch. No old coordinates survive into the next one.
                    if not leaving and not budget.reached():
                        if current != next_offer:
                            next_offer = current
                            settling.reset()
                            continue
                        if not settling.reached():
                            continue
                        # A settled new price for the same skill permits a
                        # new level. One successful tap does not confirm its
                        # neighbours: never replay an unchanged paid offer.
                        for choice in choices:
                            if choice.name in payment and choice.name not in unchanged:
                                self.device.click_record_remove(choice)
                                self.interval_clear(choice)
                batch = []
                if choices and not leaving and not budget.reached():
                    # A partial update is not an empty carousel. Keep
                    # observing delayed prices. Only consider a retry on
                    # the original row, after the normal click interval.
                    retry = len(unchanged) == len(choices)
                    if retry and (before_payment is None
                                  or not all(self.interval_is_reached(c, interval=2) for c in choices)
                                  or not self._partial_upgrade_row(sent_slots, choices)):
                        continue
                    quote = None
                    changed = False
                    if len(choices) > 1 or retry:
                        # Limit OCR retries on an identical row without
                        # making a transient bad reading permanent. A new
                        # wallet or price bypasses this cache immediately.
                        wallet = self.image_crop(OCR_ARTENA_SILVER, copy=False)
                        check = (current, (wallet.min(axis=2) > 180).tobytes())
                        if check == checked_row and not quote_refresh.reached():
                            continue
                        changed = check != checked_row
                        checked_row = check
                        quote_refresh.reset()
                        quote = self._upgrade_quote(choices)
                    if retry:
                        if not quote or not before_payment.missed(quote, sent_slots, unchanged):
                            continue
                        logger.info(f"Artena: partial debit {before_payment.wallet} -> {quote.wallet}, "
                                    f"retry unpaid skills once: {list(unchanged)}")
                        unchanged = {}
                    batch = self._upgrade_batch(choices, unchanged, quote=quote)
                    if not batch:
                        # A zero or stale wallet vetoes payment, but does
                        # not turn lit arrows into locks or red prices.
                        if changed:
                            logger.info(f"Artena: awaiting silver update, available={list(prices)}, "
                                        f"pending={list(unchanged)}")
                        continue
                if batch:
                    sent = {}
                    for choice in batch:
                        if idle and idle.should_yield(reserve=5):
                            leaving = True
                            if idle.report:
                                idle.report("yielding")
                            break
                        if budget.reached():
                            break
                        if self._tap(choice):
                            sent[choice.name] = choice.area
                    if sent:
                        # Mixing outstanding payments from two bursts would
                        # make attribution by wallet delta ambiguous. A retry
                        # never creates another retry allowance either.
                        before_payment = quote if not retry and not unchanged else None
                        sent_slots = sent
                        if payment:
                            stalled.reset()
                        payment = {**unchanged, **{name: prices[name] for name in sent}}
                        next_offer = checked_row = None
                        panel_timeout.reset()
                        logger.info(f"Artena: requested upgrades {list(sent)}, pending from prior row={list(unchanged)}")
                else:
                    reason = ("unconfirmed after 6s" if timed_out else "scheduler yield" if leaving
                              else "session ended" if budget.reached() else "all locked or red prices")
                    pending = payment if timed_out else unchanged
                    logger.info(f"Artena: close upgrades ({reason}), available={list(prices)}, pending={list(pending)}")
                    if payment and not timed_out:
                        stalled.reset()
                    payment.clear()
                    panel_timeout.clear()
                    next_offer = checked_row = None
                    check_upgrades = False
                    automatic = None
                    # The close button may itself still be on cooldown.
                    # Once committed to closing, never buy the fading row.
                    closing = True
                    self._close_upgrades()
                continue
            if workshop and not pending_sale and daily_pending is None:
                if leaving or opening_panel is not None:
                    continue
                if ARTENA_QUEST.match_template_color(image) and ARTENA_QUEST_READY.match_color(image, threshold=40):
                    if self._tap(ARTENA_QUEST_READY):
                        sale_settling = None
                    check_upgrades = True
                    continue
                if not budget.reached() and ARTENA_FULL.match_template_color(image):
                    if self._tap(ARTENA_STORAGE):
                        from_full = True
                        opening_panel = Timer(2).start()
                    continue
                if (not daily_checked and ARTENA_ORDERS.match_template_color(image)
                        and ARTENA_NOTICE.match_template_color(image)):
                    if self._tap(ARTENA_ORDERS):
                        opening_panel = Timer(2).start()
                    continue
                if budget.reached():
                    # Storage can empty a few frames before the sale
                    # credits the quest. Finish claims, not a new batch.
                    if storage_visible and (sale_settling is None or sale_settling.reached()):
                        return True
                    continue
                if check_upgrades and ARTENA_UPGRADE.match_template_color(image):
                    if self._tap(ARTENA_UPGRADE):
                        opening_panel = Timer(2).start()
                    continue
                if idle and challenge_retry is not None and challenge_retry.reached():
                    challenge_attempted = False
                    challenge_finished = False
                    challenge_retry = None
                if (not challenge_attempted and self._challenge_ready()
                        and (idle is None or not idle.should_yield(reserve=30))):
                    if self._tap(ARTENA_CHALLENGE):
                        opening_panel = Timer(2).start()
                    continue
                if ARTENA_FEVER.match_template_color(image):
                    self._tap(ARTENA_FEVER)
                    continue
                if mode != "accelerated":
                    if not storage_visible:
                        continue
                    if automatic is None:
                        automatic = mode == "normal" or self._automatic()
                    if automatic:
                        if sale_settling is None or sale_settling.reached():
                            return True
                        continue
                if ARTENA_STRIKE.match_template_color(image, threshold=60):
                    # The game limits hammer speed. Only a change to the
                    # numeric hit counter justifies more repeated strikes.
                    progress = self._strike(image, last_progress)
                    if progress != last_progress:
                        last_progress = progress
                        stalled.reset()
                    continue
            self.handle_ui_recovery()


def debug_step(config, device):
    if not ArtenaForge(config, device=device).run():
        raise SystemExit("当前区服或时段不能运行铁匠活动")
