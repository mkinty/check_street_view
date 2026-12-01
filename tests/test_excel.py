import openpyxl
import pytest

from svcheck.config.settings import COL_LIEN, COL_PRESENCE, AppSettings
from svcheck.models.address import GpsSource, SVResult, SVStatus
from svcheck.models.exceptions import ExcelFormatError
from svcheck.services.excel_reader import find_excel_files, read_excel
from svcheck.services.excel_writer import export_results

HEADERS = ["ID imm", "Adresse", "Lien Street View", "X BAN", "Y BAN", "X ID immeuble", "Y ID immeuble"]


def make_source(path, with_lien=True, extra_sheet=True):
    wb = openpyxl.Workbook()
    if extra_sheet:
        wb.active.title = "BAN"
        ws = wb.create_sheet(" audit ")
    else:
        ws = wb.active
    headers = HEADERS if with_lien else [h for h in HEADERS if h != "Lien Street View"]
    ws.append(headers)
    rows = [
        ["A", "2 QUARTIER DAMAS 58270 ANLEZY", "ancien lien", "734446,73", "6651173,49", "734447", "6651177"],
        ["B", "5 RUE DU BOURG 58270 ANLEZY", None, None, None, "738418", "6651015"],
        ["C", None, None, None, None, None, None],          # ligne sans adresse
        ["D", "1 LIEU DIT X 58270 ANLEZY", "vieux", None, None, None, None],
    ]
    for r in rows:
        ws.append(r if with_lien else [v for h, v in zip(HEADERS, r) if h != "Lien Street View"])
    ws["A10"] = "=1+1"  # une formule doit survivre à l'export
    wb.save(path)
    return path


def test_lecture_onglet_audit_et_coordonnees(tmp_path):
    src = make_source(tmp_path / "lot.xlsx")
    info, items = read_excel(src)
    assert info.sheet_name == " audit "
    assert [it.excel_row for it in items] == [2, 3, 5]
    assert items[0].gps_source == GpsSource.X_BAN and 46.9 < items[0].target_lat < 47
    assert items[1].gps_source == GpsSource.X_ID_IMMEUBLE
    assert items[2].gps_source == GpsSource.ADRESSE and items[2].target_lat is None


def test_colonne_adresse_obligatoire(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(["Nom", "Ville"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ExcelFormatError):
        read_excel(tmp_path / "x.xlsx")


def _results(items):
    items[0].result = SVResult(SVStatus.OUI, link="https://www.google.com/maps/@?api=1&map_action=pano&pano=Z")
    items[1].result = SVResult(SVStatus.NON, detail="aucun panorama")
    items[2].result = SVResult(SVStatus.INDETERMINE, detail="throttling")


def test_export_complete_colonne_existante(tmp_path):
    src = make_source(tmp_path / "lot.xlsx")
    info, items = read_excel(src)
    _results(items)
    report = export_results([info], items, AppSettings(export_dir=str(tmp_path / "out")))
    assert not report.errors and len(report.files) == 1
    wb = openpyxl.load_workbook(report.files[0])
    ws = wb[" audit "]
    hdr = [c.value for c in ws[1]]
    c_lien = hdr.index(COL_LIEN) + 1
    c_pres = hdr.index(COL_PRESENCE) + 1
    assert c_lien == 3                      # colonne existante réutilisée
    assert c_pres == len(HEADERS) + 1       # nouvelle colonne en fin de tableau
    assert ws.cell(2, c_pres).value == "oui"
    assert ws.cell(2, c_lien).hyperlink.target.startswith("https://www.google.com/maps")
    assert ws.cell(3, c_pres).value == "non" and ws.cell(3, c_lien).value is None
    assert ws.cell(5, c_pres).value == "indéterminé" and ws.cell(5, c_lien).value is None
    assert ws.cell(4, c_pres).value is None  # ligne sans adresse intacte
    assert ws["A10"].value == "=1+1"
    assert wb.sheetnames == ["BAN", " audit "]


def test_export_cree_colonne_lien_si_absente_et_consolide(tmp_path):
    a = make_source(tmp_path / "a.xlsx", with_lien=False, extra_sheet=False)
    sub = tmp_path / "sous"
    sub.mkdir()
    b = make_source(sub / "b.xlsx")
    files, all_items = [], []
    for p in find_excel_files(tmp_path):
        info, items = read_excel(p)
        _results(items)
        files.append(info)
        all_items += items
    assert len(files) == 2
    report = export_results(files, all_items, AppSettings(export_dir=str(tmp_path / "out"),
                                                          colonne_detail=True))
    assert len(report.files) == 3 and not report.errors
    wa = openpyxl.load_workbook(report.files[0]).active
    hdr = [c.value for c in wa[1]]
    assert hdr[-3:] == [COL_PRESENCE, COL_LIEN, "Détail Street View"]
    assert wa.cell(3, len(hdr)).value == "aucun panorama"
    cons = openpyxl.load_workbook(report.files[2])["COMPLET"]
    chdr = [c.value for c in cons[1]]
    assert chdr[-1] == "Fichier source"
    assert cons.max_row == 1 + 2 * 4         # 4 lignes non vides par fichier
    # Ré-importer le dossier parent ignore le dossier d'export.
    assert len(find_excel_files(tmp_path)) == 2
