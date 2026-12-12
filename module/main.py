"""
Alasio worker entry for the AES mod.

Alasio spawns a worker process and runs:
    mod_entry() -> chdir(mod_root) -> import module.main -> Scheduler(config_name).run()

By the time this file is imported, cwd and sys.path[0] are the AES repo root and
env.PROJECT_ROOT points at the Alasio project root (where config DBs live).

This file connects Alasio's worker protocol to the E7 scheduler:
- BackendBridge.scheduler_stopping -> AzurLaneAutoScript.stop_event / AzurLaneConfig.stop_event
- legacy 'alas' logger records      -> BackendBridge.send_log() GUI stream
- wait_until()                      -> send_worker_state('scheduler-waiting' / 'running')
- on_task_running()                 -> TaskRunning event for the WebUI queue
- worker preview requests           -> the next screenshot taken by the game
"""
import logging
import re
import time
from functools import cached_property

# Strip rich markup like [bold]...[/bold] when a record was logged with extra={'markup': True}
_RICH_MARKUP = re.compile(r'\[/?[a-z][^\]]*\]')


def _format_exception(exc_info):
    try:
        from alasio.logger.logger import rich_formatter
        result = rich_formatter(exc_info)
        if isinstance(result, tuple):
            # returns (exception_rich, exception_plain), GUI expects the plain one
            return result[1]
        return result
    except Exception:
        import traceback
        return ''.join(traceback.format_exception(*exc_info))


class BackendLogHandler(logging.Handler):
    """Forward legacy 'alas' logger records to the Alasio GUI log stream."""

    def __init__(self, backend):
        super().__init__()
        self.backend = backend

    def emit(self, record):
        # Never let GUI log streaming break the scheduler
        try:
            msg = record.getMessage()
            if getattr(record, 'markup', False):
                msg = _RICH_MARKUP.sub('', msg)
            event = {'t': record.created, 'l': record.levelname, 'm': msg}
            if record.exc_info and record.exc_info != (None, None, None):
                event['e'] = _format_exception(record.exc_info)
            self.backend.send_log(event)
        except Exception:
            pass


class PreviewPublisher:
    """Publish a task screenshot or service a preview while the scheduler waits."""

    def __init__(self, backend, config_name):
        self.backend = backend
        self.config_name = config_name
        self._warned = False

    def send(self, image=None, *, waiting=False):
        backend = self.backend
        if not backend.inited or backend.config_name != self.config_name or (image is None and not waiting):
            return
        if not backend.preview_requested.get_and_clear():
            return
        try:
            from alasio.backend.worker.event import ConfigEvent
            from alasio.base.image.impreview import image_preview, image_preview_stop

            if waiting:
                from alasio.ext import env

                from module.device.idle_preview import capture_idle_preview

                data = capture_idle_preview(env.PROJECT_ROOT, self.config_name) or image_preview_stop()
            else:
                # Use the RGB array already captured by the task.
                data = image_preview(image)
            backend.send(ConfigEvent(t='Preview', v=data))
            self._warned = False
        except Exception as exc:  # noqa: BLE001 - optional display must not interrupt the task
            if not self._warned:
                logging.getLogger('alas').warning('Failed to publish emulator preview (%s)', type(exc).__name__)
                self._warned = True

    def wait_for_wakeup(self, interval):
        # Service preview requests on this thread, so a parked worker never
        # captures concurrently with a task that just became due.
        deadline = time.monotonic() + interval
        while not self.backend.scheduler_stopping.is_set() and time.monotonic() < deadline:
            self.send(waiting=True)
            self.backend.scheduler_stopping.wait(min(0.2, max(0, deadline - time.monotonic())))


def install_log_bridge(backend):
    """
    Attach GUI forwarding to the legacy logger.

    - Normal records go through BackendLogHandler.
    - logger.rule() (used by logger.hr level 0/1/2) renders via rich console only and
      bypasses logging records, so wrap it to mirror rules as raw lines into the GUI.
    """
    from module.logger import logger

    logger.addHandler(BackendLogHandler(backend))

    original_rule = logger.rule

    def bridge_rule(title="", *, characters="─", style="rule.line", end="\n", align="center"):
        original_rule(title=title, characters=characters, style=style, end=end, align=align)
        char = {'═': '=', '─': '-'}.get(characters, characters[:1] or '-')
        title_ = str(title)
        line = f' {title_} '.center(100, char) if title_ else char * 100
        backend.send_log({'t': time.time(), 'l': 'INFO', 'm': line, 'r': 1})

    logger.rule = bridge_rule


class Scheduler:
    """Entry class loaded by the Alasio worker for a named configuration."""

    def __init__(self, config_name):
        self.config_name = config_name

    def run_manual(self, task):
        self._run(task)

    def run(self):
        self._run(None)

    def _run(self, manual_task):
        from alasio.backend.worker.bridge import BackendBridge
        from alasio.backend.worker.event import ConfigEvent
        backend = BackendBridge()
        preview = PreviewPublisher(backend, self.config_name)

        install_log_bridge(backend)

        from aes import AutoEpicSeven
        from module.config.config import AzurLaneConfig

        class BridgeAES(AutoEpicSeven):
            # Each finished task discards its configuration object. Keep the one
            # worker repair request on the scheduler, across those replacements.
            _repair_requested = False

            @cached_property
            def device(self):
                device = super().device
                device.on_screenshot = preview.send
                return device

            def _request_config_repair(self):
                if not self._repair_requested and not self.config.is_template_config:
                    self.task_config.request_repair()
                    self._repair_requested = True

            def consume_manual_task(self):
                # Old persistent tool flags must never launch a paid tool in daily mode.
                return None

            def get_next_task(self):
                task = super().get_next_task()
                self._request_config_repair()
                return task

            def on_task_running(self, task):
                backend.send(ConfigEvent(t='TaskRunning', v=task))

            def wait_for_wakeup(self, interval):
                preview.wait_for_wakeup(interval)

            def wait_until(self, future, *, idle=False):
                self._request_config_repair()
                backend.send_worker_state('scheduler-waiting')
                try:
                    return super().wait_until(future, idle=idle)
                finally:
                    backend.send_worker_state('running')

        # GUI stop button sets scheduler_stopping, legacy code polls stop_event.
        # Old webui wired both classes, keep the same coverage.
        BridgeAES.stop_event = backend.scheduler_stopping
        AzurLaneConfig.stop_event = backend.scheduler_stopping

        app = BridgeAES(config_name=self.config_name)
        if manual_task is None:
            app.loop()
            return
        if manual_task not in app.MANUAL_TOOL_TASKS:
            raise ValueError(f'Unknown manual tool: {manual_task}')
        import inflection
        from module.config.config import name_to_function
        from module.logger import logger

        logger.set_file_logger(self.config_name)
        app.set_running_task(manual_task)
        app.config.task = name_to_function(manual_task)
        app.config.bind(manual_task)
        app.run(inflection.underscore(manual_task))
