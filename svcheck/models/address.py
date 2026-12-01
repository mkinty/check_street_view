"""Modèles de données : fichier importé, adresse, résultat Street View."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class SVStatus(StrEnum):
    PENDING = "en attente"
    OUI = "oui"
    NON = "non"
    # Erreur non résolue (throttling persistant, clé refusée, réseau…) :
    # on ne sait PAS s'il y a une vue → jamais confondu avec « non ».
    INDETERMINE = "indéterminé"


class GpsSource(StrEnum):
    X_BAN = "X BAN"
    X_ID_IMMEUBLE = "X ID immeuble"
    ADRESSE = "Adresse (géocodage)"


@dataclass
class ImportedFile:
    path: str
    name: str
    sheet_name: str
    columns: dict[str, int]  # nom logique → index de colonne (1-based)
    n_addresses: int = 0


@dataclass
class SVResult:
    status: SVStatus
    link: str = ""
    detail: str = ""
    camera_lat: float | None = None
    camera_lng: float | None = None
    pano_id: str | None = None
    photo_date: str = ""
    distance_m: float | None = None
    heading: float | None = None
    # True = échec transitoire (throttling…) : l'adresse peut être reprise.
    transient: bool = False


@dataclass
class AddressItem:
    source_path: str
    source_file: str
    excel_row: int
    address: str
    target_lat: float | None = None
    target_lng: float | None = None
    gps_source: GpsSource = GpsSource.ADRESSE
    result: SVResult = field(default_factory=lambda: SVResult(SVStatus.PENDING))

    @property
    def status(self) -> SVStatus:
        return self.result.status

    @property
    def key(self) -> tuple[str, int]:
        return (self.source_path, self.excel_row)
