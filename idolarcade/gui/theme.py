"""Colours and ttk styles (light and dark)."""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

PALETTES = {
    "light": {
        "bg": "#fbf7fa", "panel": "#ffffff", "side": "#2b2233", "side_fg": "#f3e9f1",
        "side_hover": "#3d3047", "side_active": "#e4007f", "fg": "#2b2233", "muted": "#7a6d80",
        "accent": "#e4007f", "accent_hover": "#c2006c", "accent_fg": "#ffffff",
        "border": "#e6dbe4", "field": "#ffffff", "select": "#f9d3e7", "ok": "#1e8e3e",
        "warn": "#c96a00", "error": "#c62828", "text_bg": "#ffffff",
    },
    "dark": {
        "bg": "#1d1a21", "panel": "#26222b", "side": "#141217", "side_fg": "#e9e1ee",
        "side_hover": "#2c2733", "side_active": "#e4007f", "fg": "#ece6f0", "muted": "#a598ab",
        "accent": "#ff3d9a", "accent_hover": "#e4007f", "accent_fg": "#ffffff",
        "border": "#3a3341", "field": "#2f2a35", "select": "#5a2847", "ok": "#5bd17a",
        "warn": "#ffb454", "error": "#ff6b6b", "text_bg": "#1a171e",
    },
}


