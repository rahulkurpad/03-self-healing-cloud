"""Wall-clock event loop with the interface of shcsim.sim.Sim, so the frozen controllers run unchanged."""
from __future__ import annotations

import heapq
import threading
import time
from typing import Callable


class RealTimeSim:
    """Events run on one thread at their wall-clock time; other threads hand work in through post()."""

    def __init__(self) -> None:
        self._t0 = time.monotonic()
        self._h: list = []
        self._seq = 0
        self._lock = threading.Lock()
        self.max_lag = 0.0  # largest delay between an event's due time and when it ran

    @property
    def now(self) -> float:
        return time.monotonic() - self._t0

    def at(self, t: float, fn: Callable[[], None]) -> None:
        with self._lock:
            self._seq += 1
            heapq.heappush(self._h, (max(t, self.now), self._seq, fn))

    def after(self, dt: float, fn: Callable[[], None]) -> None:
        self.at(self.now + dt, fn)

    def post(self, fn: Callable[[], None]) -> None:
        self.at(self.now, fn)

    def run(self, until: float) -> None:
        while True:
            now = self.now
            if now >= until:
                return
            fn = None
            with self._lock:
                if self._h and self._h[0][0] <= now:
                    t, _, fn = heapq.heappop(self._h)
                    wait = 0.0
                else:
                    wait = (self._h[0][0] - now) if self._h else until - now
            if fn is not None:
                self.max_lag = max(self.max_lag, now - t)
                fn()
            else:
                time.sleep(min(max(wait, 0.0), 0.01))
