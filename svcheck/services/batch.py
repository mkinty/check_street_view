"""Traitement par lot, parallélisé (ThreadPoolExecutor).

Comme babayaga_app : les adresses en échec TRANSITOIRE (throttling Google)
sont reprises automatiquement dans un SECOND PASSAGE en fin de lot, avec
moins de workers, au lieu d'être déclarées sans Street View."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from svcheck.models.address import AddressItem, SVResult, SVStatus
from svcheck.models.exceptions import ApiDeniedError
from svcheck.services.streetview import StreetViewChecker

log = logging.getLogger(__name__)

SECOND_PASS_WORKERS = 4
SECOND_PASS_PAUSE_S = 5.0


@dataclass
class BatchStats:
    total: int = 0
    done: int = 0
    oui: int = 0
    non: int = 0
    indetermine: int = 0
    started_at: float = field(default_factory=time.monotonic)
    stopped: bool = False
    fatal_error: str = ""

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    def eta_s(self) -> float | None:
        if self.done == 0 or self.done >= self.total:
            return None
        return self.elapsed / self.done * (self.total - self.done)


class BatchRunner:
    def __init__(self, checker: StreetViewChecker, workers: int = 8, second_pass: bool = True,
                 on_item: Callable[[AddressItem, BatchStats], None] | None = None,
                 on_log: Callable[[str], None] | None = None):
        self.checker = checker
        self.workers = max(1, workers)
        self.second_pass = second_pass
        self.on_item = on_item or (lambda item, stats: None)
        self.on_log = on_log or (lambda msg: None)
        self._lock = threading.Lock()

    def run(self, items: list[AddressItem], stop: threading.Event) -> BatchStats:
        stats = BatchStats(total=len(items))
        self._pass(items, stats, stop, self.workers, count=True)

        retry = [it for it in items if it.result.transient]
        if retry and self.second_pass and not stop.is_set() and not stats.fatal_error:
            self.on_log(f"Second passage sur {len(retry)} adresse(s) en échec transitoire "
                        f"(débit réduit, {SECOND_PASS_WORKERS} workers)…")
            if not stop.wait(SECOND_PASS_PAUSE_S):
                self._pass(retry, stats, stop, min(self.workers, SECOND_PASS_WORKERS), count=False)
        stats.stopped = stop.is_set()
        return stats

    def _pass(self, items: list[AddressItem], stats: BatchStats, stop: threading.Event,
              workers: int, count: bool) -> None:
        def task(item: AddressItem) -> SVResult:
            if stop.is_set():
                return item.result
            return self.checker.check(item)

        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="sv")
        try:
            futures = {pool.submit(task, it): it for it in items}
            for fut in as_completed(futures):
                item = futures[fut]
                try:
                    result = fut.result()
                except ApiDeniedError as exc:
                    stats.fatal_error = str(exc)
                    self.on_log(f"ARRÊT : {exc}")
                    stop.set()
                    continue
                except Exception as exc:  # bug inattendu : ne bloque pas le lot
                    log.exception("Erreur sur %s", item.address)
                    result = SVResult(SVStatus.INDETERMINE, detail=f"Erreur inattendue : {exc}")
                if result.status == SVStatus.PENDING:   # annulé par l'arrêt
                    continue
                with self._lock:
                    item.result = result
                    if count:
                        stats.done += 1
                    else:
                        # Reprise : l'adresse quitte le compteur « indéterminé »
                        # du premier passage avant d'être recomptée ci-dessous.
                        stats.indetermine -= 1
                    if result.status == SVStatus.OUI:
                        stats.oui += 1
                    elif result.status == SVStatus.NON:
                        stats.non += 1
                    else:
                        stats.indetermine += 1
                self.on_item(item, stats)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
