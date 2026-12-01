"""Startup consent prompt for optional session saving.

Shown only by the interactive app (``run_app``), and only when the
configuration allows session persistence. Headless paths (``--status``,
``--smoke-test``, tests that build the app directly) never prompt and never
save.

* Decline is the default: it has the initial keyboard focus, and Escape or
  closing the window both decline. Declining keeps this run memory-only and
  writes nothing to disk.
* Consent applies to this run only; it is never remembered between runs.
* The decision is recorded as a lifecycle note without personal data
  (``AppServices.accept_persistence_consent`` / ``decline_persistence_consent``).
* The dialog carries the development and fictional-content warnings and
  explains local storage, retention and deletion.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Callable, List, Optional

from ..assessment.audit import IDENTITY_NOTICE
from ..config import MAX_SESSION_RETENTION_DAYS

if TYPE_CHECKING:  # pragma: no cover
    from .app import MenaMedicalApp

CONSENT_TITLE = "Save fictional test sessions on this computer?"
CONSENT_TEXT = (
    "This development build can save fictional test assessment sessions in a separate file on this computer "
    "(sessions.sqlite3 in the app's local data folder) so they can be resumed later in the same or a later run. "
    "Nothing is sent anywhere.\n\n"
    "Retention: saved sessions are deleted automatically {days} days after they were first saved (the configured "
    "limit can never exceed {max_days} days).\n\n"
    "Deletion: you can delete one saved session or all of them at any time from the test assessment screen. "
    "Deleting removes them from the app's file; it cannot guarantee physical erasure from the disk (for example on "
    "SSDs) or from backups.\n\n"
    "The saved file is not encrypted in this prototype, so use fictional test answers only.\n\n"
    "Your choice applies to this run only. If you decline (the default, also on Escape or closing this window), "
    "sessions exist only while the app is open.\n\n" + IDENTITY_NOTICE)
DECLINE_LABEL = "Decline \u2014 keep sessions in memory only"
ACCEPT_LABEL = "Allow saving for this run"


class ConsentDialog:
    """Modal, keyboard-accessible consent prompt. ``result`` becomes
    ``"declined"``, ``"accepted"`` or ``"accept_failed"`` (store could not be
    opened; the run stays memory-only) exactly once."""

    def __init__(self, app: "MenaMedicalApp", on_done: Optional[Callable[[str, str], None]] = None):
        from .app import CONTENT_LABEL, DEV_BANNER, DEV_BANNER_SUB  # local import avoids a cycle
        self.app = app
        self.on_done = on_done
        self.result: Optional[str] = None
        self.message = ""
        days = app.services.settings.session_retention_days
        top = self.top = tk.Toplevel(app.root)
        top.title("Mena Medical \u2014 development build: session saving")
        if app.root.state() != "withdrawn":  # headless test roots are withdrawn
            top.transient(app.root)
        top.minsize(520, 360)
        banner = tk.Frame(top, bg="#8B0000", padx=12, pady=6)
        banner.pack(side="top", fill="x")
        tk.Label(banner, text=DEV_BANNER, bg="#8B0000", fg="#FFFFFF", font=app.fonts["banner"], anchor="w",
                 justify="left", wraplength=620).pack(fill="x")
        tk.Label(banner, text=DEV_BANNER_SUB, bg="#8B0000", fg="#FFFFFF", font=app.fonts["body"],
                 anchor="w").pack(fill="x")
        tk.Label(top, text=CONTENT_LABEL, bg="#FFF3CD", fg="#000000", font=app.fonts["body"], anchor="w",
                 padx=12, pady=4).pack(side="top", fill="x")
        body = ttk.Frame(top, padding=(14, 10))
        body.pack(side="top", fill="both", expand=True)
        ttk.Label(body, text=CONSENT_TITLE, style="Heading.TLabel", wraplength=620).pack(anchor="w", pady=(0, 6))
        self.text_label = ttk.Label(body, text=CONSENT_TEXT.format(days=days, max_days=MAX_SESSION_RETENTION_DAYS),
                                    wraplength=620, justify="left")
        self.text_label.pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(12, 0))
        # Decline first in the Tab order and focused initially.
        self.decline_button = ttk.Button(row, text=DECLINE_LABEL, style="Nav.TButton", command=self.decline)
        self.decline_button.pack(side="left", padx=(0, 8))
        self.accept_button = ttk.Button(row, text=ACCEPT_LABEL, style="Nav.TButton", command=self.accept)
        self.accept_button.pack(side="left")
        ttk.Label(body, text="Tab moves between the buttons; Enter or Space activates the focused one; "
                             "Escape declines.", style="Small.TLabel").pack(anchor="w", pady=(8, 0))
        top.protocol("WM_DELETE_WINDOW", self.decline)
        top.bind("<Escape>", self._escape)
        self.default_button = self.decline_button
        self.decline_button.focus_set()
        try:
            top.grab_set()  # modal while the main window is visible
        except tk.TclError:
            pass  # e.g. withdrawn root in tests; focus and bindings still apply

    def _escape(self, _event=None) -> str:
        self.decline()
        return "break"

    def visible_text(self) -> str:
        out: List[str] = []

        def walk(w):
            try:
                t = w.cget("text")
                if t:
                    out.append(str(t))
            except tk.TclError:
                pass
            for c in w.winfo_children():
                walk(c)
        walk(self.top)
        return "\n".join(out)

    def decline(self) -> None:
        if self.result is None:
            self.result = "declined"
            self.message = self.app.services.decline_persistence_consent()
            self._close()

    def accept(self) -> None:
        if self.result is None:
            self.message = self.app.services.accept_persistence_consent()
            self.result = "accepted" if self.app.services.session_store is not None else "accept_failed"
            self._close()

    def _close(self) -> None:
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()
        if self.on_done is not None:
            self.on_done(self.result, self.message)
