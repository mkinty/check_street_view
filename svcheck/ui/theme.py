"""Toutes les couleurs et polices de l'interface."""

from __future__ import annotations

from tkinter import ttk

BG = "#F8FAFC"
SURFACE = "#FFFFFF"
HEADER_BG = "#0F172A"
HEADER_FG = "#F8FAFC"
HEADER_SUB = "#94A3B8"
TEXT = "#0F172A"
TEXT2 = "#475569"
BORDER = "#E2E8F0"
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"

STATUS_COLORS = {
    # statut : (fond de ligne, texte)
    "oui": ("#DCFCE7", "#15803D"),
    "non": ("#FEE2E2", "#B91C1C"),
    "indéterminé": ("#FEF3C7", "#92400E"),
    "en attente": ("#FFFFFF", "#64748B"),
}

FONT = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI", 16, "bold")
FONT_SUB = ("Segoe UI", 9)
FONT_STAT = ("Segoe UI", 18, "bold")
FONT_MONO = ("Consolas", 9)


def apply(root) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    root.configure(bg=BG)
    style.configure(".", background=BG, foreground=TEXT, font=FONT)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=SURFACE, relief="solid", borderwidth=1)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Card.TLabel", background=SURFACE, foreground=TEXT2, font=FONT_SUB)
    style.configure("Muted.TLabel", background=BG, foreground=TEXT2, font=FONT_SUB)
    style.configure("TLabelframe", background=BG, bordercolor=BORDER)
    style.configure("TLabelframe.Label", background=BG, foreground=TEXT, font=FONT_BOLD)
    style.configure("TCheckbutton", background=BG)
    style.configure("TButton", padding=(10, 5), background=SURFACE, bordercolor=BORDER)
    style.map("TButton", background=[("active", "#EEF2FF"), ("disabled", BG)])
    style.configure("Accent.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT,
                    font=FONT_BOLD)
    style.map("Accent.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#A5B4FC")],
              foreground=[("disabled", "#EEF2FF")])
    style.configure("Danger.TButton", foreground="#B91C1C")
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, rowheight=24,
                    bordercolor=BORDER)
    style.configure("Treeview.Heading", background="#F1F5F9", foreground=TEXT, font=FONT_BOLD,
                    relief="flat")
    style.map("Treeview", background=[("selected", "#C7D2FE")], foreground=[("selected", TEXT)])
    style.configure("Horizontal.TProgressbar", troughcolor=BORDER, background=ACCENT,
                    bordercolor=BORDER, lightcolor=ACCENT, darkcolor=ACCENT)
    return style
