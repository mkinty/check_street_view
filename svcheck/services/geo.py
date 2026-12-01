"""Calculs géographiques purs (aucun appel réseau)."""

from __future__ import annotations

import math
import re

from pyproj import Transformer

# Lambert 93 (EPSG:2154) → WGS84 (EPSG:4326), comme babayaga_app.
_LAMBERT_TO_WGS84 = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)

_EARTH_R = 6371000.0

ABREVIATIONS_ADRESSE = {
    "ST": "SAINT", "STE": "SAINTE", "STS": "SAINTS", "STES": "SAINTES",
    "MT": "MONT", "MTS": "MONTS", "MGNE": "MONTAGNE",
    "GD": "GRAND", "GDE": "GRANDE", "GDS": "GRANDS", "GDES": "GRANDES",
    "ND": "NOTRE DAME", "CHPL": "CHAPELLE", "CHAT": "CHATEAU", "BRG": "BOURG",
    "RTE": "ROUTE", "CHEM": "CHEMIN", "CHE": "CHEMIN", "AV": "AVENUE",
    "AVE": "AVENUE", "BD": "BOULEVARD", "BLD": "BOULEVARD", "IMP": "IMPASSE",
    "ALL": "ALLEE", "PL": "PLACE", "RES": "RESIDENCE", "HAM": "HAMEAU",
    "FG": "FAUBOURG", "CRS": "COURS", "SEN": "SENTIER", "PROL": "PROLONGEE",
    "LD": "LIEU DIT", "ZA": "ZONE ARTISANALE", "ZI": "ZONE INDUSTRIELLE",
}
_ABREV_RE = re.compile(
    r"\b(" + "|".join(sorted(ABREVIATIONS_ADRESSE, key=len, reverse=True)) + r")\b\.?",
    re.IGNORECASE,
)


def expand_address_abbreviations(address: str) -> str:
    """« 38470 ST GERVAIS » → « 38470 SAINT GERVAIS » (améliore le géocodage Google)."""
    if not address:
        return address
    return _ABREV_RE.sub(lambda m: ABREVIATIONS_ADRESSE.get(m.group(1).upper(), m.group(0)), str(address))


def parse_coordinate(value) -> float | None:
    """Convertit une cellule Excel en float. Accepte la virgule décimale
    française (« 734446,73 ») stockée en texte. None si invalide."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def to_wgs84(x, y) -> tuple[float, float] | None:
    """Coordonnées source → (lat, lng) WGS84.

    Même règle que babayaga_app : X > 100 000 ⇒ Lambert 93, sinon on
    considère que X = longitude et Y = latitude."""
    fx, fy = parse_coordinate(x), parse_coordinate(y)
    if fx is None or fy is None or (fx == 0 and fy == 0):
        return None
    if fx > 100000:
        lng, lat = _LAMBERT_TO_WGS84.transform(fx, fy)
    else:
        lat, lng = fy, fx
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or math.isinf(lat) or math.isnan(lat):
        return None
    return lat, lng


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Distance haversine en mètres."""
    r1, r2 = math.radians(lat1), math.radians(lat2)
    dla, dln = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dla / 2) ** 2 + math.cos(r1) * math.cos(r2) * math.sin(dln / 2) ** 2
    return _EARTH_R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def heading_deg(from_lat: float, from_lng: float, to_lat: float, to_lng: float) -> float:
    """Cap boussole (0° = nord, sens horaire) du point 1 vers le point 2."""
    f1, f2 = math.radians(from_lat), math.radians(to_lat)
    d_lng = math.radians(to_lng - from_lng)
    x = math.sin(d_lng) * math.cos(f2)
    y = math.cos(f1) * math.sin(f2) - math.sin(f1) * math.cos(f2) * math.cos(d_lng)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def direction_cardinale(lat1: float, lng1: float, lat2: float, lng2: float) -> str:
    noms = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"]
    return noms[int((heading_deg(lat1, lng1, lat2, lng2) + 22.5) % 360 // 45)]


def offset_point(lat: float, lng: float, bearing: float, dist_m: float) -> tuple[float, float]:
    """Point situé à dist_m mètres de (lat, lng) dans la direction bearing."""
    br = math.radians(bearing)
    lat1, lng1 = math.radians(lat), math.radians(lng)
    ang = dist_m / _EARTH_R
    lat2 = math.asin(math.sin(lat1) * math.cos(ang) + math.cos(lat1) * math.sin(ang) * math.cos(br))
    lng2 = lng1 + math.atan2(math.sin(br) * math.sin(ang) * math.cos(lat1),
                             math.cos(ang) - math.sin(lat1) * math.sin(lat2))
    return math.degrees(lat2), math.degrees(lng2)
