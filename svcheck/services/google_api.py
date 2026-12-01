"""Accès bas niveau aux API : Street View Metadata (Google), Geocoding
(Google) et Base Adresse Nationale (data.gouv.fr).

Seule l'API Metadata de Street View est utilisée pour la présence : elle est
GRATUITE (pas de téléchargement d'image), contrairement à babayaga_app qui
télécharge des panoramas pour l'analyse IA.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from urllib.parse import urlencode, urlparse

import requests

from svcheck.models.exceptions import AddressNotFoundError, ApiDeniedError, TransientError
from svcheck.services.geo import expand_address_abbreviations
from svcheck.services.rate_limiter import RateLimiter

log = logging.getLogger(__name__)

SV_METADATA_URL = "https://maps.googleapis.com/maps/api/streetview/metadata"
GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
BAN_URL = "https://api-adresse.data.gouv.fr/search/"


def sign_url(url: str, secret: str) -> str:
    """Signature HMAC-SHA1 d'une URL Google Maps (exemple officiel Google)."""
    u = urlparse(url)
    to_sign = u.path + "?" + u.query
    key = base64.urlsafe_b64decode(secret)
    sig = hmac.new(key, to_sign.encode(), hashlib.sha1)
    return url + "&signature=" + base64.urlsafe_b64encode(sig.digest()).decode()


class GoogleMapsClient:
    """Client HTTP avec limiteurs de débit séparés (Metadata / Geocoding)."""

    def __init__(self, api_key: str, signing_secret: str = "", sv_qps: float = 4.0,
                 geo_qps: float = 8.0, penalty_s: float = 3.0, timeout: float = 15.0):
        self.api_key = api_key
        self.signing_secret = signing_secret
        self.timeout = timeout
        self.sv_limiter = RateLimiter(sv_qps, penalty_s)
        self.geo_limiter = RateLimiter(geo_qps, penalty_s)
        self._session = requests.Session()

    def _url(self, base: str, params: dict) -> str:
        full = base + "?" + urlencode(params)
        if self.signing_secret:
            try:
                return sign_url(full, self.signing_secret)
            except (ValueError, TypeError) as exc:
                log.warning("Signature d'URL impossible, appel non signé : %s", exc)
        return full

    def _get_json(self, url: str) -> dict:
        try:
            resp = self._session.get(url, timeout=self.timeout)
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise TransientError(f"Erreur réseau : {exc}") from exc

    # ── Street View Metadata ────────────────────────────────────────────────
    def sv_metadata(self, lat: float, lng: float, radius: int, outdoor: bool = True) -> dict:
        """Un appel Metadata brut. Renvoie le JSON (champ status)."""
        params = {"location": f"{lat:.7f},{lng:.7f}", "radius": int(radius), "key": self.api_key}
        if outdoor:
            params["source"] = "outdoor"
        self.sv_limiter.wait()
        return self._get_json(self._url(SV_METADATA_URL, params))

    # ── Géocodage ──────────────────────────────────────────────────────────
    def geocode_ban(self, address: str) -> tuple[float, float, str] | None:
        """BAN (gratuite, précise au numéro). Résultat seulement si numéro
        exact (type housenumber), score ≥ 0.5 et même code postal."""
        try:
            resp = self._session.get(BAN_URL, params={"q": address, "limit": 1}, timeout=3)
            data = resp.json()
        except (requests.RequestException, ValueError):
            return None
        feats = data.get("features") or []
        if not feats:
            return None
        props = feats[0].get("properties", {})
        if props.get("type") != "housenumber" or (props.get("score") or 0) < 0.5:
            return None
        cp_demande = re.search(r"\b(\d{5})\b", str(address))
        if cp_demande and props.get("postcode") and cp_demande.group(1) != props["postcode"]:
            return None
        lng, lat = feats[0]["geometry"]["coordinates"]
        return lat, lng, props.get("label") or address

    def geocode_google(self, address: str, attempts: int = 3) -> tuple[float, float, str]:
        params = {"address": expand_address_abbreviations(address), "key": self.api_key}
        last = "UNKNOWN"
        for attempt in range(attempts):
            self.geo_limiter.wait()
            data = self._get_json(self._url(GEOCODE_URL, params))
            st = data.get("status")
            if st == "OK":
                res = data["results"][0]
                loc = res["geometry"]["location"]
                return loc["lat"], loc["lng"], res.get("formatted_address", address)
            if st == "ZERO_RESULTS":
                raise AddressNotFoundError("adresse introuvable (géocodage ZERO_RESULTS)")
            if st == "REQUEST_DENIED":
                raise ApiDeniedError(f"Géocodage refusé par Google : {data.get('error_message', st)}")
            last = st
            self.geo_limiter.penalize()
        raise TransientError(f"Géocodage limité par Google ({last})")
