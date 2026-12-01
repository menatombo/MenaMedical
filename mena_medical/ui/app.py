"""Reference-first Tkinter home screen and reference views.

The UI reads only through AppServices (repository, status, inference
availability). It never talks to the database or a model directly, and it
renders a development warning on every screen while the content gate is
synthetic.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Dict, List, Optional

from ..errors import MenaMedicalError
from ..services import AppServices
from .assessment_view import AssessmentScreen

# Navigation structure only (titles, no content). Used for the tile grid even
# if the knowledge database is unavailable, so the layout never disappears.
TOPIC_NAVIGATION = (
    ("bleeding", "Bleeding"), ("burns", "Burns"), ("broken_bones", "Broken bones"), ("sprains", "Sprains"),
    ("choking", "Choking"), ("cpr", "CPR"), ("poisoning", "Poisoning"),
    ("allergic_reactions", "Allergic reactions"), ("head_injuries", "Head injuries"),
)

DEV_BANNER = ("\u26a0 DEVELOPMENT BUILD \u2014 FICTIONAL TEST CONTENT ONLY. NOT MEDICAL GUIDANCE. "
              "DO NOT USE IN AN EMERGENCY.")
DEV_BANNER_SUB = "In an emergency, contact local emergency services if you can."
CONTENT_LABEL = "SYNTHETIC TEST CONTENT \u2014 NOT MEDICAL GUIDANCE \u2014 DO NOT FOLLOW"

TILE_MIN_WIDTH = 230
BASE_SIZES = {"body": 12, "small": 10, "tile": 14, "heading": 18, "brand": 24, "banner": 12}


class MenaMedicalApp:
    def __init__(self, root: tk.Tk, services: AppServices, request_consent: bool = False):
        """``request_consent`` is True only for the interactive app (``run_app``);
        headless paths (smoke test, tests) never prompt and never save."""
        self.root = root
        self.services = services
        self.scale = services.settings.font_scale
        self.current_view = "home"
        self.current_topic: Optional[str] = None
        self.tile_buttons: List[ttk.Button] = []
        self.last_results = []
        self._grid_columns = 0
        self.assessment = AssessmentScreen(self)
        self.consent_dialog = None
        self.consent_message = ""
        self.consent_dialog_result: Optional[str] = None

        root.title(f"{services.app_name} \u2014 development build {services.app_version}")
        root.minsize(640, 480)
        root.geometry("1100x760")
        self.fonts: Dict[str, tkfont.Font] = {
            name: tkfont.Font(root=root, family="Segoe UI", size=size,
                              weight="bold" if name in ("heading", "brand", "banner", "tile") else "normal")
            for name, size in BASE_SIZES.items()
        }
        self._apply_scale()
        self._build_styles()
        self._build_chrome()
        self._bind_keys()
        self.show_home()
        if request_consent and services.consent_required:
            self.request_persistence_consent()

    # -- setup -------------------------------------------------------------------
    def _apply_scale(self) -> None:
        for name, size in BASE_SIZES.items():
            self.fonts[name].configure(size=max(8, round(size * self.scale)))

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(".", font=self.fonts["body"])
        style.configure("Tile.TButton", font=self.fonts["tile"], padding=(12, 18))
        style.configure("Nav.TButton", font=self.fonts["body"], padding=(10, 6))
        style.configure("Brand.TLabel", font=self.fonts["brand"])
        style.configure("Heading.TLabel", font=self.fonts["heading"])
        style.configure("Small.TLabel", font=self.fonts["small"])
        style.map("Tile.TButton", relief=[("focus", "solid")], borderwidth=[("focus", 3)])

    def _build_chrome(self) -> None:
        r = self.root
        header = ttk.Frame(r, padding=(16, 10, 16, 4))
        header.pack(side="top", fill="x")
        self.brand_label = ttk.Label(header, text="Mena Medical", style="Brand.TLabel")
        self.brand_label.pack(side="left")
        ttk.Label(header, text="  offline-first emergency reference (engineering prototype)",
                  style="Small.TLabel").pack(side="left", pady=(8, 0))

        # High-contrast banner; meaning carried by text, not colour alone.
        self.banner = tk.Frame(r, bg="#8B0000", padx=16, pady=8)
        self.banner.pack(side="top", fill="x")
        self.banner_label = tk.Label(self.banner, text=DEV_BANNER, bg="#8B0000", fg="#FFFFFF",
                                     font=self.fonts["banner"], anchor="w", justify="left")
        self.banner_label.pack(fill="x")
        tk.Label(self.banner, text=DEV_BANNER_SUB, bg="#8B0000", fg="#FFFFFF", font=self.fonts["body"],
                 anchor="w").pack(fill="x")
        self.banner.bind("<Configure>", lambda e: self.banner_label.configure(wraplength=max(200, e.width - 32)))

        status = ttk.Frame(r, padding=(16, 6))
        status.pack(side="bottom", fill="x")
        ttk.Separator(r, orient="horizontal").pack(side="bottom", fill="x")
        self.status_label = ttk.Label(status, text="Status: " + self.services.status.summary(),
                                      style="Small.TLabel")
        self.status_label.pack(side="top", anchor="w")
        avail = self.services.inference.availability()
        self.ai_label = ttk.Label(status, text=f"{avail.label} \u2014 {avail.detail}", style="Small.TLabel")
        self.ai_label.pack(side="top", anchor="w")
        self.persistence_label = ttk.Label(status, text=self.services.status.session_persistence,
                                           style="Small.TLabel")
        self.persistence_label.pack(side="top", anchor="w")
        if self.services.status.warnings:
            ttk.Label(status, text="Notice: " + " ".join(self.services.status.warnings),
                      style="Small.TLabel", wraplength=1000).pack(side="top", anchor="w")

        # Scrollable body: content taller than the window (large font scale,
        # small window, long forms) stays reachable; Tab scrolls the focused
        # widget into view instead of skipping clipped widgets.
        container = ttk.Frame(r)
        container.pack(side="top", fill="both", expand=True)
        self.body_canvas = tk.Canvas(container, highlightthickness=0, borderwidth=0)
        self.body_scrollbar = ttk.Scrollbar(container, orient="vertical", command=self.body_canvas.yview)
        self.body_canvas.configure(yscrollcommand=self.body_scrollbar.set)
        self.body_scrollbar.pack(side="right", fill="y")
        self.body_canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.body_canvas, padding=(16, 10))
        self._body_window = self.body_canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body_configure)
        self.body_canvas.bind("<Configure>", self._on_canvas_configure)
        r.bind_all("<FocusIn>", self._scroll_into_view, add="+")
        r.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

    def _on_body_configure(self, _event=None) -> None:
        self.body_canvas.configure(scrollregion=(0, 0, self.body.winfo_reqwidth(), self.body.winfo_reqheight()))

    def _on_canvas_configure(self, event) -> None:
        self.body_canvas.itemconfigure(self._body_window, width=event.width)  # height follows content
        self._on_body_configure()

    def _on_mousewheel(self, event) -> None:
        if getattr(event, "delta", 0):
            self.body_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _scroll_into_view(self, event) -> None:
        w = getattr(event, "widget", None)
        if not isinstance(w, tk.Misc) or not str(w).startswith(str(self.body) + "."):
            return
        try:
            total = max(1, self.body.winfo_height())
            view_h = self.body_canvas.winfo_height()
            top = self.body_canvas.canvasy(0)
            y = w.winfo_rooty() - self.body.winfo_rooty()
            h = w.winfo_height()
            if y < top:
                self.body_canvas.yview_moveto(max(0.0, y - 8) / total)
            elif y + h > top + view_h:
                self.body_canvas.yview_moveto(max(0.0, y + h + 8 - view_h) / total)
        except tk.TclError:
            pass

    def _bind_keys(self) -> None:
        r = self.root
        self.key_bindings = {
            "<Escape>": lambda e: self.show_home(),
            "<Alt-Left>": lambda e: self.show_home(),
            "<Control-f>": lambda e: self.focus_search(),
            "<Control-plus>": lambda e: self.change_scale(0.1),
            "<Control-equal>": lambda e: self.change_scale(0.1),
            "<Control-minus>": lambda e: self.change_scale(-0.1),
            "<Control-0>": lambda e: self.change_scale(None),
            "<Control-t>": lambda e: self.show_assessments(),
            "<Control-r>": lambda e: self._reset_assessment(),
        }
        for sequence, handler in self.key_bindings.items():
            r.bind(sequence, handler)
        # ttk buttons activate with Space by default; also allow Enter.
        r.bind_class("TButton", "<Return>", lambda e: e.widget.invoke())

    # -- startup consent (interactive runs only) ------------------------------------
    def request_persistence_consent(self):
        from .consent import ConsentDialog
        self.consent_dialog = ConsentDialog(self, on_done=self._consent_decided)
        return self.consent_dialog

    def _consent_decided(self, result: str, message: str) -> None:
        self.consent_message = message
        self.persistence_label.configure(text=self.services.status.session_persistence)
        self.consent_dialog_result = result
        try:
            self.root.focus_force()
        except tk.TclError:
            pass
        if self.current_view == "home":
            self.show_home()

    def refresh_persistence_status(self) -> None:
        self.persistence_label.configure(text=self.services.status.session_persistence)

    # -- assessment --------------------------------------------------------------
    def show_assessments(self) -> None:
        self.assessment.show_picker()

    def _reset_assessment(self) -> None:
        if self.current_view == "assessment" and self.assessment.state is not None:
            self.assessment.reset()

    # -- helpers -----------------------------------------------------------------
    def change_scale(self, delta: Optional[float]) -> None:
        self.scale = 1.0 if delta is None else min(2.5, max(0.75, round(self.scale + delta, 2)))
        self._apply_scale()

    def _clear_body(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.body_canvas.yview_moveto(0)
        self.tile_buttons = []
        self._grid_columns = 0

    def focus_search(self) -> None:
        if self.current_view != "home":
            self.show_home()
        self.search_entry.focus_set()

    def _topics(self):
        repo = self.services.repository
        if repo is not None:
            try:
                return [(t.topic_id, t.title) for t in repo.list_topics()]
            except MenaMedicalError:
                pass
        return list(TOPIC_NAVIGATION)

    # -- home ----------------------------------------------------------------------
    def show_home(self) -> None:
        self._clear_body()
        self.current_view, self.current_topic = "home", None
        search_row = ttk.Frame(self.body)
        search_row.pack(side="top", fill="x", pady=(0, 10))
        ttk.Label(search_row, text="Search (Ctrl+F):").pack(side="left", padx=(0, 8))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_row, textvariable=self.search_var, font=self.fonts["body"])
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Return>", lambda e: self.run_search(self.search_var.get()))
        ttk.Button(search_row, text="Search", style="Nav.TButton",
                   command=lambda: self.run_search(self.search_var.get())).pack(side="left", padx=(8, 0))

        assess_row = ttk.Frame(self.body)
        assess_row.pack(side="top", fill="x", pady=(0, 8))
        self.assessment_button = ttk.Button(assess_row, text="Synthetic test assessment (Ctrl+T)",
                                            style="Nav.TButton", command=self.show_assessments)
        self.assessment_button.pack(side="left")
        ttk.Label(assess_row, text="  fictional robot / houseplant pathways for testing the engine — "
                                   "not a medical assessment", style="Small.TLabel").pack(side="left")
        if self.consent_message:
            ttk.Label(self.body, text=self.consent_message, wraplength=1000,
                      style="Small.TLabel").pack(side="top", anchor="w", pady=(0, 6))
        ttk.Label(self.body, text="Emergency topics", style="Heading.TLabel").pack(side="top", anchor="w")
        ttk.Label(self.body, text="Navigation placeholders. Each topic currently opens fictional test content.",
                  style="Small.TLabel").pack(side="top", anchor="w", pady=(0, 6))
        self.grid_frame = ttk.Frame(self.body)
        self.grid_frame.pack(side="top", fill="both", expand=True)
        for topic_id, title in self._topics():
            b = ttk.Button(self.grid_frame, text=title, style="Tile.TButton",
                           command=lambda t=topic_id: self.show_topic(t))
            self.tile_buttons.append(b)
        self.grid_frame.bind("<Configure>", lambda e: self._layout_tiles(e.width))
        self._layout_tiles(max(self.root.winfo_width(), 1000))
        if self.services.repository is None:
            ttk.Label(self.body, text="Reference content is unavailable: " + self.services.status.reference_detail,
                      style="Heading.TLabel").pack(side="top", anchor="w", pady=(8, 0))
        if self.tile_buttons:
            self.tile_buttons[0].focus_set()

    def _layout_tiles(self, width: int) -> None:
        cols = max(1, min(5, int(width) // TILE_MIN_WIDTH))
        if cols == self._grid_columns:
            return
        self._grid_columns = cols
        for i in range(5):
            self.grid_frame.columnconfigure(i, weight=1 if i < cols else 0, uniform="tiles" if i < cols else "")
        for i, b in enumerate(self.tile_buttons):
            b.grid(row=i // cols, column=i % cols, sticky="nsew", padx=6, pady=6)

    # -- topic -------------------------------------------------------------------
    def _page_header(self, title: str) -> None:
        nav = ttk.Frame(self.body)
        nav.pack(side="top", fill="x", pady=(0, 6))
        self.back_button = ttk.Button(nav, text="\u2190 Home (Esc)", style="Nav.TButton", command=self.show_home)
        self.back_button.pack(side="left")
        ttk.Label(self.body, text=title, style="Heading.TLabel").pack(side="top", anchor="w")
        if self.services.gate.development_labeling_required:
            tk.Label(self.body, text=CONTENT_LABEL, bg="#FFF3B0", fg="#000000", font=self.fonts["banner"],
                     anchor="w", padx=8, pady=4).pack(side="top", fill="x", pady=(4, 8))

    def _text_area(self) -> tk.Text:
        frame = ttk.Frame(self.body)
        frame.pack(side="top", fill="both", expand=True)
        text = tk.Text(frame, wrap="word", font=self.fonts["body"], padx=10, pady=8, relief="flat",
                       takefocus=1, height=12)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("title", font=self.fonts["tile"], spacing1=10, spacing3=4)
        text.tag_configure("meta", font=self.fonts["small"], spacing3=6)
        return text

    def show_topic(self, topic_id: str) -> None:
        self._clear_body()
        self.current_view, self.current_topic = "topic", topic_id
        title = dict(self._topics()).get(topic_id, "Unknown topic")
        self._page_header(title)
        self.topic_text = self._text_area()
        repo = self.services.repository
        records = []
        if repo is None:
            self.topic_text.insert("end", "Reference content is unavailable in this session.\n")
        else:
            try:
                records = repo.get_reference_records(topic_id)
            except MenaMedicalError:
                self.topic_text.insert("end", "This topic could not be loaded.\n")
        if repo is not None and not records:
            self.topic_text.insert("end", "No content is available for this topic.\n")
        for rec in records:
            self.topic_text.insert("end", rec.title + "\n", "title")
            meta = (f"Record {rec.record_id} \u00b7 revision {rec.revision} \u00b7 status: {rec.review_status}"
                    f" \u00b7 {'synthetic fixture' if rec.is_synthetic else rec.content_class}")
            self.topic_text.insert("end", meta + "\n", "meta")
            self.topic_text.insert("end", rec.body + "\n")
        self.topic_text.configure(state="disabled")
        self.back_button.focus_set()

    # -- search ------------------------------------------------------------------
    def run_search(self, query: str) -> None:
        repo = self.services.repository
        results = []
        error = None
        if repo is None:
            error = "Search is unavailable because reference content is unavailable."
        else:
            try:
                results = repo.search(query, limit=30)
            except MenaMedicalError as exc:
                error = str(exc)
        self.last_results = results
        self._clear_body()
        self.current_view, self.current_topic = "search", None
        self._page_header(f"Search results for \u201c{query.strip()[:60]}\u201d")
        mode = self.services.status.search_mode
        ttk.Label(self.body, text=f"{len(results)} result(s) \u00b7 search mode: {mode}",
                  style="Small.TLabel").pack(side="top", anchor="w")
        if error:
            ttk.Label(self.body, text=error).pack(side="top", anchor="w")
            return
        if not results:
            ttk.Label(self.body, text="No matches. Try a topic name such as \u201cburns\u201d, or press Esc "
                                      "and choose a topic tile.").pack(side="top", anchor="w", pady=6)
            return
        self.results_list = tk.Listbox(self.body, font=self.fonts["body"], activestyle="dotbox", height=12)
        for r in results:
            prefix = "Topic: " if r.kind == "topic" else ""
            self.results_list.insert("end", prefix + r.title)
        self.results_list.pack(side="top", fill="both", expand=True, pady=(6, 0))
        self.results_list.bind("<Return>", lambda e: self._open_selected_result())
        self.results_list.bind("<Double-Button-1>", lambda e: self._open_selected_result())
        self.results_list.selection_set(0)
        self.results_list.activate(0)
        self.results_list.focus_set()

    def _open_selected_result(self) -> None:
        sel = self.results_list.curselection()
        if sel:
            self.show_topic(self.last_results[sel[0]].topic_id)


def run_app(services: AppServices) -> None:
    """Interactive entry point: the only path that may show the startup
    consent prompt (and only when the configuration allows persistence)."""
    root = tk.Tk()
    MenaMedicalApp(root, services, request_consent=True)
    root.mainloop()


def _smoke_assessment(app: "MenaMedicalApp") -> Dict[str, object]:
    """Drive one synthetic assessment through the UI: answer, escalate, open a
    linked reference and return, request an audited correction, reset."""
    a = app.assessment
    steps: List[str] = []
    app.show_assessments()
    pathways = a.current_pathways()
    robot = next((p for p in pathways if p[0] == "synthetic.robot_maintenance"), None)
    if robot is None:
        return {"ok": False, "steps": ["robot pathway unavailable"]}
    a.start(robot[0], robot[1])
    steps.append(a.evaluation.current_node)
    a.choose("on")
    a.submit()
    steps.append(a.evaluation.current_node)
    a.choose(16)
    a.submit()
    steps.append(a.evaluation.current_node)
    text = a.visible_text()
    escalated = bool(a.evaluation.escalated and a.escalation_label is not None)
    warnings = DEV_BANNER in text and CONTENT_LABEL in text
    # Reference navigation from the escalated finding must not change the session.
    before = a.state
    reference = {"opened": False, "state_preserved": False, "warnings_visible": False}
    if a.reference_buttons:
        a.reference_buttons[0].invoke()
        ref_text = a.visible_text()
        reference["opened"] = a.view == "reference"
        reference["warnings_visible"] = DEV_BANNER in ref_text and CONTENT_LABEL in ref_text
        a.back_from_reference()
        reference["state_preserved"] = a.state is before and a.evaluation.current_node == "c_end"
    # Acknowledgment is recorded but never clears the escalation.
    a.acknowledge()
    acknowledged = bool(a.evaluation.escalated and a.evaluation.acknowledged_escalations
                        and a.escalation_label is not None)
    # Audited correction of an input error (structured reason code): the engine
    # (not the UI) re-evaluates the escalation.
    a.request_correction("q_beeps", 3, "accidental_selection")
    correction = {"outcome": a.last_correction.outcome if a.last_correction else "none",
                  "node": a.evaluation.current_node, "escalated": a.evaluation.escalated}
    a.reset()
    steps.append(a.evaluation.current_node)
    ok = (steps == ["q_power", "q_beeps", "c_end", "q_power"] and escalated and warnings
          and not a.evaluation.escalated and all(reference.values()) and acknowledged
          and correction == {"outcome": "applied", "node": "q_glitter", "escalated": False})
    app.show_home()
    return {"ok": ok, "steps": steps, "escalation_banner": escalated, "warnings_visible": warnings,
            "reference": reference, "acknowledged_still_active": acknowledged, "correction": correction}


def run_smoke_test(services: AppServices) -> Dict[str, object]:
    """Build the window, open a topic and a search, then destroy everything.
    Returns observations; raises on failure. Used by tests and --smoke-test."""
    root = tk.Tk()
    try:
        root.withdraw()
        app = MenaMedicalApp(root, services)
        root.update_idletasks()
        obs: Dict[str, object] = {
            "tiles": [b.cget("text") for b in app.tile_buttons],
            "banner": app.banner_label.cget("text"),
            "status": app.status_label.cget("text"),
            "ai": app.ai_label.cget("text"),
        }
        app._layout_tiles(500)
        obs["columns_at_500px"] = app._grid_columns
        app._layout_tiles(1200)
        obs["columns_at_1200px"] = app._grid_columns
        app.show_topic("bleeding")
        root.update_idletasks()
        obs["topic_text"] = app.topic_text.get("1.0", "end")
        app.run_search("amber")
        obs["search_results"] = [r.title for r in app.last_results]
        obs["assessment"] = _smoke_assessment(app)
        app.show_home()
        root.update_idletasks()
        obs["final_view"] = app.current_view
        # Headless path: never prompts, never saves.
        obs["consent_prompted"] = app.consent_dialog is not None
        obs["session_store_open"] = services.session_store is not None
        return obs
    finally:
        root.destroy()
