"""Cooperative work between normal scheduler jobs."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from threading import Event


@dataclass(frozen=True)
class IdleTask:
    """An optional helper owned by an existing task, with no separate schedule."""

    owner: str
    command: str
    enabled: Callable
    minimum_seconds: int = 10
    # None from this callback skips the job until the next queue pass.
    ready_at: Callable | None = None
    # Read-only snapshot for the task list. Never call ready_at to render it.
    describe: Callable | None = None


@dataclass(frozen=True)
class IdleRun:
    """A scheduled check, sharing its owner's row but not its daily action."""

    command: str
    helper: str
    next_run: datetime


def scheduled_queue(waiting, checks):
    """Merge the next occurrence per owner, keeping ordinary tasks first on ties."""
    if not checks:
        return waiting
    primary = {task.command: task for task in waiting}
    for check in checks:
        current = primary.get(check.command)
        if current is None or check.next_run < current.next_run:
            primary[check.command] = check
    return sorted(primary.values(), key=lambda task: (task.next_run, isinstance(task, IdleRun)))


@dataclass(frozen=True)
class IdleWindow:
    """A worker polls this at each safe point, including inside panels."""

    deadline: datetime
    changed: Callable[[], bool]
    stop_event: Event | None = None
    report: Callable | None = None

    def should_yield(self, reserve=0):
        if self.stop_event is not None and self.stop_event.is_set():
            return True
        return (self.deadline - datetime.now()).total_seconds() <= reserve or self.changed()
