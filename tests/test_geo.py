import pytest

from svcheck.services.geo import (
    distance_m,
    expand_address_abbreviations,
    heading_deg,
    offset_point,
    parse_coordinate,
    to_wgs84,
)


def test_parse_coordinate_virgule_francaise():
    assert parse_coordinate("734446,73") == pytest.approx(734446.73)
    assert parse_coordinate(" 6651173.49 ") == pytest.approx(6651173.49)
    assert parse_coordinate(12) == 12.0
    assert parse_coordinate("") is None
    assert parse_coordinate("abc") is None
    assert parse_coordinate(None) is None


def test_lambert93_vers_wgs84_anlezy():
    # 2 QUARTIER DAMAS 58270 ANLEZY (fichier LOT58006) — Nièvre
    lat, lng = to_wgs84("734446,73", "6651173,49")
    assert 46.9 < lat < 47.0
    assert 3.4 < lng < 3.6


def test_coordonnees_deja_en_wgs84():
    assert to_wgs84(2.35, 48.85) == (48.85, 2.35)


def test_coordonnees_invalides():
    assert to_wgs84(None, "1") is None
    assert to_wgs84("0", "0") is None
    assert to_wgs84("x", "y") is None


def test_offset_et_distance_coherents():
    lat, lng = 46.95, 3.5
    for brg in (0, 90, 180, 270):
        p = offset_point(lat, lng, brg, 60)
        assert distance_m(lat, lng, *p) == pytest.approx(60, abs=0.1)
        diff = abs(heading_deg(lat, lng, *p) - brg) % 360
        assert min(diff, 360 - diff) < 0.1


def test_abreviations():
    assert expand_address_abbreviations("3 RTE DE ST JEAN") == "3 ROUTE DE SAINT JEAN"
    assert expand_address_abbreviations("3 RUE DU BOURG") == "3 RUE DU BOURG"
