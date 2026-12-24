"""Isolated loopback client and inert managed child for runtime regressions."""

import json
import multiprocessing
import os
import secrets
import sys
import time
from functools import cached_property, partial
from http.client import HTTPConnection
from pathlib import Path
from tempfile import mkdtemp
from types import SimpleNamespace
from unittest.mock import patch


def idle_child(name, mode, logs, event, ready, *extra, directory, barrier=None):
    if (extra and extra[0] is not None) or barrier:
        return controlled_scheduler(
            name, mode, logs, event, ready, *extra, barrier=barrier, directory=directory
        )
    if mode == "alas" and name == "cn-test" and event is not None:
        ready.value = 1
    time.sleep(90)


def controlled_scheduler(name, mode, logs, event, ready, *extra, barrier, directory):
    # The process entry and config loader are real. Replace the game classes
    # before importing them, and never enter a real scheduler or device path.
    from module.config.config import AzurLaneConfig
    from module.webui.process_manager import ProcessManager

    # The logger changes cwd to the source tree on a fresh Windows import.
    # Always re-enter this test's directory before any config lookup.
    os.chdir(directory)

    def pause_at(stage):
        if barrier and barrier.stage == stage:
            barrier.entered.set()
            if not barrier.release.wait(20):
                raise TimeoutError

    class Scheduler:
        def __init__(self, config_name):
            self.config_name = config_name
            pause_at("load")

        @cached_property
        def config(self):
            return AzurLaneConfig(self.config_name)

        def loop(self):
            if barrier:
                barrier.adopted.value = "config" in vars(self)
                barrier.original.value = self.config.Emulator_GameLanguage == "cn"
                barrier.ran.set()
            time.sleep(90)

    schema = Path(__file__).resolve().parents[2] / "module/config/argument/args.json"
    with (
        patch.dict(
            sys.modules,
            aes=SimpleNamespace(AutoEpicSeven=Scheduler),
            **{"module.alas": SimpleNamespace(AzurLaneAutoScript=Scheduler)},
        ),
        patch("module.config.config_updater.filepath_args", return_value=str(schema)),
        patch("module.webui.process_manager.set_file_logger"),
        patch("module.webui.process_manager.set_func_logger"),
    ):
        entry = original_entry or ProcessManager.run_process
        if barrier and barrier.stage in ("send", "recv"):
            # Pause the real child after validation, or after poll() sees the
            # parent's reply but before recv() consumes it. Keep the value intact.
            channel = extra[0][2]
            method = getattr(channel, barrier.stage)

            def paused(*args):
                pause_at(barrier.stage)
                return method(*args)

            with patch.object(channel, barrier.stage, paused):
                entry(name, mode, logs, event, ready, *extra)
        else:
            entry(name, mode, logs, event, ready, *extra)
        if barrier:
            barrier.returned.set()


original_entry = None


class ControlHarness:
    def setUp(self):
        global original_entry
        from module.webui.control_server import ControlServer
        from module.webui.process_manager import ProcessManager, State

        original_entry = ProcessManager.run_process
        root = Path.cwd()
        (root / ".cache").mkdir(exist_ok=True)
        os.chdir(mkdtemp(prefix="control-", dir=root / ".cache"))
        self.addCleanup(os.chdir, root)
        Path("config").mkdir()
        self.token = secrets.token_hex(32)
        self.server = ControlServer(0, self.token)
        for replacement in (
            patch.dict(os.environ, AES_CONTROL_PORT=str(self.server.server_port)),
            patch.object(State, "manager", SimpleNamespace(Queue=multiprocessing.Queue)),
            patch.object(ProcessManager, "_processes", {}),
            patch.object(
                ProcessManager, "run_process", staticmethod(partial(idle_child, directory=Path.cwd()))
            ),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.addCleanup(self.close_children)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.event = multiprocessing.Event()
        self.cn = self.profile("cn-test", "127.0.0.1:5555")
        self.other = self.profile("other-test", "192.0.2.1:5555")
        self.manager = ProcessManager.get_manager(self.cn["config"])
        self.peer = ProcessManager.get_manager(self.other["config"])

    def pending_restore(self, stage="load"):
        from module.webui.process_manager import ProcessManager

        request = self.pause()
        barrier = SimpleNamespace(
            stage=stage,
            entered=multiprocessing.Event(),
            release=multiprocessing.Event(),
            returned=multiprocessing.Event(),
            ran=multiprocessing.Event(),
            adopted=multiprocessing.RawValue("b", 0),
            original=multiprocessing.RawValue("b", 0),
        )
        child = partial(idle_child, directory=Path.cwd(), barrier=barrier)
        with patch.object(ProcessManager, "run_process", staticmethod(child)):
            self.assertEqual(self.call("restore", request, expect=202)["state"], "starting")
        self.assertTrue(barrier.entered.wait(12))
        self.assertFalse(self.manager.ready.value)
        return request, barrier

    def close_children(self):
        from module.webui.process_manager import ProcessManager

        for manager in list(ProcessManager._processes.values()):
            if manager.alive:
                manager.stop()
            if manager._process and manager._process.pid:
                manager._process.join(timeout=3)
                self.assertFalse(manager.alive)
            handler = manager.thd_log_queue_handler
            if handler:
                handler.join(timeout=2)
            manager._renderable_queue.close()

    @staticmethod
    def profile(name, serial, changed=False):
        from module.config.utils import config_file_lock, filepath_config, write_file

        emulator = {"Serial": serial, "GameLanguage": "en" if changed else "cn"}
        with config_file_lock(name):
            write_file(filepath_config(name), {"Alas": {"Emulator": emulator}, "private": "never-return"})
        return {"config": name, "serial": serial}

    def call(self, action, data, *, headers=None, expect=None, disconnect=False):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=6)
        try:
            fields = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
            conn.request("POST", "/v1/" + action, json.dumps(data), fields | (headers or {}))
            if disconnect:
                return None
            reply = conn.getresponse()
            raw = reply.read().decode()
            for value in (
                "never-return",
                self.token,
                self.cn["config"],
                self.cn["serial"],
                self.other["config"],
            ):
                self.assertNotIn(value, raw)
            if expect is not None:
                self.assertEqual(reply.status, expect, raw)
            else:
                self.assertIn(reply.status, (200, 202, 409), raw)
            return json.loads(raw)
        finally:
            conn.close()

    def until(self, request, state):
        end = time.monotonic() + 6
        while True:
            result = self.call("status", request)
            if result["state"] == state:
                return result
            if result["state"] not in ("starting", "stopping") or time.monotonic() >= end:
                self.fail(result)
            time.sleep(0.025)

    def launch(self, mode=None):
        self.manager.start(mode, self.event)
        end = time.monotonic() + 6
        while mode is None and not self.manager.ready.value:
            if not self.manager.alive or time.monotonic() >= end:
                self.fail("child not ready")
            time.sleep(0.025)
        observed = self.call("status", self.cn, expect=200)
        return {**self.cn, "instance": observed["instance"], "operation": secrets.token_hex(16)}

    def pause(self):
        request = self.launch()
        self.assertEqual(self.call("stop", request, expect=202)["state"], "stopping")
        self.assertEqual(self.until(request, "stopped")["device"], "free")
        return request
