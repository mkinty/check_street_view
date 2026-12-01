"""Export des fichiers complétés (même principe que babayaga_app) :

- chaque fichier importé est RECOPIÉ tel quel (styles, formules, onglets) puis
  complété ligne à ligne (appariement par n° de ligne) ;
- colonnes « Présence Street View » (oui/non) et « Lien Street View » : la
  colonne existante est réutilisée, sinon elle est ajoutée en fin de tableau ;
- dépôt dans un dossier horodaté « Check Street View AAAA-MM-JJ_HHhMM » ;
- si plusieurs fichiers : un classeur « COMPLET » qui les empile ;
- sauvegarde tolérante aux verrous (fichier ouvert dans Excel / OneDrive).
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from svcheck.config.settings import COL_DETAIL, COL_LIEN, COL_PRESENCE, AppSettings
from svcheck.models.address import AddressItem, ImportedFile, SVStatus
from svcheck.services.excel_reader import (
    CONSOLIDATED_NAME,
    EXPORT_DIR_PREFIX,
    get_audit_sheet,
)

log = logging.getLogger(__name__)

_HDR_FILL = PatternFill("solid", fgColor="FF1F2937")
_HDR_FONT = Font(bold=True, color="FFFFFFFF", size=10)
_LINK_FONT = Font(color="FF0563C1", underline="single", size=10)
_STATUS_STYLE = {
    SVStatus.OUI: (PatternFill("solid", fgColor="FFDCFCE7"), Font(color="FF15803D", bold=True, size=10)),
    SVStatus.NON: (PatternFill("solid", fgColor="FFFEE2E2"), Font(color="FFB91C1C", bold=True, size=10)),
    SVStatus.INDETERMINE: (PatternFill("solid", fgColor="FFFEF3C7"), Font(color="FF92400E", bold=True, size=10)),
}


@dataclass
class ExportReport:
    out_dir: str
    files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def default_export_root() -> Path:
    home = Path.home()
    for cand in (os.environ.get("OneDrive"), str(home)):
        if cand and (Path(cand) / "Desktop").is_dir():
            return Path(cand) / "Desktop"
    return home


def safe_save(wb, out_path: Path) -> Path | None:
    """Réessaie si le fichier est verrouillé, sinon écrit sous un nom horodaté."""
    for _ in range(3):
        try:
            wb.save(out_path)
            return out_path
        except PermissionError:
            time.sleep(0.8)
    alt = out_path.with_name(f"{out_path.stem}_{time.strftime('%H%M%S')}{out_path.suffix}")
    try:
        wb.save(alt)
        log.warning("%s verrouillé → enregistré sous %s", out_path.name, alt.name)
        return alt
    except OSError as exc:
        log.error("Écriture impossible de %s : %s", out_path, exc)
        return None


def _last_header_col(ws) -> int:
    last = 0
    for idx, cell in enumerate(ws[1], 1):
        if cell.value is not None and str(cell.value).strip():
            last = idx
    return last


def _ensure_column(ws, header: str) -> int:
    """Index de la colonne `header` (insensible à la casse) ; créée à la fin sinon."""
    wanted = header.strip().lower()
    for idx, cell in enumerate(ws[1], 1):
        if cell.value is not None and str(cell.value).strip().lower() == wanted:
            return idx
    col = _last_header_col(ws) + 1
    c = ws.cell(row=1, column=col, value=header)
    c.fill, c.font = _HDR_FILL, _HDR_FONT
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.column_dimensions[c.column_letter].width = 22 if header != COL_LIEN else 45
    return col


def _write_item(ws, row: int, item: AddressItem, c_pres: int, c_lien: int, c_det: int | None) -> None:
    res = item.result
    pres = ws.cell(row=row, column=c_pres, value=res.status.value)
    style = _STATUS_STYLE.get(res.status)
    if style:
        pres.fill, pres.font = style
    pres.alignment = Alignment(horizontal="center", vertical="center")

    lien = ws.cell(row=row, column=c_lien)
    if res.status == SVStatus.OUI and res.link:
        lien.value = res.link
        lien.hyperlink = res.link
        lien.font = _LINK_FONT
    else:
        # Pas de vue : on ne laisse pas un ancien lien contredire « non ».
        lien.value = None
        lien.hyperlink = None
    if c_det:
        ws.cell(row=row, column=c_det, value=res.detail or None)


def write_completed_workbook(src_path: str, items: Iterable[AddressItem], out_path: Path,
                             with_detail: bool = False) -> Path | None:
    keep_vba = src_path.lower().endswith(".xlsm")
    wb = openpyxl.load_workbook(src_path, keep_vba=keep_vba)
    try:
        ws = get_audit_sheet(wb)
        c_pres = _ensure_column(ws, COL_PRESENCE)
        c_lien = _ensure_column(ws, COL_LIEN)
        c_det = _ensure_column(ws, COL_DETAIL) if with_detail else None
        for item in items:
            if item.status != SVStatus.PENDING:
                _write_item(ws, item.excel_row, item, c_pres, c_lien, c_det)
        return safe_save(wb, out_path)
    finally:
        wb.close()


def write_consolidated(files: list[ImportedFile], completed: dict[str, Path], out_path: Path,
                       items_by_file: dict[str, list[AddressItem]]) -> Path | None:
    """Empile les onglets Audit des fichiers COMPLÉTÉS (colonnes unifiées par nom)."""
    union: list[str] = []
    blocks: list[tuple[str, list[str], list[tuple]]] = []
    for f in files:
        path = completed.get(f.path)
        if not path:
            continue
        last_row = max((it.excel_row for it in items_by_file.get(f.path, [])), default=1)
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = get_audit_sheet(wb)
            rows = ws.iter_rows(min_row=1, max_row=last_row, values_only=True)
            header = list(next(rows, ()))
            names = [str(h).strip() if h is not None and str(h).strip() else f"col{i}"
                     for i, h in enumerate(header, 1)]
            for n in names:
                if n not in union:
                    union.append(n)
            data = [r for r in rows if any(v is not None and str(v).strip() for v in r)]
            blocks.append((f.name, names, data))
        finally:
            wb.close()
    if not blocks:
        return None

    wbo = openpyxl.Workbook()
    wso = wbo.active
    wso.title = "COMPLET"
    all_headers = union + ["Fichier source"]
    for j, h in enumerate(all_headers, 1):
        c = wso.cell(row=1, column=j, value=h)
        c.fill, c.font = _HDR_FILL, _HDR_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    pos = {h: j for j, h in enumerate(union, 1)}
    c_pres, c_lien = pos.get(COL_PRESENCE), pos.get(COL_LIEN)
    out_r = 1
    for fname, names, data in blocks:
        for row in data:
            out_r += 1
            for h, v in zip(names, row):
                if v is not None:
                    wso.cell(row=out_r, column=pos[h], value=v)
            if c_lien:
                lc = wso.cell(row=out_r, column=c_lien)
                if isinstance(lc.value, str) and lc.value.startswith("http"):
                    lc.hyperlink, lc.font = lc.value, _LINK_FONT
            if c_pres:
                pc = wso.cell(row=out_r, column=c_pres)
                try:
                    style = _STATUS_STYLE.get(SVStatus(pc.value))
                except ValueError:
                    style = None
                if style:
                    pc.fill, pc.font = style
            wso.cell(row=out_r, column=len(all_headers), value=fname)
    wso.freeze_panes = "A2"
    return safe_save(wbo, out_path)


def export_results(files: list[ImportedFile], items: list[AddressItem], settings: AppSettings,
                   progress: Callable[[float, str], None] | None = None) -> ExportReport:
    root = Path(settings.export_dir) if settings.export_dir else default_export_root()
    out_dir = root / f"{EXPORT_DIR_PREFIX} {datetime.now():%Y-%m-%d_%Hh%M}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = ExportReport(out_dir=str(out_dir))

    by_file: dict[str, list[AddressItem]] = {}
    for it in items:
        by_file.setdefault(it.source_path, []).append(it)

    completed: dict[str, Path] = {}
    used_names: set[str] = set()
    n = len(files) + (1 if len(files) > 1 and settings.export_consolide else 0)
    for i, f in enumerate(files):
        if progress:
            progress(i / max(n, 1), f"Export {f.name}…")
        name = f.name
        if name.lower() in used_names:  # deux fichiers homonymes de dossiers différents
            stem, ext = os.path.splitext(name)
            name = f"{stem} ({i + 1}){ext}"
        used_names.add(name.lower())
        try:
            saved = write_completed_workbook(f.path, by_file.get(f.path, []), out_dir / name,
                                             with_detail=settings.colonne_detail)
        except Exception as exc:  # un fichier en échec ne bloque pas les autres
            report.errors.append(f"{f.name} : {exc}")
            log.exception("Export de %s en échec", f.name)
            continue
        if saved:
            completed[f.path] = saved
            report.files.append(str(saved))
        else:
            report.errors.append(f"{f.name} : écriture impossible")

    if len(files) > 1 and settings.export_consolide and completed:
        if progress:
            progress((n - 1) / n, "Export du classeur consolidé…")
        try:
            saved = write_consolidated(files, completed, out_dir / CONSOLIDATED_NAME, by_file)
            if saved:
                report.files.append(str(saved))
        except Exception as exc:
            report.errors.append(f"Consolidé : {exc}")
            log.exception("Export consolidé en échec")
    if progress:
        progress(1.0, "Export terminé")
    return report
