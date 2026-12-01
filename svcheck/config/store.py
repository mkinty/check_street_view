"""Chargement / sauvegarde des réglages et des secrets.

- Réglages : ~/.check_street_view/config.json (stable d'une version à l'autre).
- Secrets  : réglages (si saisis dans l'interface) > variables d'environnement
  > fichier .env à la racine du projet. Les noms de variables de babayaga_app
  (BABAYAGA_API_KEY, BABAYAGA_MAPS_SIGNING_SECRET) sont acceptés pour pouvoir
  réutiliser le même .env.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from svcheck.config.settings import AppSettings

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path.home() / ".check_street_view"
CONFIG_FILE = CONFIG_DIR / "config.json"

_API_KEY_VARS = ("SVCHECK_API_KEY", "BABAYAGA_API_KEY", "GOOGLE_MAPS_API_KEY")
_SECRET_VARS = ("SVCHECK_MAPS_SIGNING_SECRET", "BABAYAGA_MAPS_SIGNING_SECRET")


def load_dotenv(path: Path | None = None) -> None:
    """Charge un fichier .env dans os.environ (sans écraser l'existant)."""
    env_path = path or (PROJECT_ROOT / ".env")
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _first_env(names: tuple[str, ...]) -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return ""


def effective_api_key(settings: AppSettings) -> str:
    return settings.api_key.strip() or _first_env(_API_KEY_VARS)


def effective_signing_secret(settings: AppSettings) -> str:
    return settings.signing_secret.strip() or _first_env(_SECRET_VARS)


def load_settings(path: Path | None = None) -> AppSettings:
    cfg = path or CONFIG_FILE
    if not cfg.is_file():
        return AppSettings()
    try:
        return AppSettings.from_dict(json.loads(cfg.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        log.warning("Configuration illisible (%s) : valeurs par défaut utilisées", exc)
        return AppSettings()


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    cfg = path or CONFIG_FILE
    try:
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(settings.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("Sauvegarde de la configuration impossible : %s", exc)
