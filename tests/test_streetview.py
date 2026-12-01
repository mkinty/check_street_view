import pytest

from svcheck.config.settings import AppSettings
from svcheck.models.address import AddressItem, GpsSource, SVStatus
from svcheck.models.exceptions import ApiDeniedError
from svcheck.services.streetview import StreetViewChecker, build_streetview_link
from tests.fakes import PARIS, THROTTLE, ZERO, FakeClient, near, ok


def make_item(gps=GpsSource.X_BAN, lat=PARIS[0], lng=PARIS[1]) -> AddressItem:
    it = AddressItem(source_path="f.xlsx", source_file="f.xlsx", excel_row=2, address="1 RUE X 75001 PARIS")
    if gps != GpsSource.ADRESSE:
        it.target_lat, it.target_lng, it.gps_source = lat, lng, gps
    return it


def checker(responder, settings=None, geocode=None):
    client = FakeClient(responder, geocode)
    return StreetViewChecker(client, settings or AppSettings(), sleep=lambda s: None), client


def test_trouve_au_premier_rayon():
    cam = near(*PARIS, 12)
    chk, client = checker(lambda *a: ok(*cam, pano="ABC"))
    res = chk.check(make_item())
    assert res.status == SVStatus.OUI
    assert "pano=ABC" in res.link and "map_action=pano" in res.link
    assert client.calls == [(round(PARIS[0], 6), round(PARIS[1], 6), 50, True)]


def test_rayons_progressifs():
    cam = near(*PARIS, 150)
    chk, client = checker(lambda lat, lng, radius, outdoor, i: ok(*cam) if radius == 200 else ZERO)
    res = chk.check(make_item())
    assert res.status == SVStatus.OUI
    assert [c[2] for c in client.calls] == [50, 100, 200]
    assert "rayon 200 m" in res.detail


def test_throttling_jamais_pris_pour_absence():
    chk, client = checker(lambda *a: THROTTLE)
    res = chk.check(make_item())
    assert res.status == SVStatus.INDETERMINE and res.transient
    assert len(client.calls) == 3  # 3 tentatives sur le 1er rayon puis abandon transitoire


def test_throttling_puis_succes():
    cam = near(*PARIS, 10)
    chk, _ = checker(lambda lat, lng, r, o, i: THROTTLE if i < 2 else ok(*cam))
    assert chk.check(make_item()).status == SVStatus.OUI


def test_recours_sans_filtre_exterieur():
    cam = near(*PARIS, 40)
    chk, client = checker(lambda lat, lng, r, outdoor, i: ZERO if outdoor else ok(*cam))
    res = chk.check(make_item())
    assert res.status == SVStatus.OUI
    assert "vue contribuée" in res.detail
    assert client.calls[3][3] is False


def test_positions_de_secours():
    # Aucune vue au point exact ni sans filtre ; une vue n'apparaît qu'au
    # point décalé de 60 m vers l'est (cap 90°).
    east60 = near(*PARIS, 60, 90)
    cam = near(*east60, 5)

    def responder(lat, lng, r, outdoor, i):
        if abs(lat - east60[0]) < 1e-6 and abs(lng - east60[1]) < 1e-6 and outdoor:
            return ok(*cam)
        return ZERO

    chk, _ = checker(responder)
    res = chk.check(make_item())
    assert res.status == SVStatus.OUI
    assert "secours à 60 m" in res.detail


def test_pas_de_secours_si_adresse_geocodee():
    s = AppSettings(ban_geocoding_enabled=False)
    chk, client = checker(lambda *a: ZERO, s, geocode={("google", "1 RUE X 75001 PARIS"): (*PARIS, "x")})
    res = chk.check(make_item(gps=GpsSource.ADRESSE))
    assert res.status == SVStatus.NON
    assert len(client.calls) == 4  # 3 rayons + recours sans filtre, aucun secours


def test_absence_reelle_avec_secours():
    chk, client = checker(lambda *a: ZERO)
    res = chk.check(make_item())
    assert res.status == SVStatus.NON and not res.link
    # 4 appels au point + 2 décalages × 4 directions × 4 appels
    assert len(client.calls) == 4 + 2 * 4 * 4


def test_camera_trop_eloignee():
    cam = near(*PARIS, 350)
    chk, _ = checker(lambda *a: ok(*cam), AppSettings(rayons_recherche=[500], secours_enabled=False))
    res = chk.check(make_item())
    assert res.status == SVStatus.NON
    assert "trop éloignée" in res.detail and not res.link


def test_adresse_introuvable():
    chk, _ = checker(lambda *a: ZERO, AppSettings(ban_geocoding_enabled=False))
    res = chk.check(make_item(gps=GpsSource.ADRESSE))
    assert res.status == SVStatus.NON and "introuvable" in res.detail


def test_cle_refusee_remonte():
    chk, _ = checker(lambda *a: {"status": "REQUEST_DENIED", "error_message": "bad key"})
    with pytest.raises(ApiDeniedError):
        chk.check(make_item())


def test_lien_oriente_vers_adresse():
    url = build_streetview_link(48.0, 2.0, 370.4, "P1")
    assert "viewpoint=48.0000000,2.0000000" in url and "heading=10" in url and url.endswith("pano=P1")
