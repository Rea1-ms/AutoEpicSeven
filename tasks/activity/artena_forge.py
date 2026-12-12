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
from datetime import datetime

from module.base.button import ClickButton
from module.base.timer import Timer
from module.base.utils import area_offset
from module.config import server
from module.exception import GameStuckError
from module.game_info.catalog import aware_time
from module.logger import logger
from module.ocr.ocr import Ocr
from tasks.activity.assets.assets_activity_artena_forge import (
    ARTENA_AFFORDABLE,
    ARTENA_ANVIL,
    ARTENA_AUTO,
    ARTENA_BAG,
    ARTENA_BEGIN,
    ARTENA_BOX,
    ARTENA_BOX_EMPTY,
    ARTENA_BREAKTHROUGH,
    ARTENA_CARD,
    ARTENA_CHALLENGE,
    ARTENA_CHECK,
    ARTENA_COMPLETE,
    ARTENA_CRITICAL,
    ARTENA_DAILY,
    ARTENA_DAILY_CHECK,
    ARTENA_DELIVERY,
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
    ARTENA_QUEST,
    ARTENA_QUEST_READY,
    ARTENA_RECOVERY,
    ARTENA_REQUIREMENTS,
    ARTENA_RETRY,
    ARTENA_RETRY_RESULT,
    ARTENA_RETURN,
    ARTENA_SELL,
    ARTENA_SILVER,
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
    ARTENA_ZERO,
    MAIN_GOTO_ARTENA,
)
from tasks.activity.calendar import active_activities
from tasks.base.ui import UI


def lobby_storage_full(image):
    """Both Simplified Chinese clients show a red count above the anvil only at capacity."""
    if not MAIN_GOTO_ARTENA.match_template_color(image):
        return False
    left, top, right, bottom = MAIN_GOTO_ARTENA.button
    x, y = (left + right) // 2, (top + bottom) // 2
    badge = image[y - 52:y - 24, x - 44:x + 43]
    red = (badge[:, :, 0] > 110) & (badge[:, :, 1] < 45) & (badge[:, :, 2] < 45)
    return red.sum() >= 1200 and (badge.min(axis=2) > 185).sum() >= 12


