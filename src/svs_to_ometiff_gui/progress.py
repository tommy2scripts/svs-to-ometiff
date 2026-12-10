"""Bounded broadcast of progress for independent SSE listeners."""

from collections import deque
from threading import Condition


class ProgressStream:
    def __init__(self):
        self._condition = Condition()
        self._events = deque(maxlen=256)
        self._sequence = 0
        self._terminal = False

    def publish(self, event_type: str, data: dict) -> None:
        with self._condition:
            if self._terminal:
                return
            self._sequence += 1
            self._events.append((self._sequence, event_type, data))
            self._terminal = event_type in {"complete", "error"}
            self._condition.notify_all()

    def listen(self, after: int = 0, *, heartbeat_seconds: float = 10):
        """Replay buffered events without removing them from other readers."""
        with self._condition:
            after = min(after, self._sequence)
            if self._terminal and after == self._sequence:
                after -= 1
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._sequence > after or self._terminal,
                    timeout=heartbeat_seconds,
                )
                events = [event for event in self._events if event[0] > after]
            if not events:
                yield None
                continue
            for event in events:
                after, event_type, _ = event
                yield event
                if event_type in {"complete", "error"}:
                    return
