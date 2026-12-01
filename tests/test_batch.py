import threading

import svcheck.services.batch as batch_mod
from svcheck.config.settings import AppSettings
from svcheck.models.address import AddressItem, GpsSource, SVStatus
from svcheck.services.batch import BatchRunner
from svcheck.services.streetview import StreetViewChecker
from tests.fakes import PARIS, THROTTLE, FakeClient, near, ok


def items(n):
    out = []
    for i in range(n):
        it = AddressItem("f.xlsx", "f.xlsx", i + 2, f"{i} RUE X")
        it.target_lat, it.target_lng = near(*PARIS, i * 1000)
        it.gps_source = GpsSource.X_BAN
        out.append(it)
    return out


def test_second_passage_recupere_les_transitoires(monkeypatch):
    monkeypatch.setattr(batch_mod, "SECOND_PASS_PAUSE_S", 0)
    seen: dict[tuple, int] = {}
    lock = threading.Lock()

    def responder(lat, lng, r, outdoor, i):
        key = (round(lat, 5), round(lng, 5))
        with lock:
            seen[key] = seen.get(key, 0) + 1
            n = seen[key]
        # Chaque adresse est throttlée 3 fois (1er passage) puis répond OK.
        return THROTTLE if n <= 3 else ok(*near(lat, lng, 5))

    chk = StreetViewChecker(FakeClient(responder), AppSettings(), sleep=lambda s: None)
    its = items(6)
    stats = BatchRunner(chk, workers=3).run(its, threading.Event())
    assert all(it.status == SVStatus.OUI for it in its)
    assert (stats.done, stats.oui, stats.indetermine) == (6, 6, 0)


def test_arret_laisse_les_adresses_en_attente():
    stop = threading.Event()
    stop.set()
    chk = StreetViewChecker(FakeClient(lambda *a: ok(*PARIS)), AppSettings(), sleep=lambda s: None)
    its = items(4)
    stats = BatchRunner(chk, workers=2).run(its, stop)
    assert stats.stopped and stats.done == 0
    assert all(it.status == SVStatus.PENDING for it in its)


def test_cle_refusee_arrete_le_lot():
    chk = StreetViewChecker(FakeClient(lambda *a: {"status": "REQUEST_DENIED"}), AppSettings(),
                            sleep=lambda s: None)
    stats = BatchRunner(chk, workers=1).run(items(3), threading.Event())
    assert stats.fatal_error and stats.stopped