class ArtenaForge(UI):
    CLOSE_UPGRADES = ClickButton((240, 100, 360, 160), name="ARTENA_CLOSE_UPGRADES")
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
                closes = self.config.Optimization_WhenTaskQueueEmpty in {"stop_game", "stop_device", "close_game", "close_emulator"}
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
                self._tap(self.CLOSE_UPGRADES)
            elif ARTENA_CHECK.match_template_color(image) and ARTENA_INFO.match_template_color(image):
                remaining = self._play_time()
                if remaining is not None:
                    return remaining
            if timeout.reached():
                return None
            self.handle_ui_recovery()

    def _play_time(self):
        """Conservatively omit the unshown seconds and seven reward-only days."""
        lang = self.config.Emulator_GameLanguage
        if not lang or lang == "auto":
            lang = "cn"
        text = Ocr(ARTENA_CHECK, lang=lang, name="ArtenaCountdown").ocr_single_line(
            self.device.image[73:107, 49:285], direct_ocr=True,
        )
        # At the top of an hour the game omits the minute field. OCR
        # sometimes supplies a trailing stop after the minute glyph.
        match = re.fullmatch(
            r"剩余(?:(\d{1,2})天)?(\d{1,2})小时(?:(\d{1,2})分(?:钟)?)?[。.]?", "".join(text.split()),
        )
        if not match:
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
        lang = self.config.Emulator_GameLanguage
        count = Ocr(ARTENA_STORAGE, lang="cn" if not lang or lang == "auto" else lang,
                    name="ArtenaStorage").ocr_single_line(image[609:642, 863:972], direct_ocr=True)
        match = re.fullmatch(r"(\d{1,4})/(\d{1,4})", "".join(count.split()))
        if match and 0 <= int(match[1]) <= int(match[2]) and int(match[2]) > 0:
            return int(match[1]), int(match[2])
        return None

    def _production(self):
        """Read these only on arrival and departure, never while hammering."""
        image = self.device.image
        rate = Ocr(ARTENA_INFO, lang="cn", name="ArtenaHitRate").ocr_single_line(
            image[658:688, 312:460], direct_ocr=True,
        )
        value = Ocr(ARTENA_STORAGE, lang="cn", name="ArtenaBoxValue").ocr_single_line(
            image[651:681, 842:962], direct_ocr=True,
        )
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
        text = Ocr(ARTENA_STRIKE, lang="cn", name="ArtenaAuto").ocr_single_line(
            self.device.image[662:698, 1120:1240], direct_ocr=True,
        )
        return "自动锻造" in "".join(text.split())

    def _upgrade_choice(self):
        """Pair a named card with its own active silver button after each reorder."""
        image = self.device.image
        # During fade-in the titles can match by shape well before their
        # prices are rendered. Require dark strokes from a complete title.
        if not self.image_color_count((73, 373, 229, 396), (60, 48, 39), threshold=38, count=24):
            return False, None
        # After a purchase any slot can lock before the cards to its
        # right slide left. Never click across a gap, even when the first
        # card still has a valid price. The upgrade flash can hide a lock.
        gap = False
        for x in range(149, 1100, 225):
            if self._card_marker(ARTENA_SILVER, x):
                if gap:
                    return False, None
            else:
                gap = True
        if self._card_marker(ARTENA_LOCK, 149):
            return True, None
        # A red price only rules out this card. Later cards can cost less.
        visible = ARTENA_SILVER.match_template_color(image)
        for title in self.UPGRADES:
            # The carousel compacts immediately when a card becomes locked.
            # Search a local copy so offsets never leak into the next frame.
            label = copy(title.matched_button)
            label.load_search((66, 369, 1145, 399))
            if not label.match_template_color(image):
                continue
            x = sum(label.button[::2]) // 2
            if not 112 <= x <= 1153:
                continue
            visible = True
            if self._can_upgrade(x):
                return True, ClickButton((x - 32, 619, x + 32, 637), name=title.name)
        # New skills can appear before we have a localized title. Only the
        # aligned first slot with silver, gold digits and a lit arrow qualifies.
        if self._can_upgrade(149):
            return True, ClickButton((117, 619, 181, 637), name="ARTENA_FIRST_UPGRADE")
        return visible or ARTENA_CARD.match_template_color(image), None

    def _can_upgrade(self, x):
        return (self._card_marker(ARTENA_SILVER, x) and self._card_marker(ARTENA_AFFORDABLE, x)
                and self.image_color_count((x - 46, 616, x + 42, 642), (255, 221, 93), count=12))

    def _card_marker(self, template, x):
        for frame in template.buttons:
            marker = copy(frame)
            left, top, right, bottom = area_offset(marker.area, (x - 149, 0))
            marker.load_search((left - 6, top - 12, right + 6, bottom + 12))
            if marker.match_template_color(self.device.image):
                return True
        return False

    def _delivery_ready(self):
        # Each fully visible card needs its own delivery caption, red dot
        # and illuminated border. Ignore the clipped fifth card.
        image = self.device.image
        for dx in range(0, 4 * 211, 211):
            border = (148 + dx, 250, 151 + dx, 365)
            if not any(self.image_color_count(border, color, threshold=27, count=44)
                       for color in ((255, 213, 139), (255, 220, 171))):
                continue
            for template in (ARTENA_DELIVERY, ARTENA_DOT):
                marker = copy(template.matched_button)
                marker.load_search(area_offset(marker.search, (dx, 0)))
                if not marker.match_template_color(image):
                    break
            else:
                return ClickButton((226 + dx, 464, 262 + dx, 495), name="ARTENA_CLAIM")
        return None

    def _completed_deliveries(self):
        # Count the visible labels, including the partially clipped
        # fifth card. A sixth card can move off screen after a reorder.
        count = 0
        for dx in range(0, 5 * 211, 211):
            marker = copy(ARTENA_COMPLETE.matched_button)
            # The overseas sample has the stamp in column three.
            center = sum(marker.area[::2]) // 2
            marker.load_search(area_offset(marker.search, (244 + dx - center, 0)))
            if marker.match_template_color(self.device.image):
                count += 1
        return count

    def _challenge_ready(self):
        # The same button pulses between dark and gold. Only four green
        # stars indicate a complete set, not a match to the button outline.
        return all(self.image_color_count((x - 8, 145, x + 8, 161), (121, 155, 47), threshold=65, count=8)
                   for x in (604, 628, 652, 676))

    def _strike(self, image, last_progress):
        progress = (image[550:580, 565:716, 0] > 220).tobytes()
        if progress != last_progress and last_progress is not None:
            self.device.click_record_remove(ARTENA_STRIKE)
        self._tap(ARTENA_STRIKE, interval=0.36)
        return progress

    def _price(self, choice):
        x = sum(choice.button[::2]) // 2
        return (self.device.image[617:641, x - 44:x + 38, 1] > 180).tobytes()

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
        payment = None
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
            workshop = ARTENA_CHECK.match_template_color(image) and ARTENA_INFO.match_template_color(image)
            storage_visible = workshop and ARTENA_STORAGE.match_template_color(image)
            if idle is not None and not leaving:
                # Reserve navigation time. Once interrupted we only close
                # panels, confirm outstanding clicks or finish a timed round.
                leaving = budget.reached() or idle.should_yield(reserve=5)
                if leaving and idle.report:
                    idle.report("yielding")
            if opening_panel is not None and opening_panel.reached():
                opening_panel = None
            if storage_visible:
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
                logger.warning("Artena: no confirmed progress for 15s")
                raise GameStuckError("Artena forge")
            # A new quest or order can light up on the old workshop
            # frame just as a panel opens. Don't tap through its animation.
            if ARTENA_DAILY_CHECK.match_template_color(image):
                opening_panel = None
                # The old list briefly reappears after a dismissal. Its
                # reward dots are no longer actionable.
                if closing_orders or (leaving and daily_pending is None):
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
                    self._tap(ARTENA_DISMISS)
                    continue
                if not ARTENA_DAILY.match_template_color(image):
                    continue
                # Card outlines and captions match during the fade-in,
                # before the red dots become visible.
                if not self.image_color_count((207, 402, 284, 428), (107, 96, 88), threshold=35, count=30):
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
                    self._tap(ARTENA_DISMISS)
                    continue
                if self._tap(ARTENA_BEGIN):
                    challenge_attempted = True
                    challenge_retry = Timer(180).start()
                continue
            if ARTENA_RETRY.match_template_color(image) and ARTENA_CHECK.match_template_color(image):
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
                         and self.image_color_count((286, 179, 353, 245), (248, 248, 246), threshold=20, count=4000))
                if leaving or empty:
                    from_full = False
                    opening_panel = None
                    self._tap(ARTENA_DISMISS)
                elif ARTENA_SELL.match_template_color(image):
                    opening_panel = None
                    pending_sale = self._tap(ARTENA_SELL)
                continue
            if ARTENA_UPGRADES.match_template_color(image) and ARTENA_CHECK.match_template_color(image):
                opening_panel = None
                # The old carousel stays visible as it fades out. A click
                # on a stale offer could land on storage underneath it.
                if closing or (leaving and payment is None):
                    self._tap(self.CLOSE_UPGRADES)
                    continue
                # A tap is not a purchase receipt. Do not issue another
                # payment until the selected offer actually changes.
                # The header appears before any of the cards. A blank
                # carousel cannot establish that all upgrades are locked.
                visible, choice = self._upgrade_choice()
                if not visible:
                    next_offer = None
                    continue
                offer = (choice.name, self._price(choice)) if choice else None
                if payment is not None:
                    if offer == payment:
                        next_offer = None
                        continue
                    # A price change can precede the carousel moving. Require
                    # the same new offer and slot twice before paying again.
                    # A confirmed change is enough to yield to the scheduler.
                    if not leaving and not budget.reached():
                        current = (offer, choice.button[0] // 225 if choice else None)
                        if current != next_offer:
                            next_offer = current
                            settling.reset()
                            continue
                        if not settling.reached():
                            continue
                        # Several levels can be affordable in succession.
                        # Only retire clicks for this skill once its changed
                        # price has been seen twice in the settled carousel.
                        if offer and offer[0] == payment[0] and offer[1] != payment[1]:
                            self.device.click_record_remove(choice)
                    next_offer = None
                    payment = None
                    stalled.reset()
                if choice and not leaving and not budget.reached():
                    if self._tap(choice):
                        payment = offer
                else:
                    check_upgrades = False
                    automatic = None
                    closing = self._tap(self.CLOSE_UPGRADES)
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