class Theme:
    def __init__(self, root: tk.Tk, name: str = "dark"):
        self.root = root
        self.name = name if name in PALETTES else "dark"
        self.c = PALETTES[self.name]
        self.style = ttk.Style(root)
        base = tkfont.nametofont("TkDefaultFont")
        size = base.cget("size") or 10
        self.size = abs(size)
        family = base.cget("family")
        self.font = (family, self.size)
        self.bold = (family, self.size, "bold")
        self.small = (family, max(8, self.size - 1))
        self.h1 = (family, self.size + 9, "bold")
        self.h2 = (family, self.size + 3, "bold")
        self.play = (family, self.size + 8, "bold")
        self.mono = ("Courier New" if root.tk.call("tk", "windowingsystem") == "win32" else "monospace",
                     self.size)
        self.apply()

    def apply(self) -> None:
        c, s = self.c, self.style
        s.theme_use("clam")
        self.root.configure(bg=c["bg"])
        s.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["field"],
                    bordercolor=c["border"], lightcolor=c["bg"], darkcolor=c["bg"],
                    troughcolor=c["border"], focuscolor=c["accent"], selectbackground=c["select"],
                    selectforeground=c["fg"], insertcolor=c["fg"], font=self.font)
        s.configure("TFrame", background=c["bg"])
        s.configure("Panel.TFrame", background=c["panel"], relief="solid", borderwidth=1)
        s.configure("Side.TFrame", background=c["side"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("Panel.TLabel", background=c["panel"])
        s.configure("Muted.TLabel", foreground=c["muted"])
        s.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"])
        s.configure("H1.TLabel", font=self.h1, foreground=c["fg"])
        s.configure("H2.TLabel", font=self.h2, foreground=c["fg"])
        s.configure("PanelH2.TLabel", font=self.h2, background=c["panel"])
        s.configure("Ok.TLabel", foreground=c["ok"], background=c["panel"])
        s.configure("Warn.TLabel", foreground=c["warn"], background=c["panel"])
        s.configure("Error.TLabel", foreground=c["error"], background=c["panel"])
        s.configure("SideTitle.TLabel", background=c["side"], foreground=c["side_fg"], font=self.h2)
        s.configure("SideMuted.TLabel", background=c["side"], foreground=c["muted"], font=self.small)
        s.configure("TLabelframe", background=c["bg"], bordercolor=c["border"])
        s.configure("TLabelframe.Label", background=c["bg"], foreground=c["accent"], font=self.bold)
        s.configure("TButton", background=c["panel"], foreground=c["fg"], padding=(10, 5),
                    bordercolor=c["border"])
        s.map("TButton", background=[("active", c["select"]), ("disabled", c["bg"])],
              foreground=[("disabled", c["muted"])])
        s.configure("Accent.TButton", background=c["accent"], foreground=c["accent_fg"],
                    bordercolor=c["accent"], font=self.bold)
        s.map("Accent.TButton", background=[("active", c["accent_hover"]), ("disabled", c["border"])])
        s.configure("Play.TButton", background=c["accent"], foreground=c["accent_fg"],
                    bordercolor=c["accent"], font=self.play, padding=(40, 14))
        s.map("Play.TButton", background=[("active", c["accent_hover"]), ("disabled", c["border"])])
        s.configure("Nav.TButton", background=c["side"], foreground=c["side_fg"], anchor="w",
                    borderwidth=0, padding=(18, 10), font=self.font)
        s.map("Nav.TButton", background=[("active", c["side_hover"])])
        s.configure("NavActive.TButton", background=c["side_active"], foreground="#ffffff", anchor="w",
                    borderwidth=0, padding=(18, 10), font=self.bold)
        s.map("NavActive.TButton", background=[("active", c["side_active"])])
        s.configure("Link.TButton", background=c["bg"], foreground=c["accent"], borderwidth=0,
                    padding=(2, 0))
        s.map("Link.TButton", background=[("active", c["bg"])])
        s.configure("TCheckbutton", background=c["bg"], foreground=c["fg"])
        s.map("TCheckbutton", background=[("active", c["bg"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
        s.configure("TRadiobutton", background=c["bg"], foreground=c["fg"])
        s.map("TRadiobutton", background=[("active", c["bg"])],
              indicatorcolor=[("selected", c["accent"]), ("!selected", c["field"])])
        s.configure("TEntry", fieldbackground=c["field"], foreground=c["fg"])
        s.configure("TSpinbox", fieldbackground=c["field"], foreground=c["fg"], arrowcolor=c["fg"])
        s.configure("TCombobox", fieldbackground=c["field"], foreground=c["fg"], arrowcolor=c["fg"])
        s.map("TCombobox", fieldbackground=[("readonly", c["field"])],
              foreground=[("readonly", c["fg"])], selectbackground=[("readonly", c["field"])],
              selectforeground=[("readonly", c["fg"])])
        self.root.option_add("*TCombobox*Listbox.background", c["field"])
        self.root.option_add("*TCombobox*Listbox.foreground", c["fg"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        s.configure("Treeview", background=c["panel"], fieldbackground=c["panel"], foreground=c["fg"],
                    rowheight=int(self.size * 2.4), bordercolor=c["border"])
        s.map("Treeview", background=[("selected", c["accent"])], foreground=[("selected", "#ffffff")])
        s.configure("Treeview.Heading", background=c["bg"], foreground=c["muted"], font=self.bold,
                    bordercolor=c["border"])
        s.configure("TNotebook", background=c["bg"], bordercolor=c["border"])
        s.configure("TNotebook.Tab", background=c["bg"], foreground=c["muted"], padding=(14, 6))
        s.map("TNotebook.Tab", background=[("selected", c["panel"])],
              foreground=[("selected", c["accent"])])
        s.configure("Horizontal.TProgressbar", background=c["accent"], troughcolor=c["border"],
                    bordercolor=c["border"])
        s.configure("Status.TFrame", background=c["panel"])
        s.configure("Status.TLabel", background=c["panel"], foreground=c["muted"])
        s.configure("TScrollbar", background=c["bg"], troughcolor=c["bg"], arrowcolor=c["muted"],
                    bordercolor=c["bg"])

    def text_widget(self, widget: tk.Text) -> None:
        c = self.c
        widget.configure(bg=c["text_bg"], fg=c["fg"], insertbackground=c["fg"],
                         selectbackground=c["select"], relief="flat", highlightthickness=1,
                         highlightbackground=c["border"], highlightcolor=c["accent"], font=self.mono)
