"""Limiteur de débit partagé entre tous les threads (repris de babayaga_app).

Débit FIXE (qps) + pause globale FIXE à chaque throttling détecté : tous les
workers ralentissent ensemble au lieu de bombarder Google. Volontairement
sans escalade (l'escalade bloquait des lots entiers dans babayaga_app)."""

from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, qps: float, penalty_s: float = 3.0):
        self._interval = (1.0 / qps) if qps and qps > 0 else 0.0
        self._penalty_s = penalty_s
        self._lock = threading.Lock()
        self._next_free = 0.0
        self._penalty_until = 0.0
        self.throttle_hits = 0

    def wait(self) -> None:
        """À appeler AVANT chaque requête. Bloque juste ce qu'il faut."""
        if self._interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_free, self._penalty_until)
            self._next_free = start + self._interval
            delay = start - now
        if delay > 0:
            time.sleep(delay)  # hors verrou : les autres threads avancent

    def penalize(self, seconds: float | None = None) -> None:
        """Signale un throttling → tout le monde marque une pause."""
        s = self._penalty_s if seconds is None else seconds
        with self._lock:
            self.throttle_hits += 1
            self._penalty_until = max(self._penalty_until, time.monotonic() + s)
