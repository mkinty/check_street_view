"""Orchestration import → traitement → export, indépendante de Tkinter.

Le contrôleur exécute les opérations longues dans des threads et publie des
évènements dans une file (queue.Queue). L'interface (ou la ligne de
commande) consomme ces évènements : aucun widget n'est touché hors du thread
principal.

Évènements publiés (tuple dont le 1er élément est le type) :
    ("log", message)
    ("files_changed",)                 liste des fichiers/adresses modifiée
    ("item", AddressItem, BatchStats)  une adresse vient d'être traitée
    ("batch_started", total)
    ("batch_finished", BatchStats)
    ("export_progress", fraction, texte)
    ("export_finished", ExportReport)
    ("busy", bool)
"""

from __future__ import annotations

import logging
import os
import queue
import threading

from svcheck.config.settings import AppSettings
from svcheck.config.store import effective_api_key, effective_signing_secret
from svcheck.models.address import AddressItem, ImportedFile, SVResult, SVStatus
from svcheck.models.exceptions import ExcelFormatError
from svcheck.services.batch import BatchRunner, BatchStats
from svcheck.services.excel_reader import find_excel_files, read_excel
from svcheck.services.excel_writer import ExportReport, export_results
from svcheck.services.google_api import GoogleMapsClient
from svcheck.services.streetview import StreetViewChecker

log = logging.getLogger(__name__)


class AppController:
    def __init__(self, settings: AppSettings, events: queue.Queue | None = None):
        self.settings = settings
        self.events: queue.Queue = events or queue.Queue()
        self.files: list[ImportedFile] = []
        self.items: list[AddressItem] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ── état ───────────────────────────────────────────────────────────────
    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def counts(self) -> dict[SVStatus, int]:
        out = {s: 0 for s in SVStatus}
        for it in self.items:
            out[it.status] += 1
        return out

    def _emit(self, *event) -> None:
        self.events.put(event)

    def _log(self, msg: str) -> None:
        log.info(msg)
        self._emit("log", msg)

    def _run_bg(self, target, *args) -> bool:
        if self.busy:
            self._log("Une opération est déjà en cours.")
            return False
        self._stop.clear()

        def wrapper():
            self._emit("busy", True)
            try:
                target(*args)
            except Exception as exc:
                log.exception("Opération en échec")
                self._log(f"ERREUR : {exc}")
            finally:
                self._emit("busy", False)

        self._thread = threading.Thread(target=wrapper, daemon=True)
        self._thread.start()
        return True

    # ── import ─────────────────────────────────────────────────────────────
    def import_files(self, paths: list[str], replace: bool = False) -> bool:
        return self._run_bg(self._import_files, list(paths), replace)

    def import_folder(self, folder: str, replace: bool = False) -> bool:
        def job():
            paths = find_excel_files(folder)
            self._log(f"{len(paths)} fichier(s) Excel trouvé(s) dans {folder}")
            self._import_files(paths, replace)
        return self._run_bg(job)

    def _import_files(self, paths: list[str], replace: bool) -> None:
        if replace:
            with self._lock:
                self.files.clear()
                self.items.clear()
        for path in paths:
            try:
                info, items = read_excel(path)
            except ExcelFormatError as exc:
                self._log(f"Import ignoré — {exc}")
                continue
            with self._lock:
                # Ré-importer un fichier déjà présent le remplace (pas de doublons).
                norm = os.path.normcase(os.path.abspath(path))
                self.files = [f for f in self.files if os.path.normcase(os.path.abspath(f.path)) != norm]
                self.items = [i for i in self.items if os.path.normcase(os.path.abspath(i.source_path)) != norm]
                self.files.append(info)
                self.items.extend(items)
            n_coords = sum(1 for it in items if it.target_lat is not None)
            self._log(f"Importé : {info.name} (onglet « {info.sheet_name} ») — {len(items)} adresse(s), "
                      f"{n_coords} avec coordonnées, {len(items) - n_coords} à géocoder")
        self._emit("files_changed")

    def clear(self) -> None:
        if self.busy:
            return
        with self._lock:
            self.files.clear()
            self.items.clear()
        self._emit("files_changed")

    def remove_file(self, path: str) -> None:
        if self.busy:
            return
        with self._lock:
            self.files = [f for f in self.files if f.path != path]
            self.items = [i for i in self.items if i.source_path != path]
        self._emit("files_changed")

    # ── traitement ─────────────────────────────────────────────────────────
    def build_checker(self) -> StreetViewChecker:
        s = self.settings
        client = GoogleMapsClient(effective_api_key(s), effective_signing_secret(s),
                                  sv_qps=s.sv_qps, geo_qps=s.geo_qps, penalty_s=s.penalite_throttling_s)
        return StreetViewChecker(client, s)

    def start(self, reprocess_all: bool = False, auto_export: bool | None = None) -> bool:
        if not self.items:
            self._log("Aucune adresse importée.")
            return False
        if not effective_api_key(self.settings):
            self._log("Clé API Google manquante : renseignez-la dans Paramètres (ou dans .env).")
            return False
        if reprocess_all:
            targets = list(self.items)
        else:
            targets = [it for it in self.items if it.status in (SVStatus.PENDING, SVStatus.INDETERMINE)]
        if not targets:
            self._log("Toutes les adresses sont déjà traitées (cochez « Retraiter tout » pour relancer).")
            return False
        do_export = self.settings.auto_export if auto_export is None else auto_export
        return self._run_bg(self._run_batch, targets, do_export)

    def _run_batch(self, targets: list[AddressItem], do_export: bool) -> None:
        for it in targets:
            it.result = SVResult(SVStatus.PENDING)
        self._emit("files_changed")
        self._emit("batch_started", len(targets))
        s = self.settings
        self._log(f"Traitement de {len(targets)} adresse(s) — rayons {'/'.join(map(str, s.rayons_recherche))} m, "
                  f"distance max {s.max_camera_distance} m, {s.workers} workers")
        runner = BatchRunner(self.build_checker(), workers=s.workers, second_pass=s.second_passage,
                             on_item=lambda item, st: self._emit("item", item, st), on_log=self._log)
        stats: BatchStats = runner.run(targets, self._stop)
        mins, secs = divmod(int(stats.elapsed), 60)
        self._log(f"Traitement {'interrompu' if stats.stopped else 'terminé'} en {mins} min {secs:02d} s : "
                  f"{stats.oui} oui · {stats.non} non · {stats.indetermine} indéterminé(s)")
        self._emit("batch_finished", stats)
        if do_export and not stats.stopped and not stats.fatal_error:
            self._export()

    def stop(self) -> None:
        if self.busy:
            self._stop.set()
            self._log("Arrêt demandé… (les requêtes en cours se terminent)")

    # ── export ─────────────────────────────────────────────────────────────
    def export(self) -> bool:
        if not self.files:
            self._log("Rien à exporter : aucun fichier importé.")
            return False
        return self._run_bg(self._export)

    def _export(self) -> ExportReport:
        self._log("Export des fichiers complétés…")
        report = export_results(self.files, self.items, self.settings,
                                progress=lambda f, t: self._emit("export_progress", f, t))
        for path in report.files:
            self._log(f"Exporté : {path}")
        for err in report.errors:
            self._log(f"Export en échec — {err}")
        self._emit("export_finished", report)
        return report
