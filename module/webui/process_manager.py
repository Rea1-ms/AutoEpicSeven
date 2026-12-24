import argparse
import os
import queue
import secrets
import threading
from multiprocessing import Process, RawValue
from typing import Dict, List, Union

import inflection
from rich.console import Console, ConsoleRenderable

from module.execution_progress import DETAILED_TOOLS, run_tool_with_progress
from module.logger import logger, set_file_logger, set_func_logger
from module.webui.fake import get_config_mod, mod_instance
from module.webui.setting import State
from module.webui.submodule.utils import get_available_func, get_tool_runner


class ProcessManager:
    _processes: Dict[str, "ProcessManager"] = {}
    # A device check spans all managers. Serialize it with the GUI, launcher and
    # updater as well as other control requests, including manager creation.
    lifecycle = threading.RLock()

    def __init__(self, config_name: str = "alas") -> None:
        self.config_name = config_name
        self._renderable_queue: queue.Queue[ConsoleRenderable] = State.manager.Queue()
        self.renderables: List[ConsoleRenderable] = []
        self.renderables_max_length = 400
        self._log_lock = threading.Lock()
        self._log_end = 0
        self._process: Process = None
        self.revision = None
        self.mode = self.stop_event = self.binding = self.ready = None
        self.stop_pending = False
        self.thd_log_queue_handler: threading.Thread = None

    def start(self, func, ev: threading.Event = None, *, restore=None) -> None:
        with self.lifecycle:
            # Even a no-op user action revokes a previous stop receipt.
            self.revision = secrets.token_hex(16)
            if self.alive:
                return
            if func is None:
                func = get_config_mod(self.config_name)
            self.mode, self.stop_event = func, ev
            self.stop_pending = False
            self.binding = self.ready = None
            if os.getenv("AES_CONTROL_PORT"):
                from module.webui.control_profile import launch_binding

                self.binding = launch_binding(self.config_name)
                self.ready = RawValue("b", 0)
            self._process = Process(
                target=ProcessManager.run_process,
                args=(
                    self.config_name,
                    func,
                    self._renderable_queue,
                    ev,
                    self.ready,
                    restore,
                ),
            )
            self._process.start()
            self.start_log_queue_handler()

    def start_log_queue_handler(self):
        if (
            self.thd_log_queue_handler is not None
            and self.thd_log_queue_handler.is_alive()
        ):
            return
        self.thd_log_queue_handler = threading.Thread(
            target=self._thread_log_queue_handler
        )
        self.thd_log_queue_handler.start()

    def request_stop(self) -> bool:
        with self.lifecycle:
            self.revision = secrets.token_hex(16)
            if self.alive:
                self.stop_pending = True
                self._process.kill()
                self._append_log(
                    f"[{self.config_name}] exited. Reason: Manual stop\n"
                )
                return True
            return False

    def stop(self) -> None:
        with self.lifecycle:
            self.request_stop()
            handler = self.thd_log_queue_handler
        if handler is not None:
            handler.join(timeout=1)
            if handler.is_alive():
                logger.warning("Log queue handler thread does not stop within 1 seconds")
        logger.info(f"[{self.config_name}] exited")

    def _thread_log_queue_handler(self) -> None:
        while True:
            # An immediate restore can occur while this thread is winding down.
            # Publish retirement under the start lock so the new process always
            # has a consumer, even if our final log call has not returned yet.
            with self.lifecycle:
                if not self.alive:
                    self.thd_log_queue_handler = None
                    break
            try:
                log = self._renderable_queue.get(timeout=1)
            except queue.Empty:
                continue
            self._append_log(log)
        logger.info("End of log queue handler loop")

    def _append_log(self, log: ConsoleRenderable) -> None:
        with self._log_lock:
            self.renderables.append(log)
            self._log_end += 1
            if len(self.renderables) > self.renderables_max_length:
                del self.renderables[0]

    def get_logs(self, cursor: int, *, batch_size: int, catch_up_limit: int):
        """Read a bounded batch using a cursor that survives trimming and task restarts."""
        with self._log_lock:
            oldest = self._log_end - len(self.renderables)
            start = max(cursor, oldest, self._log_end - catch_up_limit)
            index = start - oldest
            return start, self.renderables[index:index + batch_size]

    @property
    def alive(self) -> bool:
        if self._process is not None:
            return self._process.is_alive()
        else:
            return False

    @property
    def state(self) -> int:
        if self.alive:
            return 1
        elif len(self.renderables) == 0:
            return 2
        else:
            console = Console(no_color=True)
            with console.capture() as capture:
                console.print(self.renderables[-1])
            s = capture.get().strip()
            if s.endswith("Reason: Manual stop"):
                return 2
            elif s.endswith("Reason: Finish"):
                return 2
            elif s.endswith("Reason: Update"):
                return 4
            else:
                return 3

    @classmethod
    def get_manager(cls, config_name: str) -> "ProcessManager":
        """
        Create a new alas if not exists.
        """
        with cls.lifecycle:
            if config_name not in cls._processes:
                cls._processes[config_name] = ProcessManager(config_name)
            return cls._processes[config_name]

    @staticmethod
    def run_process(
        config_name, func: str, q: queue.Queue, e: threading.Event = None, ready=None, restore=None
    ) -> None:
        parser = argparse.ArgumentParser()
        parser.add_argument(
            "--electron", action="store_true", help="Runs by electron client."
        )
        args, _ = parser.parse_known_args()
        State.electron = args.electron

        # Setup logger
        set_file_logger(name=config_name)
        if State.electron:
            # https://github.com/LmeSzinc/AzurLaneAutoScript/issues/2051
            logger.info("Electron detected, remove log output to stdout")
            from module.logger.logger import console_hdlr
            logger.removeHandler(console_hdlr)
        set_func_logger(func=q.put)

        from module.config.config import AzurLaneConfig

        AzurLaneConfig.stop_event = e
        try:
            # Run alas
            if func == "alas":
                from module.alas import AzurLaneAutoScript
                from aes import AutoEpicSeven

                if e is not None:
                    AzurLaneAutoScript.stop_event = e
                scheduler = AutoEpicSeven(config_name=config_name)
                if restore is not None:
                    from module.webui.script_control import adopt_profile

                    if not adopt_profile(scheduler, *restore):
                        return
                if ready is not None:
                    ready.value = 1
                scheduler.loop()
            elif (tool_runner := get_tool_runner(func)) is not None:
                if func in DETAILED_TOOLS:
                    run_tool_with_progress(config_name, func, tool_runner)
                else:
                    tool_runner(config_name)
            elif func in get_available_func():
                from aes import AutoEpicSeven

                AutoEpicSeven(config_name=config_name).run(inflection.underscore(func))
            else:
                logger.critical(f"No function matched: {func}")
            logger.info(f"[{config_name}] exited. Reason: Finish\n")
        except Exception as e:
            logger.exception(e)

    @classmethod
    def running_instances(cls) -> List["ProcessManager"]:
        with cls.lifecycle:
            return [process for process in cls._processes.values() if process.alive]

    @staticmethod
    def restart_processes(
        instances: List[Union["ProcessManager", str]] = None, ev: threading.Event = None
    ):
        """
        After update and reload, or failed to perform an update,
        restart all alas that running before update
        """
        logger.hr("Restart alas")

        # Load MOD_CONFIG_DICT
        mod_instance()

        if instances is None:
            instances = []

        _instances = set()

        for instance in instances:
            if isinstance(instance, str):
                _instances.add(ProcessManager.get_manager(instance))
            elif isinstance(instance, ProcessManager):
                _instances.add(instance)

        try:
            with open("./config/reloadalas", mode="r") as f:
                for line in f.readlines():
                    line = line.strip()
                    _instances.add(ProcessManager.get_manager(line))
        except FileNotFoundError:
            pass

        for process in _instances:
            logger.info(f"Starting [{process.config_name}]")
            process.start(func=get_config_mod(process.config_name), ev=ev)

        try:
            os.remove("./config/reloadalas")
        except:
            pass
        logger.info("Start alas complete")
