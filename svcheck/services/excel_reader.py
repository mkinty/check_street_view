"""Import des fichiers Excel d'audit (même logique que babayaga_app).

- Onglet « Audit » (insensible à la casse/espaces), sinon l'onglet actif.
- Colonnes repérées par NOM d'en-tête (ligne 1).
- Coordonnées : X BAN/Y BAN en priorité, puis X ID immeuble/Y ID immeuble,
  sinon géocodage de l'adresse au moment du traitement.
- Lignes « fantômes » ignorées : arrêt après 100 lignes sans adresse.
"""

from __future__ import annotations

import os
from pathlib import Path

import openpyxl

from svcheck.models.address import AddressItem, GpsSource, ImportedFile
from svcheck.models.exceptions import ExcelFormatError
from svcheck.services.geo import to_wgs84

EXCEL_EXTENSIONS = (".xlsx", ".xlsm")
EXPORT_DIR_PREFIX = "Check Street View"
CONSOLIDATED_NAME = "Check Street View - COMPLET.xlsx"

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "adresse": ("adresse", "address"),
    "x_ban": ("x ban", "x_ban"),
    "y_ban": ("y ban", "y_ban"),
    "x_id_imm": ("x id immeuble", "x_id_immeuble"),
    "y_id_imm": ("y id immeuble", "y_id_immeuble"),
}
_EMPTY_STREAK_STOP = 100


def get_audit_sheet(wb):
    for name in wb.sheetnames:
        if name.strip().lower() == "audit":
            return wb[name]
    return wb.active


def map_columns(header_row) -> dict[str, int]:
    """En-têtes → {nom logique: index 1-based}."""
    headers: dict[str, int] = {}
    for idx, value in enumerate(header_row, 1):
        if value is not None and str(value).strip():
            headers.setdefault(str(value).strip().lower(), idx)
    columns = {}
    for logical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in headers:
                columns[logical] = headers[alias]
                break
    return columns


def _cell(row: tuple, col: int | None):
    if not col or col > len(row):
        return None
    return row[col - 1]


def read_excel(path: str | os.PathLike) -> tuple[ImportedFile, list[AddressItem]]:
    path = str(path)
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # fichier corrompu, chiffré, pas un xlsx…
        raise ExcelFormatError(f"{os.path.basename(path)} : ouverture impossible ({exc})") from exc
    try:
        ws = get_audit_sheet(wb)
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            raise ExcelFormatError(f"{os.path.basename(path)} : onglet « {ws.title} » vide")
        columns = map_columns(header)
        if "adresse" not in columns:
            raise ExcelFormatError(f"{os.path.basename(path)} : colonne « Adresse » introuvable "
                                   f"dans l'onglet « {ws.title} »")

        name = os.path.basename(path)
        items: list[AddressItem] = []
        empty = 0
        for row_num, row in enumerate(rows, 2):
            raw = _cell(row, columns["adresse"])
            if raw is None or not str(raw).strip():
                empty += 1
                if empty >= _EMPTY_STREAK_STOP:
                    break
                continue
            empty = 0
            item = AddressItem(source_path=path, source_file=name, excel_row=row_num,
                               address=" ".join(str(raw).split()))
            ban = to_wgs84(_cell(row, columns.get("x_ban")), _cell(row, columns.get("y_ban")))
            if ban:
                item.target_lat, item.target_lng = ban
                item.gps_source = GpsSource.X_BAN
            else:
                imm = to_wgs84(_cell(row, columns.get("x_id_imm")), _cell(row, columns.get("y_id_imm")))
                if imm:
                    item.target_lat, item.target_lng = imm
                    item.gps_source = GpsSource.X_ID_IMMEUBLE
            items.append(item)
        info = ImportedFile(path=path, name=name, sheet_name=ws.title, columns=columns,
                            n_addresses=len(items))
        return info, items
    finally:
        wb.close()


def find_excel_files(folder: str | os.PathLike) -> list[str]:
    """Scan récursif d'un dossier. Ignore les fichiers temporaires Office
    (~$…) et les exports produits par cet outil."""
    found = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(EXPORT_DIR_PREFIX)]
        for fn in sorted(filenames):
            if fn.startswith("~$") or fn == CONSOLIDATED_NAME:
                continue
            if fn.lower().endswith(EXCEL_EXTENSIONS):
                found.append(str(Path(dirpath) / fn))
    return found
