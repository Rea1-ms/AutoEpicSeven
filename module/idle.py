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


@dataclass(frozen=True)
class IdleWindow:
    """A worker polls this at each safe point, including inside panels."""

    deadline: datetime
    changed: Callable[[], bool]
    stop_event: Event | None = None

    def should_yield(self, reserve=0):
        if self.stop_event is not None and self.stop_event.is_set():
            return True
        return (self.deadline - datetime.now()).total_seconds() <= reserve or self.changed()
