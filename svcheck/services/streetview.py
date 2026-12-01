"""Recherche de présence Street View pour une adresse.

Reproduit la logique de recherche de babayaga_app
(services/streetview.get_streetview_metadata + secours P1 de ui/app.py),
sans téléchargement d'image ni analyse :

1. Point cible : X BAN > X ID immeuble > géocodage (BAN puis Google).
2. Métadonnées Street View à rayons PROGRESSIFS (50 → 100 → 200 m par
   défaut), filtre « extérieur », plusieurs tentatives par rayon en cas de
   throttling (jamais pris pour une absence).
3. Dernier recours sans le filtre « extérieur » (vues contribuées / 360°).
4. Si le point exact n'a AUCUNE vue (ZERO_RESULTS) et que les coordonnées
   viennent du fichier : positions de secours décalées (30 puis 60 m) dans
   les 4 directions.
5. La caméra trouvée doit être à ≤ distance max (200 m) de l'adresse, sinon
   la vue est jugée trop éloignée → « non ».
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from svcheck.config.settings import AppSettings
from svcheck.models.address import AddressItem, GpsSource, SVResult, SVStatus
from svcheck.models.exceptions import (
    AddressNotFoundError,
    ApiDeniedError,
    NoStreetViewError,
    SVCheckError,
    TransientError,
)
from svcheck.services.geo import direction_cardinale, distance_m, heading_deg, offset_point
from svcheck.services.google_api import GoogleMapsClient

log = logging.getLogger(__name__)

_SECOURS_BEARINGS = (0, 90, 180, 270)


@dataclass
class Panorama:
    lat: float
    lng: float
    pano_id: str | None
    date: str
    radius: int
    outdoor: bool = True


def build_streetview_link(cam_lat: float, cam_lng: float, heading: float = 0.0,
                          pano_id: str | None = None) -> str:
    """Lien Google Maps (URL officielle « Maps URLs ») ouvrant Street View
    sur le panorama trouvé, orienté vers l'adresse. Le pano_id épingle le
    panorama exact (sinon Google peut en choisir un autre au même endroit)."""
    url = (f"https://www.google.com/maps/@?api=1&map_action=pano"
           f"&viewpoint={cam_lat:.7f},{cam_lng:.7f}&heading={heading % 360:.0f}&pitch=0&fov=80")
    if pano_id:
        url += f"&pano={pano_id}"
    return url


class StreetViewChecker:
    def __init__(self, client: GoogleMapsClient, settings: AppSettings,
                 sleep: Callable[[float], None] = time.sleep):
        self.client = client
        self.s = settings
        self._sleep = sleep

    # ── 1. Point cible ─────────────────────────────────────────────────────
    def locate(self, item: AddressItem) -> tuple[float, float]:
        if item.target_lat is not None and item.target_lng is not None:
            return item.target_lat, item.target_lng
        if self.s.ban_geocoding_enabled:
            ban = self.client.geocode_ban(item.address)
            if ban:
                return ban[0], ban[1]
        lat, lng, _ = self.client.geocode_google(item.address)
        return lat, lng

    # ── 2-3. Recherche de panorama à rayons progressifs ────────────────────
    def find_panorama(self, lat: float, lng: float) -> Panorama:
        for radius in self.s.rayons_recherche:
            last = "UNKNOWN"
            for attempt in range(self.s.tentatives_par_rayon):
                try:
                    data = self.client.sv_metadata(lat, lng, radius, outdoor=True)
                    status = data.get("status")
                except TransientError as exc:   # coupure réseau : comme un throttling
                    data, status = {}, f"RESEAU ({exc})"
                if status == "OK":
                    return self._to_panorama(data, radius, outdoor=True)
                if status == "ZERO_RESULTS":
                    break                       # rien à ce rayon → rayon suivant
                if status == "REQUEST_DENIED":
                    raise ApiDeniedError(f"Street View refusé par Google : "
                                         f"{data.get('error_message', status)}")
                if status in ("INVALID_REQUEST", "NOT_FOUND"):
                    raise SVCheckError(f"Requête Street View invalide ({status})")
                # OVER_QUERY_LIMIT / UNKNOWN_ERROR / réseau → throttling
                last = status
                self.client.sv_limiter.penalize()
                if attempt < self.s.tentatives_par_rayon - 1:
                    self._sleep(0.6 * (attempt + 1))
            else:
                raise TransientError(f"Street View limité par Google ({last}) au rayon {radius} m")

        if self.s.fallback_sans_filtre_exterieur:
            radius = self.s.rayons_recherche[-1]
            try:
                data = self.client.sv_metadata(lat, lng, radius, outdoor=False)
                if data.get("status") == "OK":
                    return self._to_panorama(data, radius, outdoor=False)
            except TransientError:
                pass

        rayons = "/".join(str(r) for r in self.s.rayons_recherche)
        raise NoStreetViewError(f"aucun panorama dans {rayons} m")

    @staticmethod
    def _to_panorama(data: dict, radius: int, outdoor: bool) -> Panorama:
        loc = data["location"]
        return Panorama(lat=loc["lat"], lng=loc["lng"], pano_id=data.get("pano_id"),
                        date=data.get("date", ""), radius=radius, outdoor=outdoor)

    # ── Pipeline complet pour une adresse ──────────────────────────────────
    def check(self, item: AddressItem) -> SVResult:
        """Ne lève que ApiDeniedError (problème global de clé) ; toute autre
        issue est décrite dans le SVResult renvoyé."""
        try:
            t_lat, t_lng = self.locate(item)
        except AddressNotFoundError as exc:
            return SVResult(SVStatus.NON, detail=f"Adresse introuvable : {exc}")
        except TransientError as exc:
            return SVResult(SVStatus.INDETERMINE, detail=str(exc), transient=True)

        try:
            pano = self.find_panorama(t_lat, t_lng)
            via = ""
        except NoStreetViewError as exc:
            pano, via, transient = self._secours(item, t_lat, t_lng)
            if pano is None:
                if transient:
                    return SVResult(SVStatus.INDETERMINE, transient=True,
                                    detail=f"{exc} ; positions de secours interrompues par Google")
                extra = (f" (ni à {self.s.decalages_secours[-1]} m autour)"
                         if self._secours_applicable(item) else "")
                return SVResult(SVStatus.NON, detail=f"Pas de Street View : {exc}{extra}")
        except TransientError as exc:
            return SVResult(SVStatus.INDETERMINE, detail=str(exc), transient=True)
        except ApiDeniedError:
            raise
        except SVCheckError as exc:
            return SVResult(SVStatus.INDETERMINE, detail=str(exc))

        dist = distance_m(t_lat, t_lng, pano.lat, pano.lng)
        if dist > self.s.max_camera_distance:
            return SVResult(
                SVStatus.NON, camera_lat=pano.lat, camera_lng=pano.lng, pano_id=pano.pano_id,
                photo_date=pano.date, distance_m=dist,
                detail=(f"Vue la plus proche à {dist:.0f} m vers le "
                        f"{direction_cardinale(t_lat, t_lng, pano.lat, pano.lng)} "
                        f"(> {self.s.max_camera_distance} m) : trop éloignée"))

        heading = heading_deg(pano.lat, pano.lng, t_lat, t_lng) if dist >= 3 else 0.0
        parts = [f"Vue à {dist:.0f} m", f"rayon {pano.radius} m"]
        if pano.date:
            parts.append(f"prise {pano.date}")
        if not pano.outdoor:
            parts.append("vue contribuée (hors filtre extérieur)")
        if via:
            parts.append(via)
        return SVResult(
            SVStatus.OUI,
            link=build_streetview_link(pano.lat, pano.lng, heading, pano.pano_id),
            detail=", ".join(parts), camera_lat=pano.lat, camera_lng=pano.lng,
            pano_id=pano.pano_id, photo_date=pano.date, distance_m=dist, heading=heading)

    # ── 4. Positions de secours ────────────────────────────────────────────
    def _secours_applicable(self, item: AddressItem) -> bool:
        # Comme babayaga_app : seulement quand le point vient du fichier
        # (X BAN / X ID immeuble), pas d'un géocodage.
        return (self.s.secours_enabled and bool(self.s.decalages_secours)
                and item.gps_source != GpsSource.ADRESSE)

    def _secours(self, item: AddressItem, t_lat: float, t_lng: float
                 ) -> tuple[Panorama | None, str, bool]:
        """Renvoie (panorama, libellé, transitoire_rencontré)."""
        if not self._secours_applicable(item):
            return None, "", False
        transient = False
        for off in self.s.decalages_secours:
            for brg in _SECOURS_BEARINGS:
                p_lat, p_lng = offset_point(t_lat, t_lng, brg, off)
                try:
                    pano = self.find_panorama(p_lat, p_lng)
                except NoStreetViewError:
                    continue
                except TransientError:
                    transient = True
                    continue
                except ApiDeniedError:
                    raise
                except SVCheckError:
                    continue
                if distance_m(t_lat, t_lng, pano.lat, pano.lng) <= self.s.max_camera_distance:
                    return pano, f"trouvée via position de secours à {off} m", False
        return None, "", transient
