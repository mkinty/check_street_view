"""Point d'entrée.

    python -m svcheck                         interface Tkinter
    python -m svcheck --cli f1.xlsx [f2.xlsx | dossier] [--out DOSSIER]
                                              traitement sans interface
"""

from __future__ import annotations

import argparse
import logging
import os
import queue
import sys

from svcheck.config.store import CONFIG_DIR, load_dotenv, load_settings


def _setup_logging(verbose: bool = False) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(CONFIG_DIR / "check_street_view.log", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def run_gui() -> int:
    import tkinter as tk

    from svcheck.controllers.app_controller import AppController
    from svcheck.ui.main_window import MainWindow

    root = tk.Tk()
    MainWindow(root, AppController(load_settings()))
    root.mainloop()
    return 0


def run_cli(paths: list[str], out_dir: str | None, workers: int | None) -> int:
    from svcheck.controllers.app_controller import AppController

    settings = load_settings()
    settings.auto_export = True
    if out_dir:
        settings.export_dir = out_dir
    if workers:
        settings.workers = workers
    ctrl = AppController(settings, queue.Queue())

    files = [p for p in paths if os.path.isfile(p)]
    folders = [p for p in paths if os.path.isdir(p)]

    def drain(until_idle: bool = True) -> None:
        """Affiche les évènements jusqu'à la fin de l'opération en cours."""
        while True:
            try:
                ev = ctrl.events.get(timeout=0.5)
            except queue.Empty:
                if not ctrl.busy:
                    return
                continue
            kind = ev[0]
            if kind == "log":
                print(ev[1], flush=True)
            elif kind == "item":
                item, st = ev[1], ev[2]
                print(f"  [{st.done}/{st.total}] {item.status.value:<11} {item.address[:60]:<60} "
                      f"{item.result.detail}", flush=True)
            elif kind == "busy" and ev[1] is False and until_idle and ctrl.events.empty():
                return

    for folder in folders:
        ctrl.import_folder(folder)
        drain()
    if files:
        ctrl.import_files(files)
        drain()
    if not ctrl.items:
        print("Aucune adresse importée.", file=sys.stderr)
        return 1
    if not ctrl.start(auto_export=True):
        drain()
        return 1
    drain()
    from svcheck.models.address import SVStatus

    return 0 if ctrl.counts()[SVStatus.PENDING] == 0 else 2  # 2 = adresses restées en attente


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="svcheck", description="Vérification de présence Street View")
    parser.add_argument("--cli", nargs="+", metavar="CHEMIN", help="fichiers Excel / dossiers à traiter sans interface")
    parser.add_argument("--out", help="dossier d'export (mode --cli)")
    parser.add_argument("--workers", type=int, help="nombre de workers (mode --cli)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    load_dotenv()
    _setup_logging(args.verbose)
    if args.cli:
        return run_cli(args.cli, args.out, args.workers)
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
