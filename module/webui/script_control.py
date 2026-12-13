"""Conditional stop/restore for one backend lifetime. No implicit start or toggle."""

import hashlib
import os
import re
import secrets
import signal
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass
from multiprocessing import Pipe

from filelock import Timeout

from module.config.utils import alas_instance, config_file_lock
from module.webui.control_profile import endpoints, read_profile
from module.webui.process_manager import ProcessManager


@dataclass
class Receipt:
    key: tuple
    version: tuple
    revision: str
    process: object
    expires: float
    phase: str = "stopping"
    failure: str = ""
    ready_flag: object = None

    def fail(self, reason):
        self.failure = reason
        return self.rejection()

    def rejection(self):
        code, result = conflict(self.failure)
        if self.phase == "starting":
            result.update(granted=False, ready=False)
        return code, result


def conflict(reason, device="unknown"):
    return 409, {"state": "conflict", "reason": reason, "device": device}


def adopt_profile(scheduler, serial, version, channel):
    """Load the scheduler's cached config before requesting permission to run."""
    with channel:
        try:
            # Loading may take time. Reject a save on either side of that read,
            # even when the saved values have since been changed back.
            name = scheduler.config_name
            valid = (
                read_profile(name) == (serial, version)
                and scheduler.config.Emulator_Serial == serial
                and scheduler.config.Emulator_GameClient == "android"
                and read_profile(name) == (serial, version)
            )
            channel.send(valid)
            return channel.poll(60) and channel.recv() and valid
        except (EOFError, OSError, ValueError, KeyError, TypeError, RecursionError):
            return False


def occupancy(target, addresses, locks):
    # Keep cooperating writers out until the check and action are both done.
    # An unreadable live peer must not silently drop out of the device check.
    for peer in ProcessManager.running_instances():
        if peer is target:
            continue
        locks.enter_context(config_file_lock(peer.config_name).acquire(timeout=0))
        serial, _ = read_profile(peer.config_name)
        if not endpoints(serial) or serial != peer.binding:
            return "unknown"
        if endpoints(serial) & addresses:
            return "busy"
    return "target" if target and target.alive else "free"


