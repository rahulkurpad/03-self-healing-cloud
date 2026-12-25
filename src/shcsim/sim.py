"""Minimal deterministic discrete-event engine."""
from __future__ import annotations

import heapq
from typing import Callable


class Sim:
    def __init__(self) -> None:
        self.now = 0.0
        self._h: list = []
        self._seq = 0

    def at(self, t: float, fn: Callable[[], None]) -> None:
        self._seq += 1
        heapq.heappush(self._h, (max(t, self.now), self._seq, fn))

    def after(self, dt: float, fn: Callable[[], None]) -> None:
        self.at(self.now + dt, fn)

    def run(self, until: float) -> None:
        while self._h and self._h[0][0] <= until:
            t, _, fn = heapq.heappop(self._h)
            self.now = t
            fn()
        self.now = until
