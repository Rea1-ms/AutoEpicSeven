"""Simplified Chinese forge replay on both servers. Every frame is supplied independently of requested actions."""

import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

from module.base.utils import area_in_area, area_offset
from module.config import server
from module.device.device import Device
from module.exception import GameStuckError
from module.idle import IdleWindow
from module.ocr.ocr import Ocr
from tasks.activity.artena_forge import ArtenaForge, lobby_storage_full
from tasks.activity.artena_schedule import ForgeSchedule
from tasks.activity.assets.assets_activity_artena_forge import (
    ARTENA_CHECK,
    ARTENA_FEVER,
    ARTENA_SILVER,
    ARTENA_UPGRADES,
    MAIN_GOTO_ARTENA,
)
from tasks.base.route_entry import match_route_entry
from tests.support.interaction import InteractionReplay, scene
from tests.support.offline import ROOT, ControlledClock, fixture_image

MANIFEST = ROOT / "tests/fixtures/historical/manifest.json"


class ForgeReplay(InteractionReplay):
    click_record_remove = Device.click_record_remove

    def screenshot(self):
        super().screenshot()
        self.image = fixture_image(MANIFEST, "artena-" + self.frame["name"])
        # Model intermediate frames without editing any fixture. Keep the
        # clipped sixth card intact when all five full buttons lock at once.
        if slots := self.frame.get("lock_slots"):
            button = fixture_image(MANIFEST, "artena-locked")[600:651, 60:236]
            for slot in slots:
                self.image[600:651, 60 + slot * 225:236 + slot * 225] = button
        if self.frame.get("hide_arrows"):
            for slot in range(5):
                self.image[579:645, 194 + slot * 225:230 + slot * 225] = 0


class ArtenaTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(server.set_lang, server.lang)
        server.set_lang("cn")
        self.clock = ControlledClock()
        self.clock.__enter__()
        self.addCleanup(self.clock.__exit__, None, None, None)

    def replay(self, *names):
        replay = ForgeReplay(ArtenaForge, [scene(name=n) for n in names], self.clock)
        replay.task.config.Emulator_PackageName = "CN-Official"
        replay.task.handle_ui_recovery = lambda: False
        return replay

    def overseas(self, *names):
        server.set_lang("global_cn")
        replay = self.replay(*("intl-" + name for name in names))
        replay.task.config.Emulator_PackageName = "OVERSEA-Play"
        return replay

    def test_lobby_requires_complete_equal_counts_before_wake(self):
        from aes import AutoEpicSeven

        for replay, other in ((self.replay, "artena-intl-badge"), (self.overseas, "artena-badge")):
            runner = object.__new__(AutoEpicSeven)
            runner.device = replay("badge")
            runner.config = runner.device.task.config
            runner.config.Emulator_Serial = "replay"
            job = next(item for item in runner.idle_tasks if item.command == "idle_artena_forge")
            full = runner.device.image
            # Preserve the actual anvil, red background and separator. The
            # other capture supplies real, differently valued digit shapes.
            alternate = fixture_image(MANIFEST, other)
            missing = full.copy()
            missing[594:612, 950:980] = full[603, 953]
            dot = full.copy()
            dot[594:612, 988:1019] = full[603, 1016]
            dot[602, 1000] = 255
            partial = full.copy()
            partial[594:612, 1004:1019] = full[603, 1016]
            clipped = full.copy()
            clipped[594:612, 950:965] = full[603, 953]
            different = full.copy()
            different[594:612, 988:1019] = alternate[594:612, 988:1019]
            # Synthetic 170/170 on both layouts uses the final zero of
            # 100/100 and the first two digits of 175/175 on each side.
            zero, digits = (full, alternate) if replay == self.replay else (alternate, full)
            mixed = full.copy()
            for left in (956, 988):
                mixed[594:612, left:left + 16] = digits[594:612, left:left + 16]
                mixed[594:612, left + 16:left + 24] = zero[594:612, left + 16:left + 24]
            for mode, unchanged in (("normal", None), ("smart", datetime.max)):
                runner.config.cross_get = lambda *a, mode=mode, **kw: mode
                job.describe(runner)
                runner._forge_schedule.ready_at = datetime.max
                for label, image, wake in (
                    ("full", full, True), ("missing stock", missing, False), ("one dot", dot, False),
                    ("partial capacity", partial, False), ("partial stock", clipped, False),
                    ("different", different, False), ("mixed", mixed, True),
                    ("shifted", np.roll(full, (5, -173), axis=(0, 1)), True),
                    ("stale", np.roll(missing, (5, -173), axis=(0, 1)), False),
                ):
                    with self.subTest(lang=server.lang, mode=mode, case=label):
                        runner.device.image = image
                        self.assertEqual(job.ready_at(runner), datetime.min if wake else unchanged)
                        self.assertFalse(runner.device.actions)
                        self.assertEqual(runner._forge_schedule.ready_at, datetime.max)

    def _price_targets(self, frame, count):
        # Read the two source images independently of generated offsets,
        # upgrade selection and the mutable Button held by the click request.
        folder = ROOT / "assets/share/activity/artena_forge"
        with Image.open(folder / "ARTENA_SILVER.BUTTON.png") as attribute:
            price = attribute.convert("RGB").getbbox()
        with Image.open(folder / "ARTENA_SILVER.png") as source:
            source = source.convert("RGB")
            x, y, _, _ = source.getbbox()
            coin = np.asarray(source.crop(source.getbbox()))
        targets = []
        for slot in range(count):
            left = slot * 225
            scores = cv2.matchTemplate(frame[600:655, left:left + 225], coin, cv2.TM_CCOEFF_NORMED)
            _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
            self.assertGreaterEqual(score, 0.85)
            targets.append(area_offset(price, (left + dx - x, 600 + dy - y)))
        return targets

    def test_lobby_badge_follows_entry(self):
        for replay in (self.replay, self.overseas):
            full = replay("badge").image
            plain = replay("no-badge").image
            with self.subTest(lang=server.lang):
                self.assertTrue(lobby_storage_full(full))
                with patch.object(Ocr, "ocr_single_line", side_effect=AssertionError("No badge to read")):
                    self.assertFalse(lobby_storage_full(plain))
                no_capacity = full.copy()
                no_capacity[595:612, 988:1019] = (147, 13, 15)
                self.assertFalse(lobby_storage_full(no_capacity))
                moved = np.roll(full, (5, -173), axis=(0, 1))
                self.assertTrue(lobby_storage_full(moved))
                entry = match_route_entry(MAIN_GOTO_ARTENA, moved)
                self.assertTrue(area_in_area(entry.button, (790, 625, 837, 668), threshold=0))
                # A neighbouring notification (including another complete
                # badge) cannot authorize the current anvil or a missing one.
                moved[659:, 765:860] = 0
                with patch.object(Ocr, "ocr_single_line", side_effect=AssertionError("Missing entrance")):
                    self.assertFalse(lobby_storage_full(moved))
                self.assertIsNone(match_route_entry(MAIN_GOTO_ARTENA, moved))
                moved[655:] = plain[655:]
                self.assertFalse(lobby_storage_full(moved))
                for color in ((147, 13, 15), (132, 39, 32)):
                    noisy = plain.copy()
                    noisy[588:616, 940:1028] = color
                    self.assertFalse(lobby_storage_full(noisy))
                    noisy[598:604, 997:1004] = 255
                    self.assertFalse(lobby_storage_full(noisy))
                self.assertFalse(lobby_storage_full(full[:300]))
                # Changing only the tap target cannot affect badge detection.
                with patch.object(MAIN_GOTO_ARTENA.matched_button, "_button", (0, 0, 5, 5)):
                    self.assertTrue(lobby_storage_full(full))

    def test_panel_and_price_targets(self):
        self.assertIsNone(self.replay("middle-lock").task._upgrade_choice())
        for replay, name in ((self.replay, "offers"), (self.overseas, "speed")):
            r = replay(name, "poor", "poor", "start")
            with self.subTest(lang=server.lang):
                original = r.image.copy()
                choices = sorted(r.task._upgrade_choice(), key=lambda c: c.button[0])
                self.assertEqual(len(choices), 4 if name == "offers" else 5)
                # Move each card independently; keep the header fixed.
                offsets = ((4, 2), (-3, 1), (2, -2), (-4, -1), (1, 3))
                for slot, (dx, dy) in enumerate(offsets):
                    left = 45 + slot * 225
                    card = original[357:677, left:left + 205]
                    r.image[357:677, left:left + 205] = np.roll(card, (dy, dx), axis=(0, 1))
                moved = sorted(r.task._upgrade_choice(), key=lambda c: c.button[0])
                self.assertEqual([c.name for c in moved], [c.name for c in choices])
                with patch.object(ArtenaForge, "UPGRADES", ()):
                    first, = r.task._upgrade_choice()
                    self.assertEqual((first.name, first.button), ("ARTENA_FIRST_UPGRADE", moved[0].button))
                with patch.object(r, "click", wraps=r.click) as clicks:
                    self.assertTrue(r.task.forge(1.4))
                # The CN wallet permits only two of four. Every selected
                # skill must retain its own match up to the device call.
                paid = moved[:2] if name == "offers" else moved
                actual = [(call.args[0].name, call.args[0].button) for call in clicks.call_args_list[:-1]]
                self.assertEqual(actual, [(c.name, c.button) for c in reversed(paid)])
                self.assertEqual([c.button for c in choices], self._price_targets(original, len(choices)))
                self.assertEqual([button for _, button in actual], [
                    area_offset(target, offset) for target, offset in
                    zip(self._price_targets(original, len(paid)), offsets)
                ][::-1])
                self.assertEqual(r.actions[-1], (2, "ARTENA_CLOSE_UPGRADES"))
                r.image = original
                self.assertEqual([c.button for c in choices],
                                 sorted(c.button for c in r.task._upgrade_choice()))
                for i, (before, after) in enumerate(zip(choices, moved)):
                    self.assertEqual(after.button, area_offset(before.button, offsets[i]))
                    self.assertEqual(after.area, area_offset(before.area, offsets[i]))
                    # The price strip lies between the coin and the animated arrow.
                    self.assertTrue(area_in_area(before.button, area_offset((105, 612, 196, 646), (i * 225, 0)), 0))
                    self.assertNotEqual(before.area, before.button)
                target = ARTENA_SILVER.matched_button
                with patch.object(target, "_button", (135, 621, 172, 634)):
                    adjusted = min(r.task._upgrade_choice(), key=lambda c: c.button[0])
                    self.assertEqual(adjusted.button, (135, 621, 172, 634))
                    self.assertEqual(adjusted.area, choices[0].area)

                r = replay("poor", "poor", "start")
                r.image = np.roll(r.image, (4, 6), axis=(0, 1))
                with patch.object(r, "click", wraps=r.click) as clicks:
                    self.assertGreater(r.task._read_window(), 0)
                self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES")])
                close = clicks.call_args.args[0]
                self.assertEqual(close.area, area_offset(ARTENA_UPGRADES.area, (6, 4)))
                self.assertTrue(area_in_area(close.button, (190, 113, 440, 180), 0))
                self.assertNotEqual(close.area, close.button)
                r = replay("poor", "start")
                r.image //= 2
                self.assertGreater(r.task._read_window(), 0)
                self.assertEqual(r.actions, [])
                r = replay("poor", "start")
                r.image[110:160, 253:344] = 0
                self.assertGreater(r.task._read_window(), 0)
                r.task._close_upgrades()
                self.assertEqual(r.actions, [])
                r = replay(name)
                # Moving only a coin beyond the slot's calibrated search
                # cannot borrow the last successful coin or a neighbour.
                r.image[606:649, 65:110] = np.roll(r.image[606:649, 65:110], 10, axis=1)
                self.assertIsNone(r.task._upgrade_choice())
                r = replay(name)
                r.image[365:406] = np.roll(r.image[365:406], 10, axis=1)
                self.assertIsNone(r.task._upgrade_choice())
                r = replay(name)
                r.image[367:403, 60:233] = 255
                self.assertIsNone(r.task._upgrade_choice())

    def test_shifted_delivery_targets(self):
        for replay, name, slot in ((self.replay, "daily", 0), (self.replay, "fourth", 0),
                                   (self.overseas, "five", 0), (self.overseas, "five", 3)):
            r = replay(name)
            with self.subTest(name=name, slot=slot):
                # The fourth CN delivery has moved to slot one. For a
                # separate last-slot case hide only the preceding dots.
                for i in range(slot):
                    left = 205 + 211 * i
                    r.image[437:459, left:left + 18] = 0
                before = r.task._delivery_ready()
                self.assertTrue(area_in_area(before.button, area_offset((211, 458, 277, 510), (slot * 211, 0)), 0))
                r.image = np.roll(r.image, (4, -5), axis=(0, 1))
                after = r.task._delivery_ready()
                self.assertEqual(after.button, area_offset(before.button, (-5, 4)))
                self.assertNotEqual(after.area, after.button)

    def test_overseas_workshop(self):
        self.assertTrue(MAIN_GOTO_ARTENA.match_template_color(self.overseas("home").image))
        for name, minutes in (("start", 121), ("ready", 120), ("clock", 108)):
            with self.subTest(name=name):
                self.assertEqual(self.overseas(name).task._read_window(), 41 * 86400 + minutes * 60)
        r = self.overseas("start", "level", "full", "box", "ready", "claimed")
        self.assertTrue(r.task.forge(2.4))
        self.assertEqual(r.actions, [(0, "ARTENA_STRIKE"), (1, "ARTENA_DISMISS"), (2, "ARTENA_STORAGE"),
                                     (3, "ARTENA_SELL"), (4, "ARTENA_QUEST_READY")])

    def test_overseas_sale_and_daily_receipt(self):
        r = self.overseas("full100", "box-opening", "sell100", "reset", "lv27", "notice", "five",
                          "toast", "toast", "complete", "resume")
        self.assertTrue(r.task.forge(4.9))
        self.assertEqual(r.actions, [(0, "ARTENA_STORAGE"), (2, "ARTENA_SELL"), (3, "ARTENA_UPGRADE"),
                                     (4, "ARTENA_CLOSE_UPGRADES"), (5, "ARTENA_ORDERS"),
                                     (6, "ARTENA_CLAIM"), (9, "ARTENA_DISMISS")])
        self.assertEqual(self.overseas("complete").task._completed_deliveries(), 5)

        # The receipt is followed by a long toast and a slow return. Only
        # the confirmed return, not another dismissal tap, buys time to open
        # the next drawer.
        r = self.overseas("notice", "five", "toast", "complete", "reset", "lv27", "resume")
        for frame, delay in zip(r.frames[1:], (2, 2, 9, 2, 5, 1)):
            frame["seconds"] = delay
        self.assertTrue(r.task.forge(20.9))
        self.assertEqual(r.actions, [(0, "ARTENA_ORDERS"), (1, "ARTENA_CLAIM"), (3, "ARTENA_DISMISS"),
                                     (4, "ARTENA_UPGRADE"), (5, "ARTENA_CLOSE_UPGRADES")])

    def test_overseas_challenge(self):
        r = self.overseas("poor", "unlocked", "requirements", "countdown", "timed", "success", "after")
        self.assertTrue(r.task.forge(2.9))
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_CHALLENGE"),
                                     (2, "ARTENA_BEGIN"), (4, "ARTENA_STRIKE"), (5, "ARTENA_SUCCESS_CONFIRM")])

    def test_overseas_upgrades_and_orders(self):
        for name, expected in (("power", "ARTENA_POWER"), ("arrow", "ARTENA_POWER"), ("speed", "ARTENA_SPEED")):
            with self.subTest(name=name):
                self.assertEqual(self.overseas(name).task._upgrade_choice()[0].name, expected)
        self.assertEqual(self.overseas("locked").task._upgrade_choice(), [])
        r = self.overseas("speed", "speed", "moving", "poor", "poor", "after")
        self.assertTrue(r.task.forge(2.4))
        self.assertEqual(r.actions, [(0, "ARTENA_PASSION"), (0, "ARTENA_RECOVERY"), (0, "ARTENA_BAG"),
                                     (0, "ARTENA_FOOTWORK"), (0, "ARTENA_SPEED"), (4, "ARTENA_CLOSE_UPGRADES")])
        snack = self.overseas("snack").task
        self.assertEqual(snack._upgrade_choice()[0].name, "ARTENA_SNACK")
        r = self.overseas("snack", "snack-locked", "snack-locked", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_SNACK"), (2, "ARTENA_CLOSE_UPGRADES")])
        with patch.object(ArtenaForge, "UPGRADES", ()):
            self.assertEqual(snack._upgrade_choice()[0].name, "ARTENA_FIRST_UPGRADE")
            self.assertIsNone(self.overseas("spent").task._upgrade_choice())
            self.assertIsNone(self.overseas("moving").task._upgrade_choice())
            self.assertEqual(self.overseas("locked").task._upgrade_choice(), [])
        self.assertIsNone(self.overseas("moving").task._upgrade_choice())
        self.assertEqual(self.overseas("cheaper").task._upgrade_choice()[0].name, "ARTENA_SPEED")
        # The redaction clips the wallet on this frame. Even with five
        # bright arrows, only the first priority card is safe to request.
        sorted_panel = self.overseas("sorted").task
        self.assertIsNone(sorted_panel._silver_digits())
        prices = {c.name: sorted_panel._price(c) for c in sorted_panel._upgrade_choice()}
        # The two renderings of 100 have different edge pixels. A move
        # between those slots must not look like a change from 100 to 110.
        self.assertTrue(sorted_panel._same_price(prices["ARTENA_SPEED"], prices["ARTENA_RECOVERY"]))
        self.assertFalse(sorted_panel._same_price(prices["ARTENA_SPEED"], prices["ARTENA_POWER"]))
        r = self.overseas("moving", "sorted", "spent", "poor", "poor", "after")
        self.assertTrue(r.task.forge(2.4))
        self.assertEqual(r.actions, [(1, "ARTENA_POWER"), (4, "ARTENA_CLOSE_UPGRADES")])
        r = self.overseas("arrow", "locked", "locked", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_POWER"), (2, "ARTENA_CLOSE_UPGRADES")])
        partial = self.overseas("partial").task
        self.assertEqual(partial._completed_deliveries(), 3)
        self.assertIsNone(partial._delivery_ready())
        ready = self.overseas("daily").task
        self.assertEqual(ready._completed_deliveries(), 3)
        self.assertEqual(ready._delivery_ready().name, "ARTENA_CLAIM")

        # A delayed drawer must still get its local receipt timeout. A
        # repeated price is not a second payment, even after the cooldown.
        r = self.overseas("after", "sorted", "sorted", "sorted", "after")
        for frame, delay in zip(r.frames[1:], (10, 2.5, 4, 1)):
            frame["seconds"] = delay
        self.assertTrue(r.task.forge(17.4))
        self.assertEqual(r.actions, [(0, "ARTENA_UPGRADE"), (1, "ARTENA_POWER"), (3, "ARTENA_CLOSE_UPGRADES")])

        r = self.overseas("locked", "locked", "locked")
        r.frames[1]["seconds"] = r.frames[2]["seconds"] = 8
        with self.assertRaisesRegex(GameStuckError, "Artena forge"):
            r.task.forge(60)
        self.assertEqual(r.clicks("ARTENA_CLOSE_UPGRADES"), [0, 1])

    def test_forge_sale_and_quest(self):
        r = self.replay("start", "level", "full", "full", "box", "box", "ready", "ready", "claimed")
        self.assertTrue(r.task.forge(3.9))
        self.assertEqual(r.actions, [(0, "ARTENA_STRIKE"), (1, "ARTENA_DISMISS"), (2, "ARTENA_STORAGE"),
                                     (4, "ARTENA_SELL"), (6, "ARTENA_QUEST_READY")])
        self.assertEqual(r.index, 8)
        # A fresh automatic craft may finish before we see the empty box.
        self.assertFalse(self.replay("full").task._sale_confirmed(True))
        self.assertFalse(self.replay("refill").task._sale_confirmed(False))
        r = self.replay("full", "box", "refill", "claimed")
        self.assertTrue(r.task.forge(0.9))
        self.assertEqual(r.actions, [(0, "ARTENA_STORAGE"), (1, "ARTENA_SELL"), (2, "ARTENA_QUEST_READY")])
        r = self.replay("full", "box", "late-sale", "ready", "claimed")
        self.assertTrue(r.task.forge(0.9))
        self.assertEqual(r.actions, [(0, "ARTENA_STORAGE"), (1, "ARTENA_SELL"), (3, "ARTENA_QUEST_READY")])

    def test_upgrade_batch_budget(self):
        panel = self.replay("offers").task
        choices = panel._upgrade_choice()
        self.assertEqual([c.name for c in choices],
                         ["ARTENA_POWER", "ARTENA_PRECISION", "ARTENA_CRITICAL", "ARTENA_BAG"])
        # Each card costs 100 but the wallet contains just 250. Reserve
        # by priority first, then reverse the physical order, not vice versa.
        self.assertEqual([c.name for c in panel._upgrade_batch(choices)], ["ARTENA_PRECISION", "ARTENA_POWER"])
        self.assertEqual([c.name for c in panel._upgrade_batch(choices, {"ARTENA_BAG"})], ["ARTENA_POWER"])
        with patch("tasks.activity.artena_forge.Ocr") as ocr:
            read = ocr.return_value.ocr_multi_lines
            for wallet, prices, expected in (
                ("0", ["100"] * 4, []),
                ("200", ["100", "150", "100", "100"], ["ARTENA_CRITICAL", "ARTENA_POWER"]),
                ("2.64M", ["1,300,000", "1,330,001", "1,330,000", "100"], ["ARTENA_CRITICAL", "ARTENA_POWER"]),
                ("250", ["100", "?", "100", "100"], ["ARTENA_POWER"]),
            ):
                with self.subTest(wallet=wallet):
                    read.return_value = [(text, 0.99) for text in [wallet, *prices]]
                    self.assertEqual([c.name for c in panel._upgrade_batch(choices)], expected)
            read.return_value = [("250", 0.4)] + [("100", 0.99)] * 4
            self.assertEqual(panel._upgrade_batch(choices), choices[:1])
            self.assertEqual(read.call_count, 5)
            self.assertTrue(all(len(call.args[0]) == 5 for call in read.call_args_list))

    def test_upgrade_continues_after_full_row(self):
        # A real smart-idle entry and exit surround simulated intermediate
        # frames. Each transient lasts longer than the usual settling check.
        for transient in ({"lock_slots": range(5)}, {"hide_arrows": True}):
            with self.subTest(transient=transient):
                r = self.replay("before-panel", "tier-two", "tier-two", "tier-two",
                                "middle-sorted", "middle-sorted", "recovery-2", "recovery-2",
                                "poor", "poor", "before-panel")
                for frame in r.frames[2:4]:
                    frame.update(transient)
                window = IdleWindow(datetime.max, lambda: False)
                with patch.object(ArtenaForge, "_challenge_ready", return_value=False):
                    self.assertTrue(r.task.forge(120, mode="smart", idle=window))
                # Snack and footwork did not change price after sliding left.
                # The second row must neither replay them nor close early.
                self.assertEqual(r.actions, [
                    (0, "ARTENA_UPGRADE"),
                    (1, "ARTENA_FOOTWORK"), (1, "ARTENA_BREAKTHROUGH"), (1, "ARTENA_SNACK"),
                    (1, "ARTENA_ANVIL"), (1, "ARTENA_HAMMER"),
                    (5, "ARTENA_RECOVERY"), (5, "ARTENA_STAMINA"), (5, "ARTENA_BAG"),
                    (7, "ARTENA_PASSION"), (7, "ARTENA_RECOVERY"),
                    (9, "ARTENA_CLOSE_UPGRADES"),
                ])
                self.assertEqual(r.index, 10)

    def test_upgrade_waits_for_partial_batch(self):
        r = self.replay("recovery-1", "recovery-1", "recovery-1", "recovery-2", "recovery-2",
                        "poor", "poor", "after")
        # Only passion locks. Recovery still shows its previous 240 price
        # for two frames before the next level is available for 280.
        for frame in r.frames[1:5]:
            frame["lock_slots"] = (1,)
        self.assertTrue(r.task.forge(3.4))
        self.assertEqual(r.actions, [(0, "ARTENA_PASSION"), (0, "ARTENA_RECOVERY"),
                                     (4, "ARTENA_RECOVERY"), (6, "ARTENA_CLOSE_UPGRADES")])

    def test_upgrade_partial_debit(self):
        # Both offers were tapped. Only the second card has locked, and the
        # first still has its original price. Mock the wallet separately
        # from the pixels so that the delay never implies a missed payment.
        for balance, attempts in (("22,935", 2), ("22,695", 1), ("23,035", 1)):
            with self.subTest(balance=balance):
                r = self.replay(*(["recovery-1"] * 8), "poor", "poor", "after")
                for frame in r.frames[1:8]:
                    frame["lock_slots"] = (1,)

                def read(fields, r=r, balance=balance):
                    numbers = ["23,035" if r.index == 0 else balance, "240", "100"]
                    return [(value, 0.99) for value in numbers[:len(fields)]]

                with patch("tasks.activity.artena_forge.Ocr") as ocr:
                    ocr.return_value.ocr_multi_lines.side_effect = read
                    self.assertTrue(r.task.forge(4.9))
                self.assertEqual(r.clicks("ARTENA_PASSION"), [0])
                self.assertEqual(len(r.clicks("ARTENA_RECOVERY")), attempts)
                self.assertEqual(r.clicks("ARTENA_RECOVERY")[0], 0)
                if attempts == 2:
                    self.assertGreaterEqual(r.clicks("ARTENA_RECOVERY")[1], 4)
                self.assertEqual(r.clicks("ARTENA_CLOSE_UPGRADES"), [9])

        # The reported wallet and five prices are text observations only.
        # Use existing cards for the five identities, not as a live receipt.
        panel = self.replay("tier-two").task
        choices = panel._upgrade_choice()
        names = [c.name for c in choices]
        with patch("tasks.activity.artena_forge.Ocr") as ocr:
            def quote(wallet, *costs):
                ocr.return_value.ocr_multi_lines.return_value = [(text, 0.99) for text in [wallet, *costs]]
                return panel._upgrade_quote(choices[:len(costs)])

            initial = quote("706.71M", "17.30M", "12.00M", "14.95M", "9.90M", "13.85M")
            self.assertEqual(len(panel._upgrade_batch(choices, quote=initial)), 5)
            for wallet, expected in (("692.86M", True), ("638.71M", False), ("706.71M", False)):
                current = quote(wallet, "17.30M", "12.00M", "14.95M", "9.90M")
                self.assertEqual(initial.missed(current, names, names[:4]), expected)
            for start, end, costs in (
                ("1,000", "900", ("100", "100")),
                ("1,000", "700", ("100", "200", "300")),
                ("706.71M", "705.71M", ("1.02M", "1.00M")),
            ):
                before = quote(start, *costs)
                after = quote(end, *costs[:-1])
                self.assertFalse(before.missed(after, names[:len(costs)], names[:len(costs) - 1]))

    def test_upgrade_conflicting_balance(self):
        r = self.replay("tier-two", "speed", "speed", "speed", "speed", "speed", "poor", "poor", "after")
        original = Ocr.ocr_multi_lines
        observed = []

        def read(ocr, fields):
            amounts = original(ocr, fields)
            observed.append(r.index)
            if r.index == 2:
                # The first observation of row two contradicts its bright
                # arrows. Never pay based on zero or treat it as final.
                amounts[0] = ("0", 0.99)
            return amounts

        with patch.object(Ocr, "ocr_multi_lines", read):
            self.assertTrue(r.task.forge(3.9))
        self.assertEqual(observed[:2], [0, 2])
        self.assertEqual(len(r.actions), 10)
        self.assertEqual(r.clicks("ARTENA_CLOSE_UPGRADES"), [7])
        second = r.actions[5:9]
        self.assertIn(second[0][0], (3, 4, 5))
        self.assertEqual(second, [(second[0][0], name) for name in
                                  ("ARTENA_STAMINA", "ARTENA_SPEED", "ARTENA_DOUBLE", "ARTENA_JUMP_UP")])

        # A completely stale row must have a bounded exit without a
        # second payment, even if the ordinary click interval has elapsed.
        r = self.replay("tier-two", "tier-two", "tier-two", "after")
        r.frames[1]["seconds"] = 2.5
        r.frames[2]["seconds"] = 4
        self.assertTrue(r.task.forge(6.9))
        self.assertEqual([frame for frame, _ in r.actions], [0] * 5 + [2])
        self.assertEqual(r.clicks("ARTENA_CLOSE_UPGRADES"), [2])

    def test_upgrade_price_and_reorder(self):
        r = self.replay("blank", "fading", "offers", "offers", "locked", "speed", "speed",
                        "poor", "poor", "offers", "after")
        with patch.object(r.task, "_silver_digits", wraps=r.task._silver_digits) as wallet:
            self.assertTrue(r.task.forge(4.9))
        self.assertEqual(wallet.call_count, 2)
        self.assertEqual(r.actions, [(2, "ARTENA_PRECISION"), (2, "ARTENA_POWER"),
                                     (6, "ARTENA_STAMINA"), (6, "ARTENA_SPEED"), (6, "ARTENA_DOUBLE"), (6, "ARTENA_JUMP_UP"),
                                     (8, "ARTENA_CLOSE_UPGRADES")])
        self.assertIsNone(self.replay("middle-lock").task._upgrade_choice())
        r = self.replay("middle-lock", "middle-sorted", "poor", "poor", "after")
        with patch.object(r, "click", wraps=r.click) as clicks:
            self.assertTrue(r.task.forge(1.9))
        self.assertEqual(r.actions, [(1, "ARTENA_RECOVERY"), (1, "ARTENA_STAMINA"), (1, "ARTENA_BAG"),
                                     (1, "ARTENA_FOOTWORK"), (1, "ARTENA_SNACK"), (3, "ARTENA_CLOSE_UPGRADES")])
        sorted_frame = fixture_image(MANIFEST, "artena-middle-sorted")
        self.assertEqual([call.args[0].button for call in clicks.call_args_list[:-1]],
                         self._price_targets(sorted_frame, 5)[::-1])
        for slot, call in zip(reversed(range(5)), clicks.call_args_list[:-1]):
            self.assertTrue(area_in_area(call.args[0].button, area_offset((105, 612, 196, 646), (slot * 225, 0)), 0))
        r = self.replay("recovery-1", "start")
        self.assertGreater(r.task._read_window(), 0)
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES")])
        # Ten successful earlier taps: a stale frame must not be clicked
        # again. Only recovery changes price, so passion stays pending
        # even after its original click interval has elapsed.
        r = self.replay("recovery-1", "recovery-1", "recovery-1", "recovery-2", "recovery-2", "recovery-2",
                        "poor", "poor", "after")
        r.click_record.extend(["ARTENA_RECOVERY"] * 10)
        self.assertTrue(r.task.forge(3.9))
        self.assertEqual(r.actions, [(0, "ARTENA_PASSION"), (0, "ARTENA_RECOVERY"), (4, "ARTENA_RECOVERY"),
                                     (7, "ARTENA_CLOSE_UPGRADES")])
        for name in ("speed", "lower"):
            panel = self.replay(name)
            choice = panel.task._upgrade_choice()[0]
            self.assertEqual(choice.name, "ARTENA_SPEED")
            self.assertTrue(550 < choice.button[0] < 600)
        self.assertEqual(self.replay("arrow-low").task._upgrade_choice()[0].name, "ARTENA_HAMMER")
        r = self.replay("tier-two", "arrow-low", "poor", "poor", "after")
        self.assertTrue(r.task.forge(1.9))
        self.assertEqual(r.actions, [(0, "ARTENA_FOOTWORK"), (0, "ARTENA_BREAKTHROUGH"), (0, "ARTENA_SNACK"),
                                     (0, "ARTENA_ANVIL"), (0, "ARTENA_HAMMER"), (3, "ARTENA_CLOSE_UPGRADES")])
        r = self.replay("before-panel", "late-notice", "poor", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_UPGRADE"), (2, "ARTENA_CLOSE_UPGRADES")])
        r = self.replay("empty", "after")
        self.assertTrue(r.task.forge(0.4))
        self.assertEqual(r.actions, [(0, "ARTENA_DISMISS")])

    def test_story_and_time(self):
        r = self.replay("home", "story", "confirm", "sliding", "start")
        self.assertTrue(MAIN_GOTO_ARTENA.match_template_color(r.image))
        self.assertLess(MAIN_GOTO_ARTENA.button[3], 661)
        self.assertFalse(ARTENA_CHECK.match_template_color(r.image))
        for expected in ("ARTENA_SKIP", "ARTENA_SKIP_CONFIRM"):
            r.screenshot()
            self.assertTrue(r.task._story())
            self.assertEqual(r.actions[-1][1], expected)
        r.screenshot()
        self.assertFalse(r.task._story())
        self.assertTrue(ARTENA_CHECK.match_template_color(r.image))
        self.assertEqual(r.task._read_window(), (40 * 24 + 14) * 3600 + 48 * 60)
        with patch("tasks.activity.artena_forge.Ocr") as ocr:
            for text, seconds in (("剩余7天0小时1分", 60), ("剩余7天0小时0分", 0),
                                  ("剩余36天7分", 29 * 86400 + 420), ("剩余36天", 29 * 86400),
                                  ("剩余36天60分", None), ("剩余", None), ("剩余7分", None),
                                  ("剩余6天23小时59分", 0), ("剩余天1小时5分", None)):
                ocr.return_value.ocr_single_line.return_value = text
                self.assertEqual(r.task._play_time(), seconds)

    def test_fever_only_when_ready(self):
        r = self.replay("poor", "fever", "fever", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_FEVER")])
        self.assertFalse(ARTENA_FEVER.match_template_color(r.image))

    def test_challenge_result_and_failure(self):
        for result, action in (("success", "ARTENA_SUCCESS_CONFIRM"), ("failed", "ARTENA_RETURN")):
            r = self.replay("poor", "unlocked", "requirements", "timed", result, "timed", "after")
            # A slow final strike and a slow transition back to the workshop
            # straddle a confirmed result and must not share one timeout.
            r.frames[4]["seconds"] = 8
            r.frames[5]["seconds"] = 8
            self.assertTrue(r.task.forge(17.9))
            self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_CHALLENGE"),
                                         (2, "ARTENA_BEGIN"), (3, "ARTENA_STRIKE"), (4, action)])

    def test_daily_receipt_and_reorder(self):
        r = self.replay("poor", "notice", "daily", "daily", "received", "reordered", "after")
        self.assertTrue(r.task.forge(2.9))
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_ORDERS"),
                                     (2, "ARTENA_CLAIM"), (5, "ARTENA_DISMISS")])
        r = self.replay("fourth", "fourth", "fourth-received", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_CLAIM"), (2, "ARTENA_DISMISS")])
        for extra in (("daily-three-claimed",), ()):
            r = self.replay("daily-three", *extra, "daily-three-sorted", "after")
            self.assertTrue(r.task.forge(0.9 + 0.5 * len(extra)))
            self.assertEqual(r.actions, [(0, "ARTENA_CLAIM"), (1 + len(extra), "ARTENA_DISMISS")])
        for receipt in ("daily-three-claimed", "daily-three-sorted"):
            self.assertEqual(self.replay(receipt).task._completed_deliveries(), 3)

        r = self.replay("poor", "notice", "daily-opening", "daily-loading", "partial", "daily-pair", "after")
        self.assertTrue(r.task.forge(2.9))
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_ORDERS"), (4, "ARTENA_DISMISS")])

    def test_idle_yields_on_panels_and_confirmed_sales(self):
        for frames, stop_at, expected in (
            (("full", "box", "after"), 1, [(0, "ARTENA_STORAGE"), (1, "ARTENA_DISMISS")]),
            (("full", "box", "box", "ready"), 2, [(0, "ARTENA_STORAGE"), (1, "ARTENA_SELL")]),
            (("offers", "offers", "locked", "poor", "after"), 1,
             [(0, "ARTENA_PRECISION"), (0, "ARTENA_POWER"), (3, "ARTENA_CLOSE_UPGRADES")]),
            (("daily", "daily", "received", "reordered", "after"), 1,
             [(0, "ARTENA_CLAIM"), (2, "ARTENA_DISMISS")]),
            (("requirements", "after"), 0, [(0, "ARTENA_DISMISS")]),
            (("unlocked",), 0, []),
        ):
            with self.subTest(frames=frames):
                r = self.replay(*frames)
                window = IdleWindow(datetime.max, lambda r=r, stop_at=stop_at: r.index >= stop_at)
                self.assertTrue(r.task.forge(3600, idle=window))
                self.assertEqual(r.actions, expected)
                self.assertEqual(r.index, len(frames) - 1)

        # A job can become due during a burst. Only requests actually
        # issued before the interruption may be waiting for a receipt.
        r = self.replay("offers", "offers", "poor", "after")
        window = IdleWindow(datetime.max, lambda: bool(r.actions))
        self.assertTrue(r.task.forge(3600, idle=window))
        self.assertEqual(r.actions, [(0, "ARTENA_PRECISION"), (2, "ARTENA_CLOSE_UPGRADES")])

    def test_passive_forging(self):
        from aes import AutoEpicSeven

        now = datetime(2026, 12, 12, 12)
        plan = ForgeSchedule()
        plan.depart(now, (3, 100))
        self.assertEqual(plan.ready_at, now + timedelta(seconds=150))
        self.assertIsNone(plan.describe("smart")["full_at"])
        self.assertEqual(plan.describe("smart")["storage"], (3, 100))
        later = now + timedelta(seconds=160)
        plan.arrive(later, (67, 100))
        plan.depart(later, (67, 100))
        self.assertEqual(plan.ready_at, later + timedelta(seconds=82))
        plan.login_seconds = 52
        plan.depart(later, (0, 100), close_game=True)
        self.assertEqual(plan.ready_at, later + timedelta(seconds=198))
        self.assertEqual(plan.describe("smart")["check_at"], plan.ready_at.timestamp())
        self.assertEqual(plan.describe("smart")["full_at"], (later + timedelta(seconds=250)).timestamp())
        self.assertIsNone(plan.describe("accelerated")["check_at"])
        self.assertIsNone(plan.describe("normal")["full_at"])
        plan.depart(later, (0, 100))
        self.assertEqual(plan.ready_at, later + timedelta(seconds=250))
        plan.arrive(later + timedelta(minutes=10), (100, 100))
        self.assertEqual(plan.seconds_per_item, 2.5)
        plan.depart(later, None)
        self.assertEqual(plan.ready_at, later + timedelta(seconds=90))
        self.assertIsNone(plan.describe("smart")["storage"])
        self.assertIsNone(plan.describe("smart")["full_at"])
        plan.depart(now, (10, 100), hit_rate=25590, box_value=390000)
        plan.arrive(later, (40, 100), hit_rate=25590, box_value=350000)
        self.assertEqual(plan.seconds_per_item, 2.5)
        plan.depart(later, (40, 100), hit_rate=33360, box_value=350000)
        self.assertIsNone(plan.seconds_per_item)
        self.assertEqual(ArtenaForge._number("33.36K/秒", suffix="/秒"), 33360)
        self.assertIsNone(ArtenaForge._number("33.36K", suffix="/秒"))
        self.assertIsNone(ArtenaForge._number("！"))
        for replay, stock, rate, price, settled in (
            (self.replay, (77, 100), 25590, 391800, "before-panel"),
            (self.overseas, (154, 175), 37910, 3810000, "after"),
        ):
            runner = object.__new__(AutoEpicSeven)
            runner.device = replay("badge")
            runner.config = runner.device.task.config
            runner.config.Emulator_Serial = "replay"
            runner.config.cross_get = lambda *a, **kw: "normal"
            self.assertTrue(lobby_storage_full(runner.device.image))
            job = next(item for item in runner.idle_tasks if item.command == "idle_artena_forge")
            self.assertEqual(job.ready_at(runner), datetime.min)
            runner.device = replay("no-badge")
            self.assertIsNone(job.ready_at(runner))
            runner.config.cross_get = lambda *a, **kw: "smart"
            self.assertEqual(job.ready_at(runner), datetime.min)
            runner._forge_schedule.ready_at = datetime.max
            self.assertEqual(job.ready_at(runner), datetime.max)
            self.assertIsNone(job.describe(runner)["check_at"])
            runner.device = replay("badge")
            self.assertEqual(job.ready_at(runner), datetime.min)
            runner.idle_window = IdleWindow(datetime.max, lambda: False)
            runner.start = Mock()
            runner.device.app_is_running = Mock(return_value=False)
            runner.config.SpecialActivity_ArtenaMode = "normal"
            runner.config.cross_get = lambda *a, runner=runner, **kw: runner.config.SpecialActivity_ArtenaMode
            with patch.object(ArtenaForge, "run", return_value=True) as play:
                self.assertTrue(runner.idle_artena_forge())
                runner.start.assert_not_called()
                play.assert_not_called()
                runner.config.SpecialActivity_ArtenaMode = "smart"
                self.assertEqual(job.ready_at(runner), datetime.min)
                started = datetime(2026, 12, 12, 12)
                with patch("tasks.activity.artena_schedule.datetime", wraps=datetime) as time:
                    time.now.side_effect = (started, started + timedelta(seconds=23))
                    self.assertTrue(runner.idle_artena_forge())
                runner.start.assert_called_once()
                schedule = play.call_args.kwargs["schedule"]
                self.assertEqual(schedule.login_seconds, 23)
                self.assertEqual(play.call_args.kwargs["mode"], "smart")
                runner.config.config_name = "second"
                self.assertEqual(job.describe(runner)["mode"], "smart")
                self.assertIsNot(runner._forge_schedule, schedule)
                self.assertEqual(runner._forge_schedule.login_seconds, 0)
                runner.config.SpecialActivity_ArtenaMode = "accelerated"
                runner.device.app_is_running.return_value = True
                runner.idle_window = IdleWindow(datetime.now() + timedelta(seconds=3), lambda: False)
                self.assertEqual(job.ready_at(runner), datetime.min)
                self.assertTrue(runner.idle_artena_forge())
                play.assert_called_once()
                runner.idle_window = IdleWindow(datetime.max, lambda: False)
                self.assertTrue(runner.idle_artena_forge())
                self.assertEqual(play.call_args.kwargs["mode"], "accelerated")
                self.assertEqual(play.call_count, 2)
            self.assertFalse(replay("start").task._automatic())
            r = replay("level", "passive")
            self.assertTrue(r.task._story())
            self.assertGreater(r.task._read_window(), 0)
            self.assertEqual(r.actions, [(0, "ARTENA_DISMISS")])
            self.assertEqual(r.task._storage(), stock)
            self.assertEqual(r.task._production(), {"hit_rate": rate, "box_value": price})
            self.assertTrue(r.task._automatic())
            r = replay("passive", "poor", settled)
            with patch.object(ArtenaForge, "_challenge_ready", return_value=False):
                self.assertTrue(r.task.forge(120, mode="smart"))
            self.assertEqual(r.actions, [(0, "ARTENA_QUEST_READY"), (1, "ARTENA_CLOSE_UPGRADES")])

    def test_idle_enrollment_and_daily_dispatch(self):
        from aes import AutoEpicSeven
        from tasks.activity.entry import SpecialActivityEntry

        now = datetime.fromisoformat("2026-12-12T12:00:00+08:00")
        config = self.replay("after").task.config
        config.SpecialActivity_RunArtenaForge = True
        config.SpecialActivity_ArtenaMode = "smart"
        values = {}
        config.cross_get = lambda keys, default=None: values.get(keys, default)
        job = next(job for job in AutoEpicSeven.idle_tasks if job.command == "idle_artena_forge")
        enabled = job.enabled
        with patch("tasks.activity.calendar.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            self.assertFalse(enabled(config))
            values["SpecialActivity.SpecialActivity.RunArtenaForge"] = True
            self.assertTrue(enabled(config))
            with patch.object(ArtenaForge, "run") as run, patch("tasks.activity.entry.delay_next_activity_check"):
                self.assertTrue(SpecialActivityEntry(config).run())
                run.assert_not_called()
            values["SpecialActivity.ActivityRuntime.CheckedEvents.artena_idle_forge_2026_12_10.Completed.CN"] = True
            self.assertFalse(enabled(config))
            values.clear()
            values.update({"SpecialActivity.SpecialActivity.RunArtenaForge": True,
                           "SpecialActivity.SpecialActivity.ArtenaMode": "accelerated"})
            # A fresh worker defaults to CN before connecting to an overseas device.
            config.Emulator_PackageName = "OVERSEA-Play"
            config.Emulator_GameLanguage = "cn"
            values["SpecialActivity.SpecialActivity.ArtenaMode"] = "smart"
            config.Emulator_Serial = "offline"
            config.is_task_enabled = lambda owner: owner == "SpecialActivity"
            with patch.object(server, "lang", "cn"):
                runner = object.__new__(AutoEpicSeven)
                runner.config = config
                status = runner._idle_status(busy=False)["idle_artena_forge"]
                self.assertEqual((status["mode"], status["state"]), ("smart", "waiting"))
                self.assertEqual(job.ready_at(runner), datetime.min)
                self.assertNotIn("device", runner.__dict__)
                self.assertEqual(server.lang, "cn")
            with patch.object(server, "lang", "global_cn"):
                self.assertTrue(enabled(config))
                config.Emulator_GameLanguage = "en"
                self.assertFalse(enabled(config))
                config.Emulator_GameLanguage = "cn"
                config.Emulator_PackageName = "CN-Official"
                self.assertTrue(enabled(config))
                self.assertEqual(job.ready_at(runner), datetime.min)
                for package in ("auto", "", "unresolved"):
                    with patch.object(config, "Emulator_PackageName", package):
                        self.assertFalse(enabled(config))
                for language in ("auto", "", None):
                    with patch.object(config, "Emulator_GameLanguage", language):
                        self.assertTrue(enabled(config))
                for language in ("en", "jp", "global_cn"):
                    with patch.object(config, "Emulator_GameLanguage", language):
                        self.assertFalse(enabled(config))
            config.Emulator_PackageName = "OVERSEA-Play"
            clock.now.return_value = datetime.fromisoformat("2027-02-04T11:00:00+08:00")
            self.assertFalse(enabled(config))

    def test_server_routes_and_deadline(self):
        for package, lang, supported in (("CN-Official", "cn", True), ("OVERSEA-Play", "global_cn", True),
                                         ("OVERSEA-Play", "global_en", False), ("CN-Official", "global_cn", False),
                                         ("OVERSEA-Play", "cn", False), ("auto", "cn", False)):
            code = f"""
from module.config import server
server.server = {package!r}
server.set_lang({lang!r})
from tasks.base import page
names = [p.name for p in page.Page.iter_pages()]
assert ("page_artena_forge" in names) == {supported!r}
if {supported!r}:
    for a,b in ((page.page_artena_forge,page.page_main),(page.page_main,page.page_artena_forge)):
        page.Page.init_connection(b)
        assert a.parent is b
    assert page.page_artena_forge in page.page_main.links_need_match
    from tests.support.history_main_navigation import Route, frame
    from tests.support.offline import ROOT, fixture_image
    from module.base.utils import area_in_area
    import numpy as np
    manifest = ROOT / "tests/fixtures/historical/manifest.json"
    prefix = "artena-" if server.lang == "cn" else "artena-intl-"
    for badge in ("badge", "no-badge"):
        original = fixture_image(manifest, prefix + badge)
        missing = original.copy()
        missing[650:710, 930:1030] = 0
        moved = np.roll(original, (5, -173), axis=(0, 1))
        arrival = fixture_image(manifest, prefix + "start")
        assert page.ARTENA_CHECK.match_template_color(arrival)
        route = Route([frame(0, missing), frame(1, moved), frame(2, arrival, pages=[page.page_artena_forge])])
        route.run_route(page.page_artena_forge)
        (at, button, target), = route.clicks
        assert at == 1 and button.name == "MAIN_GOTO_ARTENA"
        assert area_in_area(target, (790, 625, 837, 668), threshold=0)
        assert route.index == 2
"""
            result = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT,
                                    capture_output=True, timeout=45, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        task = object.__new__(ArtenaForge)

        task.config = SimpleNamespace(Emulator_PackageName="OVERSEA-Play")
        self.assertFalse(task.run())
        task.config.Emulator_PackageName = "CN-Official"
        with patch("tasks.activity.artena_forge.aware_time", return_value=datetime.fromisoformat(
                "2027-02-04T11:00:00+08:00")):
            self.assertFalse(task.run())
