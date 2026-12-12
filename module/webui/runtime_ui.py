"""Session-wide progress and opt-in operating-system notifications."""

from datetime import datetime
from html import escape
from pathlib import Path
from uuid import uuid4

from pywebio.exceptions import SessionClosedException, SessionNotFoundException
from pywebio.output import put_button, put_html, put_scope
from pywebio.session import defer_call, eval_js, run_js

from module.idle import IdleRun, scheduled_queue
from module.logger import logger
from module.runtime_events import runtime_events
from module.webui import lang
from module.webui.setting import State
from module.webui.utils import toast


def runtime_text(zh, en):
    return zh if lang.LANG.startswith("zh") else en


def idle_label(key):
    return {"idle_artena_forge": runtime_text("铁匠铺", "Forge")}.get(key, key)


def put_idle_helpers(config_name, owner, regular_at=None):
    """Attach the hidden readout to its task without adding a grid row."""
    from aes import AutoEpicSeven

    for job in AutoEpicSeven.idle_tasks:
        if job.owner != owner or not job.describe:
            continue
        label = idle_label(job.command)
        regular = f' data-regular="{regular_at.timestamp()}"' if regular_at else ''
        put_html(
            f'<div class="aes-idle" role="tooltip" popover="manual" data-aes-idle="{escape(job.command)}" '
            f'data-config="{escape(config_name)}" data-label="{escape(label)}"{regular} hidden></div>'
        )


def put_system_notification_settings(gui, task):
    """Reuse the existing config save path; never request permission server-side."""
    put_scope('system-notification-controls', [
        put_html('<div data-aes-notification-control></div>'),
        put_button(runtime_text('发送测试通知', 'Send test notification'),
                   onclick=lambda: gui.runtime_ui.send_test_notification(), color='secondary', small=True),
    ])


class RuntimeUI:
    """A persistent UI task, deliberately not removed when the user changes pages."""

    def __init__(self, gui):
        self.gui = gui
        self.client_id = uuid4().hex
        self.selected_config = ''
        self.closed = False
        self.failed = False
        self.registered = False
        self.idle_schedule = ('', (), {})

    def _update_schedule(self, progress):
        checks, active = [], {}
        if progress["state"] in ("waiting", "running"):
            for key, item in progress.get("task_detail", {}).get("idle_tasks", {}).items():
                if item["state"] in ("starting", "running", "forging", "yielding"):
                    # Keep the same timestamp when the helper starts forging or yields.
                    owner = item["owner"]
                    started = item.get("started_at")
                    active[owner] = IdleRun(owner, key, datetime.fromtimestamp(started)) if started else None
                elif item.get("check_at") is not None:
                    checks.append(IdleRun(item["owner"], key, datetime.fromtimestamp(item["check_at"])))
        schedule = (progress["config_name"], tuple(checks), active)
        if schedule != self.idle_schedule:
            self.idle_schedule = schedule
            if getattr(self.gui, "page", None) == "Overview":
                self.gui.alas_update_overview_task()

    def overview_tasks(self, config_name, waiting, running):
        """Share the scheduler's ordering without changing the saved daily time."""
        name, checks, active = self.idle_schedule
        if name != config_name or not (checks or active):
            return waiting, running
        owners = {task.command for task in waiting}
        queue = scheduled_queue(waiting, [job for job in checks if job.command in owners])
        if active and not running:
            running = [active[task.command] or task for task in queue if task.command in active]
            queue = [task for task in queue if task.command not in active]
        return queue, running

    def start(self):
        source = Path(__file__).with_name("assets") / "js" / "runtime.js"
        run_js(source.read_text(encoding="utf-8"), runtimeOptions={
            "electron": State.electron,
            "chinese": lang.LANG.startswith("zh"),
        })
        defer_call(self.stop)
        self.gui.task_handler.add(self.poll, 2, pending_delete=False)

    def stop(self):
        self.closed = True
        runtime_events.unregister_client(self.client_id)
        self.registered = False

    def _refresh_client(self):
        kind = eval_js("window.aesRuntime ? window.aesRuntime.clientKind() : null")
        if self.closed:
            return False
        if kind in ("electron", "browser"):
            self.registered = bool(runtime_events.register_client(self.client_id, kind=kind))
        elif self.registered:
            runtime_events.unregister_client(self.client_id)
            self.registered = False
        return self.registered

    def send_test_notification(self):
        """Refresh permission immediately, without waiting for the next heartbeat."""
        try:
            if not self._refresh_client():
                toast(runtime_text("当前窗口尚未启用系统通知。", "System notifications are not enabled in this window."),
                      color="warning")
                return False
            queued = runtime_events.notify("AES", runtime_text(
                "这是一条系统通知测试。", "This is a system notification test.",
            ))
            toast(runtime_text("测试通知已排队，实际显示由系统通知设置决定。",
                               "Test notification queued; display depends on system notification settings.")
                  if queued else runtime_text("当前没有可用的通知连接。", "No notification receiver is available."),
                  color="success" if queued else "warning")
            return queued
        except (SessionClosedException, SessionNotFoundException):
            self.stop()
            return False

    def poll(self):
        if self.closed or not self.gui.alive:
            return
        try:
            # Asking the live page every time also notices permission revocation
            # and an expired Electron handshake. A cached grant would otherwise
            # consume notifications after its actual receiver disappeared.
            self._refresh_client()
            if self.closed:
                return

            if self.gui.alas_name:
                self.selected_config = self.gui.alas_name
            progress = runtime_events.get_progress(self.selected_config)
            if progress is None:
                progress = {"config_name": self.selected_config, "state": "stopped",
                            "completed": 0, "total": None, "task": ""}
            else:
                progress = dict(progress)
            self._update_schedule(progress)
            task = progress.get("task", "")
            progress["task_label"] = lang.dic_lang.get(lang.LANG, {}).get(
                f"Task.{task}.name", task,
            )
            notifications = runtime_events.poll_notifications(self.client_id) if self.registered else []
            # Progress doubles as a host heartbeat, including when unchanged.
            run_js("window.aesRuntime && window.aesRuntime.update(progress, notifications)",
                   progress=progress, notifications=notifications)
            self.failed = False
        except (SessionClosedException, SessionNotFoundException):
            self.stop()
        except Exception:  # noqa: BLE001 - Optional UI delivery must not stop other session tasks.
            runtime_events.unregister_client(self.client_id)
            self.registered = False
            if not self.failed:
                logger.warning("Runtime UI unavailable; automation will continue")
            self.failed = True
