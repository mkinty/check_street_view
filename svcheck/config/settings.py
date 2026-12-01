"""Réglages de l'application.

Les valeurs par défaut reprennent celles de babayaga_app
(babayaga/config/settings.py) pour que la recherche Street View se comporte
de la même façon :

- rayons de recherche progressifs 50 → 100 → 200 m (SV_RAYONS_RECHERCHE) ;
- distance max caméra ↔ adresse 200 m (MAX_CAMERA_DISTANCE) ;
- positions de secours à 30 puis 60 m dans les 4 directions
  (SV_DECALAGES_SECOURS) quand le point exact n'a aucune vue ;
- dernier recours sans le filtre « extérieur » (vues contribuées) ;
- débit Google lissé (GOOGLE_SV_QPS = 4, GOOGLE_QPS = 8) et pause
  globale de 3 s à chaque throttling (GOOGLE_PENALITE_S) ;
- géocodage BAN prioritaire, Google en repli.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

# Noms des colonnes écrites dans l'Excel final.
COL_PRESENCE = "Présence Street View"
COL_LIEN = "Lien Street View"
COL_DETAIL = "Détail Street View"


@dataclass
class AppSettings:
    # ── Accès Google ────────────────────────────────────────────────────────
    # Vide = lu dans l'environnement / .env (SVCHECK_API_KEY ou BABAYAGA_API_KEY).
    api_key: str = ""
    # Secret de signature des URL Google Maps (optionnel).
    signing_secret: str = ""

    # ── Recherche Street View (identique à babayaga_app) ───────────────────
    rayons_recherche: list[int] = field(default_factory=lambda: [50, 100, 200])
    tentatives_par_rayon: int = 3
    max_camera_distance: int = 200
    secours_enabled: bool = True
    decalages_secours: list[int] = field(default_factory=lambda: [30, 60])
    fallback_sans_filtre_exterieur: bool = True
    ban_geocoding_enabled: bool = True

    # ── Débit / parallélisme ───────────────────────────────────────────────
    workers: int = 8
    sv_qps: float = 4.0
    geo_qps: float = 8.0
    penalite_throttling_s: float = 3.0
    second_passage: bool = True

    # ── Export ──────────────────────────────────────────────────────────────
    # Vide = Bureau (ou dossier personnel) → sous-dossier horodaté.
    export_dir: str = ""
    auto_export: bool = True
    export_consolide: bool = True
    colonne_detail: bool = False

    # ── Divers ──────────────────────────────────────────────────────────────
    last_import_dir: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "AppSettings":
        """Construit des réglages à partir d'un dict (JSON). Les clés inconnues
        sont ignorées, les valeurs invalides retombent sur le défaut."""
        base = cls()
        if not data:
            return base
        known = {f.name: f for f in fields(cls)}
        for key, value in data.items():
            if key not in known:
                continue
            default = getattr(base, key)
            try:
                if isinstance(default, bool):
                    value = bool(value)
                elif isinstance(default, int):
                    value = int(value)
                elif isinstance(default, float):
                    value = float(value)
                elif isinstance(default, list):
                    value = [int(v) for v in value]
                elif isinstance(default, str):
                    value = "" if value is None else str(value)
            except (TypeError, ValueError):
                continue
            setattr(base, key, value)
        base.normalize()
        return base

    def normalize(self) -> None:
        """Borne les valeurs pour éviter un paramétrage absurde."""
        self.rayons_recherche = sorted({max(10, min(int(r), 5000)) for r in self.rayons_recherche}) or [50, 100, 200]
        self.decalages_secours = sorted({max(5, min(int(d), 1000)) for d in self.decalages_secours})
        self.tentatives_par_rayon = max(1, min(self.tentatives_par_rayon, 10))
        self.max_camera_distance = max(10, min(self.max_camera_distance, 5000))
        self.workers = max(1, min(self.workers, 32))
        self.sv_qps = max(0.5, min(self.sv_qps, 100.0))
        self.geo_qps = max(0.5, min(self.geo_qps, 100.0))
        self.penalite_throttling_s = max(0.0, min(self.penalite_throttling_s, 60.0))
