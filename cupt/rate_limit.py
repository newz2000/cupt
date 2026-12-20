"""Reserve ClickUp requests across workers without holding locks during waits."""

import logging
import math
import sqlite3
import threading
from dataclasses import astuple, dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import sleep, time
from typing import Mapping, Optional

from cupt.exceptions import APIError
from cupt.storage import transaction

_MAX_WAIT = 65
_DEFAULT_LIMIT = 100


def _seconds(value) -> float:
    try:
        seconds = float(value)
        return seconds if math.isfinite(seconds) and seconds > 0 else 0
    except (TypeError, ValueError):
        return 0


def _retry_after(value, now):
    if not value:
        return 0
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return _seconds(value)


@dataclass
class _Window:
    capacity: int = _DEFAULT_LIMIT
    remaining: int = _DEFAULT_LIMIT
    reset: float = 0
    next_call: float = 0
    blocked: float = 0

    def reserve(self, now):
        if now < self.blocked:
            return self.blocked - now
        if now >= self.reset:
            self.reset = now + 60
            self.remaining = self.capacity
            self.next_call = 0
        if self.remaining <= 0:
            return self.reset - now
        if self.next_call > now:
            return self.next_call - now
        self.remaining -= 1
        if self.remaining <= self.capacity / 10:
            self.next_call = now + (self.reset - now) / (self.remaining + 1)
        return 0

    def observe(self, now, status, headers):
        reset = _seconds(headers.get("X-RateLimit-Reset"))
        limit = int(_seconds(headers.get("X-RateLimit-Limit")))
        remaining = headers.get("X-RateLimit-Remaining")
        if self.reset <= now:
            self.reset = now + 60
            self.remaining = self.capacity
            self.next_call = 0
        if limit:
            self.remaining = max(0, self.remaining + limit - self.capacity)
            self.capacity = limit
        if status == 429:
            delay = max(reset - now, _retry_after(headers.get("Retry-After"), now))
            # If ClickUp omits both hints, wait out a full minute.
            self.blocked = max(self.blocked, now + (delay if delay > 0 else 60))
            self.reset = self.blocked
            self.remaining = 0
        elif remaining is not None and str(remaining).isdigit() and self.blocked <= now:
            # Late responses must never add slots back to an active window.
            self.remaining = min(self.remaining, int(remaining))
            if reset > now:
                self.reset = reset
            if self.remaining <= self.capacity / 10:
                self.next_call = max(
                    self.next_call, now + (self.reset - now) / (self.remaining + 1)
                )


class RateLimiter:
    """Library clients use response hints locally. CLI clients share per-token slots."""

    def __init__(self):
        self._key: Optional[str] = None
        self._window = _Window()
        self._lock = threading.Lock()
        self._hinted = False

    def share(self, credential: str) -> None:
        """Enable local CLI coordination using only the token fingerprint."""
        self._key = credential
        self._path = Path.home() / ".cache" / "cupt" / "limits.sqlite3"

    def _change(self, operation):
        with self._lock:
            if self._key:
                try:
                    with transaction(self._path) as db:
                        db.execute("""CREATE TABLE IF NOT EXISTS limits (
                            token TEXT PRIMARY KEY, capacity INTEGER, remaining INTEGER,
                            reset REAL, next_call REAL, blocked REAL)""")
                        row = db.execute(
                            "SELECT capacity,remaining,reset,next_call,blocked FROM limits WHERE token=?",
                            (self._key,),
                        ).fetchone()
                        window = _Window(*row) if row else _Window()
                        result = operation(window, time())
                        db.execute(
                            "INSERT OR REPLACE INTO limits VALUES (?,?,?,?,?,?)",
                            (self._key, *astuple(window)),
                        )
                        db.execute(
                            "DELETE FROM limits WHERE reset<?", (time() - 86400,)
                        )
                    self._window = window
                    return result
                except (OSError, sqlite3.Error):
                    logging.getLogger(__name__).warning(
                        "Using process-local API pacing"
                    )
                    self._key = None
                    self._hinted = True
            return operation(self._window, time())

    def wait(self) -> None:
        """Reserve one slot, rechecking shared state after each sleep."""
        if not self._key and not self._hinted:
            return
        deadline = time() + _MAX_WAIT
        while True:
            delay = self._change(_Window.reserve)
            if delay <= 0:
                return
            if time() + delay > deadline:
                raise APIError(
                    f"HTTP 429: rate limited. Retry in {math.ceil(delay)} seconds."
                )
            sleep(delay)

    def observe(self, status: int, headers: Mapping[str, str]) -> None:
        """Incorporate server quota hints and propagate explicit cooldowns."""
        if (
            status != 429
            and "X-RateLimit-Remaining" not in headers
            and "X-RateLimit-Limit" not in headers
        ):
            return
        self._hinted = True
        self._change(lambda window, now: window.observe(now, status, headers))
