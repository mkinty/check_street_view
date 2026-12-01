"""Boîte de dialogue « Paramètres »."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from svcheck.config.settings import AppSettings
from svcheck.config.store import effective_api_key


def _parse_int_list(text: str) -> list[int]:
    parts = [p for p in text.replace(";", ",").replace(" ", ",").split(",") if p.strip()]
    return [int(p) for p in parts]


class SettingsDialog(tk.Toplevel):
    """Modifie `settings` en place si l'utilisateur valide ; self.saved = True."""

    def __init__(self, master, settings: AppSettings):
        super().__init__(master)
        self.title("Paramètres")
        self.transient(master)
        self.resizable(False, False)
        self.settings = settings
        self.saved = False
        self._vars: dict[str, tk.Variable] = {}

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)

        g = self._section(body, "Accès Google", 0)
        self._entry(g, 0, "Clé API Google", "api_key", show="•", width=46)
        env_note = ("vide = clé lue dans .env / variables d'environnement"
                    + (" (trouvée)" if effective_api_key(AppSettings()) else " (aucune trouvée)"))
        ttk.Label(g, text=env_note, style="Muted.TLabel").grid(row=1, column=1, sticky="w")
        self._entry(g, 2, "Secret de signature (optionnel)", "signing_secret", show="•", width=46)

        r = self._section(body, "Recherche Street View", 1)
        self._entry(r, 0, "Rayons de recherche (m)", "rayons_recherche",
                    value=", ".join(map(str, settings.rayons_recherche)))
        ttk.Label(r, text="essayés successivement jusqu'à trouver un panorama",
                  style="Muted.TLabel").grid(row=0, column=2, sticky="w", padx=6)
        self._entry(r, 1, "Tentatives par rayon (throttling)", "tentatives_par_rayon")
        self._entry(r, 2, "Distance max caméra ↔ adresse (m)", "max_camera_distance")
        ttk.Label(r, text="au-delà : vue jugée trop éloignée → « non »",
                  style="Muted.TLabel").grid(row=2, column=2, sticky="w", padx=6)
        self._check(r, 3, "Positions de secours si aucune vue au point exact", "secours_enabled")
        self._entry(r, 4, "Décalages de secours (m)", "decalages_secours",
                    value=", ".join(map(str, settings.decalages_secours)))
        ttk.Label(r, text="testés dans les 4 directions (N, E, S, O)",
                  style="Muted.TLabel").grid(row=4, column=2, sticky="w", padx=6)
        self._check(r, 5, "Dernier recours sans le filtre « extérieur » (vues contribuées)",
                    "fallback_sans_filtre_exterieur")
        self._check(r, 6, "Géocodage BAN prioritaire (adresses sans coordonnées)", "ban_geocoding_enabled")

        p = self._section(body, "Débit et parallélisme", 2)
        self._entry(p, 0, "Workers (threads)", "workers")
        self._entry(p, 1, "Requêtes Street View / s", "sv_qps")
        self._entry(p, 2, "Requêtes géocodage / s", "geo_qps")
        self._entry(p, 3, "Pause après throttling (s)", "penalite_throttling_s")
        self._check(p, 4, "Second passage automatique sur les échecs transitoires", "second_passage")

        e = self._section(body, "Export", 3)
        self._entry(e, 0, "Dossier d'export", "export_dir", width=46)
        ttk.Button(e, text="Parcourir…", command=self._browse).grid(row=0, column=2, padx=6)
        ttk.Label(e, text="vide = Bureau ; un sous-dossier horodaté est créé à chaque export",
                  style="Muted.TLabel").grid(row=1, column=1, columnspan=2, sticky="w")
        self._check(e, 2, "Exporter automatiquement à la fin du traitement", "auto_export")
        self._check(e, 3, "Classeur consolidé si plusieurs fichiers", "export_consolide")
        self._check(e, 4, "Ajouter une colonne « Détail Street View » (distance, date, raison)",
                    "colonne_detail")

        btns = ttk.Frame(body)
        btns.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        ttk.Button(btns, text="Valeurs par défaut", command=self._defaults).pack(side="left")
        ttk.Button(btns, text="Enregistrer", style="Accent.TButton", command=self._save).pack(side="right")
        ttk.Button(btns, text="Annuler", command=self.destroy).pack(side="right", padx=6)

        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        y = master.winfo_rooty() + 40
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.grab_set()
        self.focus_set()

    # ── construction ───────────────────────────────────────────────────────
    @staticmethod
    def _section(parent, title: str, row: int) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=title, padding=(10, 6))
        frame.grid(row=row, column=0, sticky="ew", pady=4)
        return frame

    def _entry(self, parent, row: int, label: str, key: str, value=None, show=None, width=12):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2, padx=(0, 8))
        var = tk.StringVar(value=str(getattr(self.settings, key) if value is None else value))
        ttk.Entry(parent, textvariable=var, width=width, show=show or "").grid(
            row=row, column=1, sticky="w", pady=2)
        self._vars[key] = var

    def _check(self, parent, row: int, label: str, key: str):
        var = tk.BooleanVar(value=bool(getattr(self.settings, key)))
        ttk.Checkbutton(parent, text=label, variable=var).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=2)
        self._vars[key] = var

    def _browse(self):
        folder = filedialog.askdirectory(parent=self, title="Dossier d'export")
        if folder:
            self._vars["export_dir"].set(folder)

    def _defaults(self):
        d = AppSettings()
        for key, var in self._vars.items():
            if key in ("api_key", "signing_secret", "export_dir"):
                continue
            val = getattr(d, key)
            var.set(", ".join(map(str, val)) if isinstance(val, list) else val)

    # ── validation ─────────────────────────────────────────────────────────
    def _save(self):
        new = AppSettings.from_dict(self.settings.to_dict())
        try:
            for key, var in self._vars.items():
                current = getattr(new, key)
                raw = var.get()
                if isinstance(current, bool):
                    setattr(new, key, bool(raw))
                elif isinstance(current, list):
                    values = _parse_int_list(raw)
                    if key == "rayons_recherche" and not values:
                        raise ValueError("au moins un rayon de recherche est requis")
                    setattr(new, key, values)
                elif isinstance(current, int):
                    setattr(new, key, int(str(raw).strip()))
                elif isinstance(current, float):
                    setattr(new, key, float(str(raw).strip().replace(",", ".")))
                else:
                    setattr(new, key, str(raw).strip())
        except ValueError as exc:
            messagebox.showerror("Paramètres", f"Valeur invalide : {exc}", parent=self)
            return
        new.normalize()
        for key, val in new.to_dict().items():
            setattr(self.settings, key, val)
        self.saved = True
        self.destroy()
