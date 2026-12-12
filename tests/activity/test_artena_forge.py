"""Simplified Chinese forge replay on both servers. Every frame is supplied independently of requested actions."""

import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from module.config import server
from module.device.device import Device
from module.idle import IdleWindow
from tasks.activity.artena_forge import ArtenaForge, lobby_storage_full
from tasks.activity.artena_schedule import ForgeSchedule
from tasks.activity.assets.assets_activity_artena_forge import (
    ARTENA_CHECK,
    ARTENA_FEVER,
    MAIN_GOTO_ARTENA,
)
from tests.support.interaction import InteractionReplay, scene
from tests.support.offline import ROOT, ControlledClock, fixture_image

MANIFEST = ROOT / "tests/fixtures/historical/manifest.json"


class ForgeReplay(InteractionReplay):
    click_record_remove = Device.click_record_remove

    def screenshot(self):
        super().screenshot()
        self.image = fixture_image(MANIFEST, "artena-" + self.frame["name"])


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

    def test_overseas_challenge(self):
        r = self.overseas("poor", "unlocked", "requirements", "countdown", "timed", "success", "after")
        self.assertTrue(r.task.forge(2.9))
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES"), (1, "ARTENA_CHALLENGE"),
                                     (2, "ARTENA_BEGIN"), (4, "ARTENA_STRIKE"), (5, "ARTENA_SUCCESS_CONFIRM")])

    def test_overseas_upgrades_and_orders(self):
        for name, expected in (("power", "ARTENA_POWER"), ("arrow", "ARTENA_POWER"), ("speed", "ARTENA_SPEED")):
            with self.subTest(name=name):
                self.assertEqual(self.overseas(name).task._upgrade_choice()[1].name, expected)
        self.assertEqual(self.overseas("locked").task._upgrade_choice(), (True, None))
        snack = self.overseas("snack").task
        self.assertEqual(snack._upgrade_choice()[1].name, "ARTENA_SNACK")
        r = self.overseas("snack", "snack-locked", "snack-locked", "after")
        self.assertTrue(r.task.forge(1.4))
        self.assertEqual(r.actions, [(0, "ARTENA_SNACK"), (2, "ARTENA_CLOSE_UPGRADES")])
        with patch.object(ArtenaForge, "UPGRADES", ()):
            self.assertEqual(snack._upgrade_choice()[1].name, "ARTENA_FIRST_UPGRADE")
            self.assertEqual(self.overseas("spent").task._upgrade_choice(), (False, None))
            self.assertEqual(self.overseas("moving").task._upgrade_choice(), (False, None))
            self.assertEqual(self.overseas("locked").task._upgrade_choice(), (True, None))
        self.assertEqual(self.overseas("moving").task._upgrade_choice(), (False, None))
        self.assertEqual(self.overseas("cheaper").task._upgrade_choice()[1].name, "ARTENA_SPEED")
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

    def test_upgrade_price_and_reorder(self):
        r = self.replay("blank", "fading", "offers", "offers", "locked", "speed", "speed",
                        "poor", "poor", "offers", "after")
        self.assertTrue(r.task.forge(4.9))
        self.assertEqual(r.actions, [(2, "ARTENA_POWER"), (6, "ARTENA_SPEED"),
                                     (8, "ARTENA_CLOSE_UPGRADES")])
        self.assertEqual(self.replay("middle-lock").task._upgrade_choice(), (False, None))
        r = self.replay("middle-lock", "middle-sorted", "poor", "poor", "after")
        self.assertTrue(r.task.forge(1.9))
        self.assertEqual(r.actions, [(1, "ARTENA_BAG"), (3, "ARTENA_CLOSE_UPGRADES")])
        r = self.replay("recovery-1", "start")
        self.assertGreater(r.task._read_window(), 0)
        self.assertEqual(r.actions, [(0, "ARTENA_CLOSE_UPGRADES")])
        # Ten successful earlier taps: a stale frame must not be clicked
        # again, but a settled price increase permits the next purchase.
        r = self.replay("recovery-1", "recovery-1", "recovery-1", "recovery-2", "recovery-2", "recovery-2",
                        "poor", "poor", "after")
        r.click_record.extend(["ARTENA_RECOVERY"] * 10)
        self.assertTrue(r.task.forge(3.9))
        self.assertEqual(r.actions, [(0, "ARTENA_RECOVERY"), (5, "ARTENA_RECOVERY"),
                                     (7, "ARTENA_CLOSE_UPGRADES")])
        for name in ("speed", "lower"):
            panel = self.replay(name)
            visible, choice = panel.task._upgrade_choice()
            self.assertTrue(visible)
            self.assertEqual(choice.name, "ARTENA_SPEED")
            self.assertTrue(550 < choice.button[0] < 600)
        self.assertEqual(self.replay("arrow-low").task._upgrade_choice()[1].name, "ARTENA_HAMMER")
        r = self.replay("tier-two", "arrow-low", "poor", "poor", "after")
        self.assertTrue(r.task.forge(1.9))
        self.assertEqual(r.actions, [(0, "ARTENA_HAMMER"), (3, "ARTENA_CLOSE_UPGRADES")])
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
             [(0, "ARTENA_POWER"), (3, "ARTENA_CLOSE_UPGRADES")]),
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
            self.assertEqual(runner._forge_ready_at(), datetime.min)
            runner.device = replay("no-badge")
            self.assertIsNone(runner._forge_ready_at())
            runner.config.cross_get = lambda *a, **kw: "smart"
            self.assertEqual(runner._forge_ready_at(), datetime.min)
            runner._forge_schedule.ready_at = datetime.max
            self.assertEqual(runner._forge_ready_at(), datetime.max)
            self.assertIsNone(runner._forge_status()["check_at"])
            runner.device = replay("badge")
            self.assertEqual(runner._forge_ready_at(), datetime.min)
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
        enabled = next(job.enabled for job in AutoEpicSeven.idle_tasks if job.command == "idle_artena_forge")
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
                self.assertEqual(runner._forge_ready_at(), datetime.min)
                self.assertNotIn("device", runner.__dict__)
                self.assertEqual(server.lang, "cn")
            with patch.object(server, "lang", "global_cn"):
                self.assertTrue(enabled(config))
                config.Emulator_GameLanguage = "en"
                self.assertFalse(enabled(config))
                config.Emulator_GameLanguage = "cn"
                config.Emulator_PackageName = "CN-Official"
                self.assertTrue(enabled(config))
            clock.now.return_value = datetime.fromisoformat("2027-02-04T11:00:00+08:00")
            self.assertFalse(enabled(config))

    def test_server_routes_and_deadline(self):
        for package, lang in (("CN-Official", "cn"), ("OVERSEA-Play", "global_cn"), ("OVERSEA-Play", "global_en")):
            code = f"""
from module.config import server
server.server = {package!r}
server.set_lang({lang!r})
from tasks.base import page
names = [p.name for p in page.Page.iter_pages()]
assert ("page_artena_forge" in names) == (server.lang in ("cn", "global_cn"))
if server.lang in ("cn", "global_cn"):
    for a,b in ((page.page_artena_forge,page.page_main),(page.page_main,page.page_artena_forge)):
        page.Page.init_connection(b)
        assert a.parent is b
    assert page.page_artena_forge in page.page_main.links_need_match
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
