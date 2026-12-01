"""Fenêtre principale Tkinter.

L'interface ne fait AUCUN appel réseau ni lecture Excel elle-même : elle
délègue au contrôleur et consomme sa file d'évènements toutes les 100 ms
(Tkinter n'est pas thread-safe : seuls les évènements touchent aux widgets).
"""

from __future__ import annotations

import os
import queue
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from svcheck import __version__
from svcheck.config.store import save_settings
from svcheck.controllers.app_controller import AppController
from svcheck.models.address import AddressItem, SVStatus
from svcheck.services.batch import BatchStats
from svcheck.services.excel_writer import ExportReport
from svcheck.ui import theme
from svcheck.ui.settings_dialog import SettingsDialog

_FILTERS = ("Tous", "oui", "non", "indéterminé", "en attente")
_POLL_MS = 100
_MAX_EVENTS_PER_POLL = 500


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    m, s = divmod(int(seconds), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


class MainWindow:
    def __init__(self, root: tk.Tk, controller: AppController):
        self.root = root
        self.ctrl = controller
        self.events: queue.Queue = controller.events
        self._iid_by_key: dict[tuple[str, int], str] = {}
        self._item_by_iid: dict[str, AddressItem] = {}
        self._batch_total = 0
        self._last_export_dir: str | None = None

        root.title(f"Check Street View {__version__}")
        root.geometry("1280x800")
        root.minsize(1000, 640)
        theme.apply(root)

        self._build_header()
        self._build_toolbar()
        self._build_stats()
        self._build_body()
        self._build_footer()
        self._refresh_all()
        self._set_busy(False)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.after(_POLL_MS, self._poll)

    # ════════════════════════════════════ construction ═══════════════════════
    def _build_header(self):
        bar = tk.Frame(self.root, bg=theme.HEADER_BG, padx=18, pady=12)
        bar.pack(fill="x")
        tk.Label(bar, text="Check Street View", bg=theme.HEADER_BG, fg=theme.HEADER_FG,
                 font=theme.FONT_TITLE).pack(anchor="w")
        tk.Label(bar, text="Présence Street View (oui/non) + lien, pour les adresses des fichiers Excel d'audit",
                 bg=theme.HEADER_BG, fg=theme.HEADER_SUB, font=theme.FONT_SUB).pack(anchor="w")

    def _build_toolbar(self):
        tb = ttk.Frame(self.root, padding=(14, 10, 14, 4))
        tb.pack(fill="x")
        self.btn_import = ttk.Button(tb, text="Importer fichier(s)…", command=self._import_files)
        self.btn_import_dir = ttk.Button(tb, text="Importer un dossier…", command=self._import_folder)
        self.btn_clear = ttk.Button(tb, text="Vider", style="Danger.TButton", command=self._clear)
        self.btn_start = ttk.Button(tb, text="▶  Lancer la vérification", style="Accent.TButton",
                                    command=self._start)
        self.btn_stop = ttk.Button(tb, text="■  Arrêter", command=self.ctrl.stop)
        self.btn_export = ttk.Button(tb, text="Exporter", command=self._export)
        self.btn_open_dir = ttk.Button(tb, text="Ouvrir le dossier d'export", command=self._open_export_dir)
        self.btn_settings = ttk.Button(tb, text="⚙  Paramètres", command=self._open_settings)
        for w in (self.btn_import, self.btn_import_dir, self.btn_clear):
            w.pack(side="left", padx=(0, 6))
        ttk.Separator(tb, orient="vertical").pack(side="left", fill="y", padx=8)
        for w in (self.btn_start, self.btn_stop, self.btn_export, self.btn_open_dir):
            w.pack(side="left", padx=(0, 6))
        self.btn_settings.pack(side="right")

        opts = ttk.Frame(self.root, padding=(14, 0, 14, 6))
        opts.pack(fill="x")
        self.var_auto_export = tk.BooleanVar(value=self.ctrl.settings.auto_export)
        self.var_reprocess = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Exporter automatiquement à la fin", variable=self.var_auto_export,
                        command=self._on_auto_export_toggle).pack(side="left")
        ttk.Checkbutton(opts, text="Retraiter toutes les adresses (sinon : seulement non traitées)",
                        variable=self.var_reprocess).pack(side="left", padx=16)
        self.lbl_params = ttk.Label(opts, style="Muted.TLabel")
        self.lbl_params.pack(side="right")

    def _build_stats(self):
        row = ttk.Frame(self.root, padding=(14, 0, 14, 6))
        row.pack(fill="x")
        self.stat_labels: dict[str, tk.Label] = {}
        cards = [("total", "Adresses", theme.TEXT), ("oui", "Street View : oui", "#15803D"),
                 ("non", "Street View : non", "#B91C1C"), ("indéterminé", "Indéterminées", "#92400E"),
                 ("en attente", "En attente", "#64748B")]
        for key, label, color in cards:
            card = tk.Frame(row, bg=theme.SURFACE, highlightthickness=1,
                            highlightbackground=theme.BORDER, padx=14, pady=6)
            card.pack(side="left", padx=(0, 8), fill="x", expand=True)
            value = tk.Label(card, text="0", bg=theme.SURFACE, fg=color, font=theme.FONT_STAT)
            value.pack(anchor="w")
            tk.Label(card, text=label, bg=theme.SURFACE, fg=theme.TEXT2, font=theme.FONT_SUB).pack(anchor="w")
            self.stat_labels[key] = value

    def _build_body(self):
        paned = ttk.Panedwindow(self.root, orient="vertical")
        paned.pack(fill="both", expand=True, padx=14, pady=(0, 4))

        top = ttk.Panedwindow(paned, orient="horizontal")
        paned.add(top, weight=4)

        # ── fichiers importés ──
        ff = ttk.LabelFrame(top, text="Fichiers importés", padding=6)
        top.add(ff, weight=1)
        self.tree_files = ttk.Treeview(ff, columns=("n", "oui", "non"), show="tree headings",
                                       height=8, selectmode="browse")
        self.tree_files.heading("#0", text="Fichier")
        self.tree_files.heading("n", text="Adr.")
        self.tree_files.heading("oui", text="Oui")
        self.tree_files.heading("non", text="Non")
        self.tree_files.column("#0", width=200, stretch=True)
        for c in ("n", "oui", "non"):
            self.tree_files.column(c, width=48, anchor="center", stretch=False)
        self.tree_files.pack(fill="both", expand=True)
        self.tree_files.bind("<<TreeviewSelect>>", lambda _e: self._refresh_addresses())
        fb = ttk.Frame(ff)
        fb.pack(fill="x", pady=(6, 0))
        ttk.Button(fb, text="Tous les fichiers", command=self._show_all_files).pack(side="left")
        self.btn_remove_file = ttk.Button(fb, text="Retirer", command=self._remove_file)
        self.btn_remove_file.pack(side="right")

        # ── adresses ──
        af = ttk.LabelFrame(top, text="Adresses", padding=6)
        top.add(af, weight=4)
        flt = ttk.Frame(af)
        flt.pack(fill="x", pady=(0, 6))
        ttk.Label(flt, text="Statut :").pack(side="left")
        self.var_filter = tk.StringVar(value=_FILTERS[0])
        cb = ttk.Combobox(flt, textvariable=self.var_filter, values=_FILTERS, state="readonly", width=14)
        cb.pack(side="left", padx=(4, 12))
        cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_addresses())
        ttk.Label(flt, text="Recherche :").pack(side="left")
        self.var_search = tk.StringVar()
        ent = ttk.Entry(flt, textvariable=self.var_search, width=30)
        ent.pack(side="left", padx=4)
        self.var_search.trace_add("write", lambda *_a: self._refresh_addresses())
        ttk.Label(flt, text="Double-clic : ouvrir le lien Street View", style="Muted.TLabel").pack(side="right")

        cols = ("fichier", "ligne", "adresse", "gps", "sv", "detail")
        tf = ttk.Frame(af)
        tf.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="extended")
        heads = {"fichier": ("Fichier", 150), "ligne": ("Ligne", 55), "adresse": ("Adresse", 330),
                 "gps": ("Position", 110), "sv": ("Street View", 95), "detail": ("Détail", 360)}
        for c, (title, width) in heads.items():
            self.tree.heading(c, text=title)
            self.tree.column(c, width=width, anchor="center" if c in ("ligne", "sv") else "w",
                             stretch=c in ("adresse", "detail"))
        vsb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        for status, (bg, fg) in theme.STATUS_COLORS.items():
            self.tree.tag_configure(status, background=bg, foreground=fg)
        self.tree.bind("<Double-1>", self._open_link)
        self.tree.bind("<Button-3>", self._context_menu)
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Ouvrir le lien Street View", command=lambda: self._open_link(None))
        self.menu.add_command(label="Copier le lien", command=self._copy_link)
        self.menu.add_command(label="Copier l'adresse", command=self._copy_address)

        # ── journal ──
        lf = ttk.LabelFrame(paned, text="Journal", padding=6)
        paned.add(lf, weight=1)
        self.txt_log = tk.Text(lf, height=7, font=theme.FONT_MONO, bg=theme.SURFACE, fg=theme.TEXT2,
                               relief="flat", wrap="word", state="disabled")
        lsb = ttk.Scrollbar(lf, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=lsb.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

    def _build_footer(self):
        foot = ttk.Frame(self.root, padding=(14, 2, 14, 10))
        foot.pack(fill="x")
        self.progress = ttk.Progressbar(foot, mode="determinate", maximum=1.0)
        self.progress.pack(fill="x")
        self.lbl_status = ttk.Label(foot, text="Prêt.", style="Muted.TLabel")
        self.lbl_status.pack(anchor="w", pady=(4, 0))

    # ════════════════════════════════════ actions ════════════════════════════
    def _import_files(self):
        init = self.ctrl.settings.last_import_dir or os.path.expanduser("~")
        paths = filedialog.askopenfilenames(parent=self.root, title="Importer des fichiers Excel",
                                            initialdir=init,
                                            filetypes=[("Classeurs Excel", "*.xlsx *.xlsm"), ("Tous", "*.*")])
        if paths:
            self._remember_dir(os.path.dirname(paths[0]))
            self.ctrl.import_files(list(paths))

    def _import_folder(self):
        init = self.ctrl.settings.last_import_dir or os.path.expanduser("~")
        folder = filedialog.askdirectory(parent=self.root, title="Importer tous les Excel d'un dossier",
                                         initialdir=init)
        if folder:
            self._remember_dir(folder)
            self.ctrl.import_folder(folder)

    def _remember_dir(self, folder: str):
        self.ctrl.settings.last_import_dir = folder
        save_settings(self.ctrl.settings)

    def _clear(self):
        if self.ctrl.items and messagebox.askyesno("Vider", "Retirer tous les fichiers importés ?",
                                                   parent=self.root):
            self.ctrl.clear()

    def _remove_file(self):
        sel = self.tree_files.selection()
        if sel:
            self.ctrl.remove_file(sel[0])

    def _show_all_files(self):
        self.tree_files.selection_remove(self.tree_files.selection())
        self._refresh_addresses()

    def _start(self):
        if not self.ctrl.items:
            messagebox.showinfo("Lancer", "Importez d'abord un ou plusieurs fichiers Excel.", parent=self.root)
            return
        self.ctrl.start(reprocess_all=self.var_reprocess.get(), auto_export=self.var_auto_export.get())

    def _export(self):
        pending = self.ctrl.counts()[SVStatus.PENDING]
        if pending and not messagebox.askyesno(
                "Exporter", f"{pending} adresse(s) ne sont pas encore traitées : leurs cellules "
                            f"resteront vides. Exporter quand même ?", parent=self.root):
            return
        self.ctrl.export()

    def _open_export_dir(self):
        target = self._last_export_dir or self.ctrl.settings.export_dir
        if target and os.path.isdir(target):
            os.startfile(target)  # Windows
        else:
            messagebox.showinfo("Export", "Aucun export réalisé pendant cette session.", parent=self.root)

    def _open_settings(self):
        dlg = SettingsDialog(self.root, self.ctrl.settings)
        self.root.wait_window(dlg)
        if dlg.saved:
            save_settings(self.ctrl.settings)
            self.var_auto_export.set(self.ctrl.settings.auto_export)
            self._refresh_params()
            self._log("Paramètres enregistrés.")

    def _on_auto_export_toggle(self):
        self.ctrl.settings.auto_export = self.var_auto_export.get()
        save_settings(self.ctrl.settings)

    def _selected_item(self) -> AddressItem | None:
        sel = self.tree.selection() or ((self.tree.focus(),) if self.tree.focus() else ())
        return self._item_by_iid.get(sel[0]) if sel else None

    def _open_link(self, _event):
        item = self._selected_item()
        if item and item.result.link:
            webbrowser.open(item.result.link)

    def _copy_link(self):
        item = self._selected_item()
        if item and item.result.link:
            self.root.clipboard_clear()
            self.root.clipboard_append(item.result.link)

    def _copy_address(self):
        item = self._selected_item()
        if item:
            self.root.clipboard_clear()
            self.root.clipboard_append(item.address)

    def _context_menu(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self.tree.selection_set(iid)
            self.menu.tk_popup(event.x_root, event.y_root)

    def _on_close(self):
        if self.ctrl.busy and not messagebox.askyesno(
                "Quitter", "Un traitement est en cours. Quitter quand même ?", parent=self.root):
            return
        self.ctrl.stop()
        save_settings(self.ctrl.settings)
        self.root.destroy()

    # ════════════════════════════════════ affichage ══════════════════════════
    def _row_values(self, it: AddressItem) -> tuple:
        if it.target_lat is not None:
            gps = it.gps_source.value
        else:
            gps = "géocodage"
        return (it.source_file, it.excel_row, it.address, gps, it.status.value, it.result.detail)

    def _visible(self, it: AddressItem, file_filter: str | None, status: str, needle: str) -> bool:
        if file_filter and it.source_path != file_filter:
            return False
        if status != "Tous" and it.status.value != status:
            return False
        return not needle or needle in it.address.lower()

    def _refresh_addresses(self):
        self.tree.delete(*self.tree.get_children())
        self._iid_by_key.clear()
        self._item_by_iid.clear()
        sel = self.tree_files.selection()
        file_filter = sel[0] if sel else None
        status = self.var_filter.get()
        needle = self.var_search.get().strip().lower()
        for idx, it in enumerate(self.ctrl.items):
            if not self._visible(it, file_filter, status, needle):
                continue
            iid = str(idx)
            self.tree.insert("", "end", iid=iid, values=self._row_values(it), tags=(it.status.value,))
            self._iid_by_key[it.key] = iid
            self._item_by_iid[iid] = it

    def _refresh_files(self):
        sel = self.tree_files.selection()
        self.tree_files.delete(*self.tree_files.get_children())
        per_file: dict[str, list[int]] = {}
        for it in self.ctrl.items:
            c = per_file.setdefault(it.source_path, [0, 0, 0])
            c[0] += 1
            c[1] += it.status == SVStatus.OUI
            c[2] += it.status == SVStatus.NON
        for f in self.ctrl.files:
            n, oui, non = per_file.get(f.path, [0, 0, 0])
            self.tree_files.insert("", "end", iid=f.path, text=f.name, values=(n, oui, non))
        keep = [s for s in sel if self.tree_files.exists(s)]
        if keep:
            self.tree_files.selection_set(keep)

    def _refresh_stats(self):
        counts = self.ctrl.counts()
        self.stat_labels["total"].configure(text=str(len(self.ctrl.items)))
        for status in SVStatus:
            self.stat_labels[status.value].configure(text=str(counts[status]))

    def _refresh_params(self):
        s = self.ctrl.settings
        self.lbl_params.configure(
            text=f"Rayons {'/'.join(map(str, s.rayons_recherche))} m · max {s.max_camera_distance} m · "
                 f"secours {'/'.join(map(str, s.decalages_secours)) + ' m' if s.secours_enabled else 'off'} · "
                 f"{s.workers} workers")

    def _refresh_all(self):
        self._refresh_files()
        self._refresh_addresses()
        self._refresh_stats()
        self._refresh_params()

    def _update_item_row(self, it: AddressItem):
        iid = self._iid_by_key.get(it.key)
        if iid and self.tree.exists(iid):
            self.tree.item(iid, values=self._row_values(it), tags=(it.status.value,))

    def _set_busy(self, busy: bool):
        idle = "disabled" if busy else "!disabled"
        for w in (self.btn_import, self.btn_import_dir, self.btn_clear, self.btn_start, self.btn_export,
                  self.btn_settings, self.btn_remove_file):
            w.state([idle])
        self.btn_stop.state(["!disabled" if busy else "disabled"])
        self.root.configure(cursor="watch" if busy else "")

    def _log(self, msg: str):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", msg + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    # ════════════════════════════════════ évènements ═════════════════════════
    def _poll(self):
        item_updated = False
        try:
            for _ in range(_MAX_EVENTS_PER_POLL):
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "item":
                    self._on_item(event[1], event[2])
                    item_updated = True
                else:
                    self._handle(kind, event[1:])
        except queue.Empty:
            pass
        if item_updated:
            self._refresh_stats()
            self._refresh_files()
        self.root.after(_POLL_MS, self._poll)

    def _on_item(self, it: AddressItem, stats: BatchStats):
        self._update_item_row(it)
        if self._batch_total:
            self.progress.configure(value=stats.done / self._batch_total)
            self.lbl_status.configure(
                text=f"{stats.done}/{self._batch_total} traitées · {stats.oui} oui · {stats.non} non · "
                     f"{stats.indetermine} indéterminée(s) · écoulé {_fmt_duration(stats.elapsed)} · "
                     f"restant ≈ {_fmt_duration(stats.eta_s())}")

    def _handle(self, kind: str, args: tuple):
        if kind == "log":
            self._log(args[0])
        elif kind == "busy":
            self._set_busy(args[0])
        elif kind == "files_changed":
            self._refresh_all()
        elif kind == "batch_started":
            self._batch_total = args[0]
            self.progress.configure(value=0)
            self.lbl_status.configure(text=f"Traitement de {args[0]} adresse(s)…")
        elif kind == "batch_finished":
            stats: BatchStats = args[0]
            self._refresh_all()
            self.progress.configure(value=1.0 if not stats.stopped else self.progress["value"])
            self.lbl_status.configure(
                text=f"{'Interrompu' if stats.stopped else 'Terminé'} : {stats.oui} oui · {stats.non} non · "
                     f"{stats.indetermine} indéterminée(s) en {_fmt_duration(stats.elapsed)}")
            if stats.fatal_error:
                messagebox.showerror("Traitement arrêté", stats.fatal_error, parent=self.root)
        elif kind == "export_progress":
            self.progress.configure(value=args[0])
            self.lbl_status.configure(text=args[1])
        elif kind == "export_finished":
            report: ExportReport = args[0]
            self._last_export_dir = report.out_dir
            if report.files:
                msg = (f"{len(report.files)} fichier(s) exporté(s) dans :\n{report.out_dir}"
                       + (f"\n\nErreurs :\n" + "\n".join(report.errors) if report.errors else ""))
                if messagebox.askyesno("Export terminé", msg + "\n\nOuvrir le dossier ?", parent=self.root):
                    os.startfile(report.out_dir)
            else:
                messagebox.showerror("Export", "Aucun fichier exporté.\n" + "\n".join(report.errors),
                                     parent=self.root)
