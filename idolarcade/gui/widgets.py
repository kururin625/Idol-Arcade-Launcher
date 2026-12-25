"""Reusable Tk widgets."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional


class ScrollFrame(ttk.Frame):
    """A vertically scrollable frame; put children in ``.body``.

    The mouse wheel scrolls the frame under the pointer, wherever the pointer
    is over it (labels, boxes, buttons...). Drop-down lists and number boxes
    don't change their value on the wheel, so scrolling past them is safe;
    text boxes still scroll themselves.
    """

    STEP = 24          # pixels per scroll unit
    UNITS = 3          # units per wheel notch
    _installed = set()

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        bg = ttk.Style().lookup("TFrame", "background")
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=bg,
                                yscrollincrement=self.STEP)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self._rest = 0.0
        self._install()

    def _install(self) -> None:
        """One wheel handler for the whole app (bind_all), plus wheel-proof drop-downs."""
        key = id(self.tk)
        if key in ScrollFrame._installed:
            return
        ScrollFrame._installed.add(key)
        for cls in ("TCombobox", "TSpinbox", "Spinbox"):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.bind_class(cls, seq, "")
        self.bind_all("<MouseWheel>", ScrollFrame._dispatch, add="+")
        self.bind_all("<Button-4>", ScrollFrame._dispatch, add="+")
        self.bind_all("<Button-5>", ScrollFrame._dispatch, add="+")

    @staticmethod
    def owner(widget) -> "Optional[ScrollFrame]":
        """The ScrollFrame that *widget* is inside, if any."""
        w = widget
        while w is not None:
            if isinstance(w, ScrollFrame):
                return w
            w = getattr(w, "master", None)
        return None

    @staticmethod
    def _dispatch(event) -> None:
        w = event.widget
        if isinstance(w, str) or w is None:
            return
        try:
            if w.winfo_class() in ("Text", "Treeview", "Listbox"):
                return          # they scroll themselves
        except tk.TclError:
            return
        sf = ScrollFrame.owner(w)
        if sf is not None:
            sf.scroll_event(event)

    def scroll_event(self, event) -> None:
        num = getattr(event, "num", None)
        if num == 4:
            units = -self.UNITS
        elif num == 5:
            units = self.UNITS
        else:
            delta = getattr(event, "delta", 0) or 0
            if abs(delta) >= 120 or abs(delta) % 120 == 0:
                notches = -delta / 120.0          # Windows and Linux mice: 120 per notch
            else:
                notches = -delta / float(self.UNITS) if sys.platform == "darwin" else -delta / 120.0
            self._rest += notches * self.UNITS
            units = int(self._rest)
            self._rest -= units
        if not units:
            return
        first, last = self.canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return              # everything fits: nothing to scroll
        self.canvas.yview_scroll(units, "units")


class ToolTip:
    """A help bubble that appears after the pointer rests on a widget.

    It opens beside the pointer (never under it) after a short delay, and
    closes on leaving, clicking or scrolling. A bubble under the pointer used
    to steal it: the widget saw the pointer leave, the bubble closed, the
    pointer was back on the widget, the bubble opened again... so the option
    flickered and clicks hit the bubble instead of the option.
    """

    DELAY_MS = 500

    def __init__(self, widget, text: str):
        self.widget, self.text, self.tip = widget, text, None
        self._job = None
        self._held = False      # the bubble got in the pointer's way: wait for a real leave
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._covered, add="+")   # e.g. a drop-down list opens
        widget.bind("<KeyPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _schedule(self, _e=None) -> None:
        self._cancel()
        if self.text and not self._held:
            self._job = self.widget.after(self.DELAY_MS, self.show)

    def _pointer_inside(self) -> bool:
        try:
            px, py = self.widget.winfo_pointerxy()
            x, y = self.widget.winfo_rootx(), self.widget.winfo_rooty()
            return x <= px < x + self.widget.winfo_width() and y <= py < y + self.widget.winfo_height()
        except tk.TclError:
            return False

    def _leave(self, _e=None) -> None:
        # A "leave" while the pointer is still over the widget means the bubble (or a drop-down
        # list) covered it: close the bubble and don't bring it back until the pointer really leaves.
        self._held = self._pointer_inside()
        self.hide()

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def show(self, _e=None) -> None:
        self._job = None
        if self.tip or not self.text:
            return
        try:
            if self.widget.grab_current() is not None:
                return          # a drop-down list or dialog is open: the bubble would cover it
            px, py = self.widget.winfo_pointerxy()
            if not self._pointer_inside():
                return          # the pointer already left (e.g. into another window)
        except (tk.TclError, KeyError):
            return
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        try:
            tip.wm_attributes("-type", "tooltip")   # X11: tell the window manager what it is
        except tk.TclError:
            pass
        label = tk.Label(tip, text=self.text, justify="left", background="#2b2233", foreground="#ffffff",
                         relief="flat", borderwidth=0, padx=8, pady=5, wraplength=360)
        label.pack()
        tip.update_idletasks()
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
        # Beside the pointer, level with the widget: settings are rows, so a bubble below would cover the
        # next row's option; to the side it only covers the (empty or text) rest of this row.
        x = max(px + 24, self.widget.winfo_rootx() + self.widget.winfo_width() + 12)
        y = self.widget.winfo_rooty()
        if x + w > sw:
            x = max(0, px - w - 24)
        if y + h > sh:
            y = max(0, sh - h)
        tip.wm_geometry("+%d+%d" % (x, y))
        # if it still ends up under the pointer (window managers may move it), get out of the way
        tip.bind("<Enter>", self._covered)
        label.bind("<ButtonPress>", self._covered)
        self.tip = tip

    def _covered(self, _e=None) -> None:
        self._held = True
        self.hide()

    def hide(self, _e=None) -> None:
        self._cancel()
        if self.tip:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
            self.tip = None


def labeled_row(parent, row: int, label: str, widget, help_text: str = "") -> None:
    lbl = ttk.Label(parent, text=label)
    lbl.grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
    widget.grid(row=row, column=1, sticky="ew", pady=4)
    if help_text:
        ToolTip(lbl, help_text)
        ToolTip(widget, help_text)


def ask_string(master, title: str, prompt: str, initial: str = "") -> Optional[str]:
    """A line of text, asked in a system dialog (see :mod:`msgbox`)."""
    from .msgbox import askstring
    return askstring(title, prompt, parent=master, initial=initial)