class ScriptControl:
    def __init__(self):
        self.salt = secrets.token_bytes(32)
        self.receipts = {}
        self.closed = False

    def dispatch(self, action, data):
        basic = {"config", "serial"}
        full = basic | {"instance", "operation"}
        if (
            not isinstance(data, dict)
            or set(data) != full
            and not (action == "status" and set(data) == basic)
            or not all(isinstance(v, str) and 0 < len(v) <= 128 for v in data.values())
            or not re.fullmatch(r"[\w-]+", data["config"])
            or any(not re.fullmatch("[0-9a-f]{32}", data[k]) for k in full - basic if k in data)
        ):
            return 400, {"state": "invalid_request"}

        name = data["config"]
        with ProcessManager.lifecycle, ExitStack() as locks:
            if self.closed:
                return conflict("service_closed")
            manager = ProcessManager._processes.get(name)
            serial = data["serial"]
            key = (data.get("instance"), data.get("operation"), serial)
            receipt = self.receipts.get(name)
            version, device, reason = self._snapshot(name, serial, manager, locks)
            if receipt and key == receipt.key and receipt.phase == "granted":
                return self._progress(receipt, manager, version, device, reason)
            if reason:
                return conflict(reason)
            if receipt and key == receipt.key:
                return self._follow(action, receipt, manager, version, device)
            if action == "restore" or action == "status" and "operation" in data:
                return conflict("receipt_missing")
            if not manager or not manager.alive:
                if action == "stop":
                    return conflict("not_running", device)
                return 200, {"state": "idle", "device": device}
            if manager.binding != serial:
                return conflict("binding_changed")
            if manager.stop_pending:
                return conflict("stop_pending", device)
            mode = "scheduler" if manager.mode == "alas" else "one_shot"
            # Scope the observation to this service, launch, user intent and file
            # version. A status retry must not refresh an earlier stop request.
            instance = hashlib.blake2s(
                repr((name, manager.revision, version)).encode(), key=self.salt, digest_size=16
            ).hexdigest()
            if action == "status":
                return 200, {"state": "running", "device": device, "mode": mode, "instance": instance}
            if action != "stop" or key[0] != instance:
                return conflict("instance_changed", device)
            if mode != "scheduler":
                return conflict("one_shot", device)
            if device != "target":
                return conflict("device_unavailable", device)
            if manager.ready is None or not manager.ready.value or self._updating(manager):
                return conflict("scheduler_not_ready", device)
            if not manager.request_stop():
                return conflict("not_running")
            self.receipts[name] = Receipt(
                key, version, manager.revision, manager._process, time.monotonic() + 10
            )
            return 202, {"state": "stopping", "device": "unknown"}

    @staticmethod
    def _snapshot(name, expected, manager, locks):
        try:
            if name not in alas_instance(include_default=False):
                return None, "unknown", "profile_unavailable"
            locks.enter_context(config_file_lock(name).acquire(timeout=0))
            serial, version = read_profile(name)
        except (OSError, Timeout, ValueError, KeyError, TypeError, RecursionError):
            return None, "unknown", "profile_unavailable"
        addresses = endpoints(serial)
        if not addresses:
            return version, "unknown", "binding_unknown"
        if expected != serial:
            return version, "unknown", "device_mismatch"
        try:
            device = occupancy(manager, addresses, locks)
        except (OSError, Timeout, ValueError, KeyError, TypeError, RecursionError):
            device = "unknown"
        return version, device, None

    def _progress(self, receipt, manager, version, device, reason):
        # A granted launch cannot be revoked by observing it. Keep its original
        # ready flag even after a manual restart replaces the manager's flag.
        current = manager is not None and manager._process is receipt.process
        alive = receipt.process.is_alive()
        ready = bool(receipt.ready_flag.value)
        facts = {
            "granted": True,
            "ready": ready,
            "alive": alive,
            "current": current,
            "profile_changed": None if version is None else version != receipt.version,
            "device": device,
        }
        if not current:
            reason = "instance_changed"
        elif manager.revision != receipt.revision:
            reason = "user_intervened"
        elif not alive:
            reason = "restart_exited"
        elif self._updating(manager):
            reason = "updating"
        elif not reason and device != "target":
            reason = "device_unavailable"
        elif not reason and not ready and time.monotonic() >= receipt.expires:
            reason = "start_timeout"
        if reason:
            return 409, {**facts, "state": "conflict", "reason": reason}
        if not ready:
            return 202, {**facts, "state": "starting"}
        return 200, {**facts, "state": "restored"}

    @staticmethod
    def _updating(manager):
        return manager.stop_event is not None and manager.stop_event.is_set()

    def _follow(self, action, receipt, manager, version, device):
        if receipt.failure:
            return receipt.rejection()
        if not manager or manager._process is not receipt.process:
            return receipt.fail("instance_changed")
        if manager.revision != receipt.revision:
            return receipt.fail("user_intervened")
        if self._updating(manager):
            return receipt.fail("updating")
        if receipt.phase == "starting":
            if not manager.alive:
                return receipt.fail("restart_exited")
            if time.monotonic() >= receipt.expires:
                return receipt.fail("start_timeout")
            if version != receipt.version:
                return receipt.fail("profile_changed")
            return 202, {"state": "starting", "device": device, "granted": False, "ready": False}

        if version != receipt.version:
            return receipt.fail("profile_changed")
        if time.monotonic() >= receipt.expires:
            return receipt.fail("stop_timeout" if receipt.phase == "stopping" else "expired")
        if receipt.phase == "stopping":
            receipt.process.join(timeout=0)
            code = receipt.process.exitcode
            if code is None:
                return 202, {"state": "stopping", "device": device}
            # A natural exit racing kill does not give us permission to restart.
            expected = -signal.SIGTERM if os.name == "nt" else -signal.SIGKILL
            if code != expected:
                return receipt.fail("exit_unconfirmed")
            receipt.phase = "stopped"
            receipt.expires = time.monotonic() + 1800
            if device == "target":
                device = "free"
            return 200, {"state": "stopped", "device": device}
        if action != "restore":
            return 200, {"state": "stopped", "device": device}
        if device != "free":
            return conflict("device_unavailable", device)
        # Consume first, including on spawn failure or a dropped HTTP reply.
        # Never replace the saved mode/event with a caller-provided function.
        receipt.failure = "restart_failed"
        parent, child = Pipe()
        try:
            with child:
                manager.start(manager.mode, manager.stop_event, restore=(receipt.key[2], version, child))
        except BaseException:
            parent.close()
            raise
        receipt.revision, receipt.process = manager.revision, manager._process
        receipt.ready_flag = manager.ready
        receipt.phase, receipt.failure = "starting", ""
        receipt.expires = time.monotonic() + 60
        threading.Thread(target=self._authorize, args=(receipt, manager, parent), daemon=True).start()
        return 202, {"state": "starting", "device": "unknown", "granted": False, "ready": False}

    def _authorize(self, receipt, manager, channel):
        # Never hold the lifecycle lock while importing or loading in a child.
        # Only this pipe can release this launch. Refusal must not stop a newer
        # process a user might already have started on the same manager.
        with channel:
            try:
                if not channel.poll(60):
                    return
                adopted = channel.recv()
                with ProcessManager.lifecycle, ExitStack() as locks:
                    reason = self._refusal(receipt, manager, adopted, locks)
                    if reason:
                        receipt.fail(reason)
                        channel.send(False)
                        return
                    # Successful delivery to the pipe is the sole commit point.
                    # Neither a poll nor a cooperating save can slip between the
                    # send and this record. The child still has to signal ready.
                    try:
                        channel.send(True)
                    except (EOFError, OSError, RuntimeError, ValueError):
                        receipt.fail("grant_failed")
                        return
                    receipt.phase = "granted"
            except (EOFError, OSError, RuntimeError, ValueError):
                with ProcessManager.lifecycle:
                    if not receipt.failure:
                        receipt.fail("restart_exited")

    def _refusal(self, receipt, manager, adopted, locks):
        name = manager.config_name
        if self.closed:
            return "service_closed"
        if receipt.failure:
            return receipt.failure
        if (
            self.receipts.get(name) is not receipt
            or ProcessManager._processes.get(name) is not manager
            or manager._process is not receipt.process
            or not manager.alive
        ):
            return "instance_changed"
        if manager.revision != receipt.revision:
            return "user_intervened"
        if self._updating(manager):
            return "updating"
        if time.monotonic() >= receipt.expires:
            return "start_timeout"
        if not adopted:
            return "profile_changed"
        try:
            locks.enter_context(config_file_lock(name).acquire(timeout=0))
            serial, version = read_profile(name)
            if version != receipt.version or serial != receipt.key[2] or serial != manager.binding:
                return "profile_changed"
            if occupancy(manager, endpoints(serial), locks) != "target":
                return "device_unavailable"
        except (OSError, Timeout, ValueError, KeyError, TypeError, RecursionError):
            return "device_unavailable"
        return None
