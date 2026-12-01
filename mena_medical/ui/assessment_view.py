"""Synthetic test assessment screens (Tkinter).

Rules enforced here:

* The UI never changes assessment state itself. It keeps the latest
  ``AssessmentState`` returned by the engine and passes it back to engine
  APIs (``start``, ``submit``, ``reassess``, ``reset``, ``restart_on_current``).
  Everything shown is taken from ``AssessmentEngine.evaluate``.
* Answers are converted to typed values (choice value, bool, int) and then
  validated by the engine; nothing advances without the engine.
* The escalation banner is rendered from the evaluation on every screen while
  an escalation is active. The UI offers no way to clear an escalation: it can
  *acknowledge* one (``acknowledge_escalation``), which never clears it, and it
  never offers resolution or dismissal (those are engine APIs only).
* Corrections: the UI only *requests* an audited correction
  (``AssessmentEngine.request_correction``) with a structured reason code (no
  free text) and then shows what the engine decided. It never inspects
  escalation conditions and never removes a banner on its own.
* Actions are recorded as an unauthenticated local operator; the screens say
  that the audit trail does not verify identity.
* References: findings are linked to reference entries by stable ids through
  ``ContentRepository.resolve_finding_references`` (offline SQLite). Missing,
  incompatible or withdrawn entries are shown as explicit messages; no
  substitute text is ever generated. Opening a reference keeps the session
  state untouched; "Back to assessment" re-renders the same state.
* No inference is involved: this module does not import or call the
  inference adapter, so transitions never wait on a model.
* Only pathways returned by the gated repository as current can be started,
  and a pathway whose content class differs from the gate is refused.
* The development banner (app chrome), the synthetic content strip and the
  fictional-pathway notice are visible on every assessment screen.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING, Any, List, Optional, Tuple

from ..assessment.audit import IDENTITY_NOTICE, LOCAL_OPERATOR, REASON_CODES, REASON_LABELS
from ..assessment.definition import UNKNOWN
from ..assessment.engine import RETRACT, AssessmentState, CorrectionResult, Evaluation, recorded_escalations
from ..errors import InvalidAnswerError, MenaMedicalError, PathwayNotCurrentError, SessionStoreError

if TYPE_CHECKING:  # pragma: no cover
    from .app import MenaMedicalApp

ASSESSMENT_LABEL = ("FICTIONAL TEST PATHWAY \u2014 NOT A MEDICAL ASSESSMENT. "
                    "It says nothing about any real person or situation.")
UNKNOWN_LABEL = "Not sure / unknown"
ESCALATION_PREFIX = "TEST ESCALATION ACTIVE (stays on until formally cleared)"
CORRECTION_ACTOR = LOCAL_OPERATOR  # structured; not a verified identity
ACKNOWLEDGED_SUFFIX = "Acknowledged \u2014 the escalation is still active."
REFERENCE_LABEL = "FICTIONAL TEST REFERENCE \u2014 NOT MEDICAL GUIDANCE."
SESSION_ONLY_NOTICE = "Sessions are not saved: they exist only while the app is open (session-only)."
PERSISTENCE_OFF_NOTICE = "Session saving is off for this run. Sessions end when the app closes."
PERSISTENCE_ON_NOTICE = ("Session saving is ON for this run (fictional test data; the saved file is not encrypted "
                         "in this prototype).")
PERSISTENCE_OPT_IN_TEXT = (
    "Saving keeps fictional test sessions in a separate file on this computer so they can be resumed. "
    "Saved sessions are deleted automatically after {days} days, and you can delete one or all of them at any "
    "time. Deleting removes them from the app's file; it cannot guarantee physical erasure from the disk or from "
    "backups. The saved file is not encrypted in this prototype, so use fictional test answers only. "
    + IDENTITY_NOTICE)
ACTION_LABELS = {
    "restart_on_current_release": "Restart on the current release",
    "end_session": "End this session",
}
# Wording that must never appear on an assessment screen.
FORBIDDEN_REASSURANCE = ("all clear", "you are safe", "you're safe", "no action needed", "nothing to worry",
                         "you are fine", "you're fine")


class AssessmentScreen:
    """Controller for the assessment views; owns no engine logic."""

    def __init__(self, app: "MenaMedicalApp"):
        self.app = app
        self._state: Optional[AssessmentState] = None
        self.evaluation: Optional[Evaluation] = None
        self.view = "none"  # "picker", "question", "terminal", "blocked", "reassess", "ended", "unavailable"
        self.answer_var: Optional[tk.Variable] = None
        self.error_text = ""
        self.option_values: List[Tuple[str, Any]] = []
        self.option_widgets: List[ttk.Radiobutton] = []
        self.action_buttons = {}
        self.escalation_label: Optional[tk.Label] = None
        self.pathway_buttons: List[ttk.Button] = []
        self.reassess_question: Optional[str] = None
        self.input_type: Optional[str] = None
        self.input_min: Optional[int] = None
        self.input_max: Optional[int] = None
        self.input_allows_unknown = False
        self.unknown_var: Optional[tk.BooleanVar] = None
        self.correction_question: Optional[str] = None
        self.correction_reason_var: Optional[tk.StringVar] = None
        self.reason_widgets: List[ttk.Radiobutton] = []
        self.persistence_buttons = {}
        self.persist_notice = ""
        self.readonly_result = None
        self.retract_var: Optional[tk.BooleanVar] = None
        self.last_correction: Optional[CorrectionResult] = None
        self.notice_text = ""
        self.reference_buttons: List[ttk.Button] = []
        self.reference_messages: List[str] = []
        self.current_reference = None
        self.resume_button: Optional[ttk.Button] = None

    # -- read-only accessors (for tests and display) ----------------------------
    @property
    def engine(self):
        return self.app.services.engine

    @property
    def state(self) -> Optional[AssessmentState]:
        return self._state

    def visible_text(self) -> str:
        """All text currently rendered in the window (chrome + body)."""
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
        walk(self.app.root)
        return "\n".join(out)

    # -- picker ------------------------------------------------------------------
    def current_pathways(self) -> List[Tuple[str, str, str]]:
        repo = self.app.services.repository
        if repo is None or self.engine is None:
            return []
        try:
            return repo.list_current_pathways()
        except MenaMedicalError:
            return []

    def show_picker(self) -> None:
        app = self.app
        app._clear_body()
        app.current_view, app.current_topic = "assessment", None
        self.view = "picker"
        self.pathway_buttons = []
        self._header("Synthetic test assessment")
        pathways = self.current_pathways()
        if not pathways:
            self.view = "unavailable"
            ttk.Label(app.body, text="No test assessment is available in this session.").pack(anchor="w")
            app.back_button.focus_set()
            return
        self.resume_button = None
        if self._state is not None:
            self.resume_button = ttk.Button(app.body, text="Return to the current test session", style="Nav.TButton",
                                            command=self.render)
            self.resume_button.pack(anchor="w", pady=(0, 6))
        ttk.Label(app.body, text="Choose a fictional test pathway (Tab / Enter):").pack(anchor="w", pady=(0, 6))
        for pid, ver, title in pathways:
            b = ttk.Button(app.body, text=f"{title}  (version {ver})", style="Nav.TButton",
                           command=lambda p=pid, v=ver: self.start(p, v))
            b.pack(anchor="w", fill="x", pady=3)
            self.pathway_buttons.append(b)
        self._render_persistence_section()
        self.pathway_buttons[0].focus_set()

    # -- engine calls (the only way state changes) --------------------------------
    def start(self, pathway_id: str, version: str) -> None:
        if (pathway_id, version) not in {(p, v) for p, v, _ in self.current_pathways()}:
            self._fail("That test pathway is not available.")
            return
        try:
            pathway = self.engine.pathway(pathway_id, version)
            gate = self.app.services.gate
            if pathway.content_class != gate.content_class or pathway.is_synthetic != gate.is_synthetic:
                self._fail("That pathway does not match the active content setting.")
                return
            self._state = self.engine.start(pathway_id, version)
        except MenaMedicalError as exc:
            self._fail(str(exc))
            return
        self.error_text = ""
        self.render()

    def submit(self) -> None:
        if self._state is None or self.evaluation is None or self.view != "question":
            return
        value, problem = self._read_answer()
        if problem:
            self.error_text = problem
            self.render()
            return
        node_id = self.evaluation.current_node
        self._call(lambda: self.engine.submit(self._state, node_id, value))

    def choose(self, value: Any) -> None:
        """Select an option (keyboard/mouse equivalent). Does not submit."""
        if self.answer_var is None:
            return
        if self.input_type == "integer":
            if isinstance(value, str) and value == UNKNOWN:
                self.unknown_var.set(True)
            else:
                self.answer_var.set(str(value))
                self.unknown_var.set(False)
        else:
            for i, (_, v) in enumerate(self.option_values):
                if type(v) is type(value) and v == value:
                    self.answer_var.set(str(i))
                    return
            self.answer_var.set("")

    def choose_index(self, index: int) -> None:
        if 0 <= index < len(self.option_values):
            self.answer_var.set(str(index))
            self.option_widgets[index].focus_set()

    def reassess(self, question_id: str, value: Any) -> None:
        if self._state is None:
            return
        self._call(lambda: self.engine.reassess(self._state, {question_id: value}))

    def reset(self) -> None:
        if self._state is None:
            return
        self._call(lambda: self.engine.reset(self._state))

    def restart_on_current(self) -> None:
        if self._state is None:
            return
        self._call(lambda: self.engine.restart_on_current(self._state))

    def end_session(self) -> None:
        self._state = None
        self.evaluation = None
        app = self.app
        app._clear_body()
        self.view = "ended"
        self._header("Synthetic test assessment")
        ttk.Label(app.body, text="The test session has ended. Use the reference topics, and in a real "
                                 "emergency contact local emergency services if you can.",
                  wraplength=900).pack(anchor="w")
        app.back_button.focus_set()

    def _call(self, op) -> None:
        try:
            new_state = op()
        except PathwayNotCurrentError:
            self.error_text = ""
            self.render()  # evaluate() shows the blocked view
            return
        except MenaMedicalError as exc:
            self.error_text = str(exc)
            self.render()
            return
        self._state = new_state
        self._persist()
        self.error_text = ""
        self.notice_text = ""
        self.reassess_question = None
        self.correction_question = None
        self.render()

    def _fail(self, message: str) -> None:
        self.show_picker()
        self.error_text = message
        ttk.Label(self.app.body, text=message, foreground="#8B0000").pack(anchor="w", pady=6)

    # -- answer reading ------------------------------------------------------------
    def _read_answer(self) -> Tuple[Any, Optional[str]]:
        """Convert the widget selection to a typed value. Range and option
        validity are checked by the engine, not here."""
        if self.answer_var is None:
            return None, "Choose one of the options first."
        if self.input_type == "integer":
            if self.unknown_var.get():
                return UNKNOWN, None
            raw = str(self.answer_var.get()).strip()
            body = raw[1:] if raw.startswith("-") else raw
            if not body.isdigit() or not body.isascii():
                hint = f" or choose {UNKNOWN_LABEL}" if self.input_allows_unknown else ""
                return None, f"Enter a whole number from {self.input_min} to {self.input_max}{hint}."
            return int(raw), None
        sel = str(self.answer_var.get())
        if not sel.isdigit() or int(sel) >= len(self.option_values):
            return None, "Choose one of the options first."
        return self.option_values[int(sel)][1], None

    # -- rendering -------------------------------------------------------------------
    def _header(self, title: str) -> None:
        self.app._page_header(title)
        tk.Label(self.app.body, text=ASSESSMENT_LABEL, bg="#FFF3B0", fg="#000000", font=self.app.fonts["body"],
                 anchor="w", justify="left", padx=8, pady=2, wraplength=1000).pack(side="top", fill="x",
                                                                                  pady=(0, 6))

    def render(self) -> None:
        app = self.app
        if self._state is None:
            self.show_picker()
            return
        try:
            ev = self.engine.evaluate(self._state)
        except MenaMedicalError as exc:
            self.end_session()
            ttk.Label(app.body, text=f"The session could not be shown: {exc}").pack(anchor="w")
            return
        self.evaluation = ev
        app._clear_body()
        app.current_view, app.current_topic = "assessment", None
        self.action_buttons = {}
        self.option_widgets = []
        self.option_values = []
        self.answer_var = None
        self.input_type = None
        self._header(f"Synthetic test assessment: {ev.pathway_title}")

        self._render_escalation_banner(ev)
        if self.persist_notice:
            ttk.Label(app.body, text=self.persist_notice, foreground="#8B0000", wraplength=1000,
                      justify="left").pack(anchor="w")
        if ev.prior_session_escalations:
            ttk.Label(app.body, text="Earlier session had active test escalations: "
                                     + ", ".join(ev.prior_session_escalations)).pack(anchor="w")

        if ev.content_status != "active":
            self.view = "blocked"
            tk.Label(app.body, text=ev.content_notice or "This content is no longer current.", bg="#FFFFFF",
                     fg="#000000", font=app.fonts["heading"], anchor="w", justify="left", wraplength=1000,
                     relief="solid", bd=2, padx=8, pady=6).pack(side="top", fill="x", pady=6)
            ttk.Label(app.body, text=ev.limitation_notice or "").pack(anchor="w")
            row = ttk.Frame(app.body)
            row.pack(side="top", anchor="w", pady=8)
            for action in ev.allowed_actions:
                handler = self.restart_on_current if action == "restart_on_current_release" else self.end_session
                b = ttk.Button(row, text=ACTION_LABELS.get(action, action), style="Nav.TButton", command=handler)
                b.pack(side="left", padx=(0, 8))
                self.action_buttons[action] = b
            if self.action_buttons:
                next(iter(self.action_buttons.values())).focus_set()
            return

        if self.reassess_question is not None:
            self._render_reassess_form(ev)
            return
        if self.correction_question is not None:
            self._render_correction_form(ev)
            return
        if self.notice_text:
            ttk.Label(app.body, text=self.notice_text, wraplength=1000, justify="left").pack(anchor="w", pady=(0, 4))

        ttk.Label(app.body, text=ev.prompt, style="Heading.TLabel", wraplength=1000,
                  justify="left").pack(side="top", anchor="w", pady=(4, 6))
        if ev.node_type == "question":
            self.view = "question"
            self._render_answer_controls(app.body, ev.answer_type, ev.options, ev.allow_unknown,
                                         ev.answer_min, ev.answer_max, self.submit)
        else:
            self.view = "terminal"
            ttk.Label(app.body, text=ev.limitation_notice or "", wraplength=1000).pack(anchor="w", pady=4)
        if self.error_text:
            ttk.Label(app.body, text=self.error_text, foreground="#8B0000").pack(anchor="w", pady=4)
        self._render_info(ev)
        self._render_references(ev)
        self._render_actions(ev)

    def _render_escalation_banner(self, ev: Evaluation) -> None:
        self.escalation_label = None
        if ev.escalated:
            reasons = "; ".join(ev.escalation_reasons)
            if ev.acknowledged_escalations:
                reasons += f"  [{ACKNOWLEDGED_SUFFIX}]"
            self.escalation_label = tk.Label(self.app.body, text=f"\u26a0 {ESCALATION_PREFIX}: {reasons}",
                                             bg="#B00020", fg="#FFFFFF", font=self.app.fonts["banner"], anchor="w",
                                             justify="left", padx=8, pady=6, wraplength=1000)
            self.escalation_label.pack(side="top", fill="x", pady=(0, 6))

    def _render_answer_controls(self, parent, answer_type, options, allow_unknown, minimum, maximum, on_submit):
        frame = ttk.Frame(parent)
        frame.pack(side="top", anchor="w", pady=4)
        self.input_type, self.input_min, self.input_max = answer_type, minimum, maximum
        self.input_allows_unknown = allow_unknown
        self.unknown_var = tk.BooleanVar(master=self.app.root, value=False)
        if answer_type == "integer":
            self.answer_var = tk.StringVar(master=self.app.root, value="")
            ttk.Label(frame, text=f"Whole number from {minimum} to {maximum}:").pack(side="top", anchor="w")
            spin = ttk.Spinbox(frame, from_=minimum, to=maximum, textvariable=self.answer_var, width=8,
                               font=self.app.fonts["body"])
            spin.pack(side="top", anchor="w")
            spin.bind("<Return>", lambda e: on_submit())
            self.answer_widget = spin
            if allow_unknown:
                cb = ttk.Checkbutton(frame, text=UNKNOWN_LABEL, variable=self.unknown_var)
                cb.pack(side="top", anchor="w", pady=(4, 0))
                cb.bind("<Return>", lambda e: on_submit())
            spin.focus_set()
            return
        if answer_type == "boolean":
            self.option_values = [("Yes", True), ("No", False)]
        else:
            self.option_values = [(label, value) for value, label in options]
        if allow_unknown:
            self.option_values.append((UNKNOWN_LABEL, UNKNOWN))
        self.answer_var = tk.StringVar(master=self.app.root, value="")
        for i, (label, _) in enumerate(self.option_values):
            rb = ttk.Radiobutton(frame, text=f"{i + 1}. {label}", value=str(i), variable=self.answer_var)
            rb.pack(side="top", anchor="w", pady=2)
            rb.bind("<Return>", lambda e: on_submit())
            rb.bind("<space>", lambda e, k=i: self.answer_var.set(str(k)))
            rb.bind("<Down>", lambda e, k=i: self.choose_index(min(k + 1, len(self.option_values) - 1)))
            rb.bind("<Up>", lambda e, k=i: self.choose_index(max(k - 1, 0)))
            for n in range(min(9, len(self.option_values))):
                rb.bind(f"<Key-{n + 1}>", lambda e, k=n: self.choose_index(k))
            self.option_widgets.append(rb)
        if self.option_widgets:
            self.option_widgets[0].focus_set()

    def _question_prompt(self, ev: Evaluation, qid: str) -> str:
        try:
            node = self.engine.pathway(ev.pathway_id, ev.version).nodes.get(qid)
        except MenaMedicalError:
            node = None
        return node.prompt if node is not None else qid

    def _render_info(self, ev: Evaluation) -> None:
        app = self.app
        if ev.missing_information:
            items = [self._question_prompt(ev, q) for q in ev.missing_information
                     if not (ev.node_type == "question" and q == ev.current_node)]
            if items:
                ttk.Label(app.body, text="Missing or unknown information:\n  \u2022 " + "\n  \u2022 ".join(items),
                          justify="left", wraplength=1000).pack(anchor="w", pady=(6, 0))
        if ev.unresolved_escalation_checks:
            ttk.Label(app.body, text="Unresolved test checks (answers were unknown): "
                                     + ", ".join(ev.unresolved_escalation_checks),
                      wraplength=1000).pack(anchor="w", pady=(4, 0))

    def _render_actions(self, ev: Evaluation) -> None:
        app = self.app
        row = ttk.Frame(app.body)
        row.pack(side="top", anchor="w", pady=10)
        specs = []
        if "answer" in ev.allowed_actions:
            specs.append(("answer", "Submit answer (Enter)", self.submit))
        if "reassess" in ev.allowed_actions and self._state is not None and self._state.answers:
            specs.append(("reassess", "Reassess a changed answer\u2026", self.show_reassess_menu))
        if "correct" in ev.allowed_actions and self._state is not None and self._state.answers:
            specs.append(("correct", "Correct a recorded answer\u2026", self.show_correction_menu))
        if "acknowledge_escalation" in ev.allowed_actions and self._unacknowledged(ev):
            specs.append(("acknowledge", "Acknowledge escalation (it stays active)", self.acknowledge))
        if "reset" in ev.allowed_actions:
            specs.append(("reset", "Reset session (Ctrl+R)", self.reset))
        specs.append(("choose", "Choose another test pathway", self.show_picker))
        for key, label, cmd in specs:
            b = ttk.Button(row, text=label, style="Nav.TButton", command=cmd)
            b.pack(side="left", padx=(0, 8))
            self.action_buttons[key] = b
        if ev.node_type != "question" and "reset" in self.action_buttons:
            self.action_buttons["reset"].focus_set()

    # -- acknowledgment (never clears) --------------------------------------------
    @staticmethod
    def _unacknowledged(ev: Evaluation) -> List[str]:
        return [fid for kind, fid in ev.findings
                if kind == "escalation" and fid not in ev.acknowledged_escalations]

    def acknowledge(self) -> None:
        """Record that the active escalations were seen. The engine keeps them
        active; the banner stays."""
        if self._state is None or self.evaluation is None:
            return
        pending = self._unacknowledged(self.evaluation)

        def op():
            st = self._state
            for eid in pending:
                st = self.engine.acknowledge_escalation(st, eid, CORRECTION_ACTOR)
            return st
        self._call(op)
        if self.evaluation is not None and pending:
            self.notice_text = "Acknowledgment recorded. The escalation is still active. " + IDENTITY_NOTICE
            self.render()

    # -- optional session persistence (off by default; opt-in per run) ---------------
    @property
    def session_store(self):
        return getattr(self.app.services, "session_store", None)

    def _persist(self) -> None:
        """Save the engine's latest state if the operator opted in. A failed save
        never changes the in-memory session; it is reported on screen."""
        store = self.session_store
        if store is None or self._state is None:
            return
        try:
            store.save(self._state)
            self.persist_notice = ""
        except SessionStoreError as exc:
            self.persist_notice = f"This session could not be saved ({exc}) It continues in memory only."

    def _render_persistence_section(self) -> None:
        app = self.app
        svc = app.services
        self.persistence_buttons = {}
        box = ttk.Frame(app.body)
        box.pack(anchor="w", fill="x", pady=(12, 0))
        if not getattr(svc, "session_persistence_allowed", False):
            ttk.Label(box, text=SESSION_ONLY_NOTICE, wraplength=1000).pack(anchor="w")
            return
        if self.session_store is None:
            ttk.Label(box, text=PERSISTENCE_OFF_NOTICE, wraplength=1000).pack(anchor="w")
            b = ttk.Button(box, text="Save test sessions on this computer\u2026", style="Nav.TButton",
                           command=self.show_persistence_opt_in)
            b.pack(anchor="w", pady=2)
            self.persistence_buttons["opt_in"] = b
            return
        ttk.Label(box, text=PERSISTENCE_ON_NOTICE, wraplength=1000).pack(anchor="w")
        for key, label, cmd in (("saved", "Saved test sessions\u2026", self.show_saved_sessions),
                                ("stop", "Stop saving for this run", self.stop_persistence)):
            b = ttk.Button(box, text=label, style="Nav.TButton", command=cmd)
            b.pack(anchor="w", pady=2)
            self.persistence_buttons[key] = b

    def _simple_screen(self, view: str, title: str) -> None:
        app = self.app
        app._clear_body()
        app.current_view, app.current_topic = "assessment", None
        self.view = view
        self.action_buttons = {}
        self._header(title)

    def show_persistence_opt_in(self) -> None:
        svc = self.app.services
        if not getattr(svc, "session_persistence_allowed", False):
            self.show_picker()
            return
        self._simple_screen("persist_opt_in", "Save test sessions on this computer?")
        ttk.Label(self.app.body, text=PERSISTENCE_OPT_IN_TEXT.format(days=svc.settings.session_retention_days),
                  wraplength=1000, justify="left").pack(anchor="w", pady=6)
        row = ttk.Frame(self.app.body)
        row.pack(anchor="w", pady=8)
        for key, label, cmd in (("confirm_opt_in", "Turn on saving for this run", self.confirm_persistence_opt_in),
                                ("cancel", "Cancel (keep session-only)", self.show_picker)):
            b = ttk.Button(row, text=label, style="Nav.TButton", command=cmd)
            b.pack(side="left", padx=(0, 8))
            self.action_buttons[key] = b
        self.action_buttons["cancel"].focus_set()

    def confirm_persistence_opt_in(self) -> None:
        try:
            message = self.app.services.enable_session_persistence()
            self._persist()
        except SessionStoreError as exc:
            message = f"Session saving could not be turned on: {exc}"
        self.show_picker()
        ttk.Label(self.app.body, text=message, wraplength=1000).pack(anchor="w", pady=4)

    def stop_persistence(self) -> None:
        self.app.services.disable_session_persistence()
        self.persist_notice = ""
        self.show_picker()

    def show_saved_sessions(self) -> None:
        store = self.session_store
        if store is None:
            self.show_picker()
            return
        self._simple_screen("saved_sessions", "Saved test sessions")
        try:
            sessions = store.list_sessions()
        except SessionStoreError as exc:
            ttk.Label(self.app.body, text=str(exc)).pack(anchor="w")
            sessions = []
        if not sessions:
            ttk.Label(self.app.body, text="No saved test sessions.").pack(anchor="w")
        for summ in sessions:
            flag = "  ESCALATION RECORDED" if summ.escalated else ""
            ttk.Label(self.app.body, text=f"{summ.pathway_id} {summ.pathway_version} \u2014 {summ.lifecycle}{flag}"
                                          f" \u2014 last saved {summ.updated_at} (UTC), deleted automatically after"
                                          f" {summ.expires_at} (UTC)", wraplength=1000).pack(anchor="w", pady=(6, 0))
            row = ttk.Frame(self.app.body)
            row.pack(anchor="w")
            for key, label, cmd in (("resume", "Resume", lambda i=summ.session_id: self.resume_saved(i)),
                                    ("delete", "Delete\u2026", lambda i=summ.session_id: self.confirm_delete(i))):
                b = ttk.Button(row, text=label, style="Nav.TButton", command=cmd)
                b.pack(side="left", padx=(0, 8))
                self.action_buttons[f"{key}:{summ.session_id}"] = b
        row = ttk.Frame(self.app.body)
        row.pack(anchor="w", pady=10)
        if sessions:
            b = ttk.Button(row, text="Delete all saved sessions\u2026", style="Nav.TButton",
                           command=lambda: self.confirm_delete(None))
            b.pack(side="left", padx=(0, 8))
            self.action_buttons["delete_all"] = b
        b = ttk.Button(row, text="Back", style="Nav.TButton", command=self.show_picker)
        b.pack(side="left")
        self.action_buttons["back"] = b
        b.focus_set()

    def confirm_delete(self, session_id: Optional[str]) -> None:
        what = "all saved test sessions" if session_id is None else "this saved test session"
        self._simple_screen("confirm_delete", f"Delete {what}?")
        ttk.Label(self.app.body, text="Deleting removes the data from the app's session file and compacts it. It "
                                      "cannot guarantee physical erasure from the disk (for example on SSDs) or from "
                                      "backups.", wraplength=1000, justify="left").pack(anchor="w", pady=6)
        row = ttk.Frame(self.app.body)
        row.pack(anchor="w", pady=8)
        for key, label, cmd in (("confirm_delete", f"Delete {what}", lambda: self.delete_saved(session_id)),
                                ("cancel", "Cancel", self.show_saved_sessions)):
            b = ttk.Button(row, text=label, style="Nav.TButton", command=cmd)
            b.pack(side="left", padx=(0, 8))
            self.action_buttons[key] = b
        self.action_buttons["cancel"].focus_set()

    def delete_saved(self, session_id: Optional[str]) -> None:
        store = self.session_store
        if store is None:
            self.show_picker()
            return
        try:
            n = store.delete_all() if session_id is None else int(store.delete(session_id))
            message = f"Deleted {n} saved session(s)."
        except SessionStoreError as exc:
            message = str(exc)
        self.show_saved_sessions()
        ttk.Label(self.app.body, text=message).pack(anchor="w")

    def resume_saved(self, session_id: str) -> None:
        store = self.session_store
        if store is None:
            self.show_picker()
            return
        result = store.load(session_id)
        if result.state is not None and not result.read_only:
            self._state = result.state
            self.readonly_result = None
            self.error_text = ""
            self.reassess_question = None
            self.correction_question = None
            self.notice_text = result.message
            self.render()
            return
        self.readonly_result = result
        self._simple_screen("saved_readonly", "Saved test session (read-only)")
        tk.Label(self.app.body, text=result.message, bg="#FFFFFF", fg="#000000", font=self.app.fonts["heading"],
                 anchor="w", justify="left", wraplength=1000, relief="solid", bd=2, padx=8,
                 pady=6).pack(side="top", fill="x", pady=6)
        escalations = recorded_escalations(result.events)
        if escalations:
            tk.Label(self.app.body, text="\u26a0 Escalations recorded in this session: " + ", ".join(escalations),
                     bg="#B00020", fg="#FFFFFF", font=self.app.fonts["banner"], anchor="w", justify="left",
                     padx=8, pady=6, wraplength=1000).pack(side="top", fill="x", pady=(0, 6))
        if result.events:
            ttk.Label(self.app.body, text="Recorded events: " + ", ".join(
                f"{ev.get('seq')}:{ev.get('action')}" for ev in result.events), wraplength=1000,
                justify="left").pack(anchor="w")
        b = ttk.Button(self.app.body, text="Back", style="Nav.TButton", command=self.show_saved_sessions)
        b.pack(anchor="w", pady=8)
        self.action_buttons["back"] = b
        b.focus_set()

    # -- reassessment ------------------------------------------------------------
    def show_reassess_menu(self) -> None:
        if self._state is None or self.evaluation is None:
            return
        app = self.app
        ev = self.evaluation
        app._clear_body()
        self.view = "reassess_menu"
        self.action_buttons = {}
        self._header(f"Reassess: {ev.pathway_title}")
        if ev.escalated and self.escalation_label is not None:
            reasons = "; ".join(ev.escalation_reasons)
            tk.Label(app.body, text=f"\u26a0 {ESCALATION_PREFIX}: {reasons}", bg="#B00020", fg="#FFFFFF",
                     font=app.fonts["banner"], anchor="w", padx=8, pady=6).pack(side="top", fill="x")
        ttk.Label(app.body, text="Which answer has changed?").pack(anchor="w", pady=4)
        first = None
        for qid in self._state.path:
            b = ttk.Button(app.body, text=self._question_prompt(ev, qid), style="Nav.TButton",
                           command=lambda q=qid: self.open_reassess(q))
            b.pack(anchor="w", fill="x", pady=2)
            first = first or b
        cancel = ttk.Button(app.body, text="Cancel", style="Nav.TButton", command=self.render)
        cancel.pack(anchor="w", pady=8)
        self.action_buttons["cancel"] = cancel
        (first or cancel).focus_set()

    def open_reassess(self, question_id: str) -> None:
        self.reassess_question = question_id
        self.render()

    def _render_reassess_form(self, ev: Evaluation) -> None:
        app = self.app
        qid = self.reassess_question
        self.view = "reassess"
        try:
            node = self.engine.pathway(ev.pathway_id, ev.version).nodes[qid]
        except (MenaMedicalError, KeyError):
            self.reassess_question = None
            self.render()
            return
        ttk.Label(app.body, text="Reassess: " + node.prompt, style="Heading.TLabel", wraplength=1000,
                  justify="left").pack(anchor="w", pady=(4, 6))
        options = tuple((o.value, o.label) for o in node.options)
        self._render_answer_controls(app.body, node.answer_type, options, node.allow_unknown, node.minimum,
                                     node.maximum, self.submit_reassess)
        if self.error_text:
            ttk.Label(app.body, text=self.error_text, foreground="#8B0000").pack(anchor="w", pady=4)
        row = ttk.Frame(app.body)
        row.pack(side="top", anchor="w", pady=10)
        b = ttk.Button(row, text="Record changed answer (Enter)", style="Nav.TButton", command=self.submit_reassess)
        b.pack(side="left", padx=(0, 8))
        self.action_buttons["record"] = b
        c = ttk.Button(row, text="Cancel", style="Nav.TButton", command=self.cancel_reassess)
        c.pack(side="left")
        self.action_buttons["cancel"] = c

    def submit_reassess(self) -> None:
        if self.reassess_question is None:
            return
        value, problem = self._read_answer()
        if problem:
            self.error_text = problem
            self.render()
            return
        self.reassess(self.reassess_question, value)

    def cancel_reassess(self) -> None:
        self.reassess_question = None
        self.error_text = ""
        self.render()

    # -- audited correction (engine decides; the UI only requests) -----------------
    def _answered_in_order(self) -> List[str]:
        if self._state is None:
            return []
        ordered = [q for q in self._state.path if q in self._state.answers]
        return ordered + [q for q in self._state.answers if q not in ordered]

    @staticmethod
    def _answer_text(value: Any) -> str:
        if value is True:
            return "Yes"
        if value is False:
            return "No"
        if isinstance(value, str) and value == UNKNOWN:
            return UNKNOWN_LABEL
        return str(value)

    def show_correction_menu(self) -> None:
        if self._state is None or self.evaluation is None:
            return
        app = self.app
        ev = self.evaluation
        app._clear_body()
        app.current_view, app.current_topic = "assessment", None
        self.view = "correct_menu"
        self.action_buttons = {}
        self._header(f"Correct a recorded answer: {ev.pathway_title}")
        self._render_escalation_banner(ev)
        ttk.Label(app.body, text="Which recorded answer was entered wrongly? The original answer is kept in the "
                                 "audit log; the correction is recorded separately and re-evaluated by the engine.",
                  wraplength=1000, justify="left").pack(anchor="w", pady=4)
        first = None
        for qid in self._answered_in_order():
            label = f"{self._question_prompt(ev, qid)}  (recorded: {self._answer_text(self._state.answers[qid])})"
            b = ttk.Button(app.body, text=label, style="Nav.TButton", command=lambda q=qid: self.open_correction(q))
            b.pack(anchor="w", fill="x", pady=2)
            self.action_buttons[f"correct:{qid}"] = b
            first = first or b
        cancel = ttk.Button(app.body, text="Cancel", style="Nav.TButton", command=self.cancel_correction)
        cancel.pack(anchor="w", pady=8)
        self.action_buttons["cancel"] = cancel
        (first or cancel).focus_set()

    def open_correction(self, question_id: str) -> None:
        self.correction_question = question_id
        self.correction_reason_var = None  # each correction needs its own explicit reason
        self.error_text = ""
        self.render()

    def _render_correction_form(self, ev: Evaluation) -> None:
        app = self.app
        qid = self.correction_question
        self.view = "correct"
        try:
            node = self.engine.pathway(ev.pathway_id, ev.version).nodes[qid]
            recorded = self._state.answers[qid]
        except (MenaMedicalError, KeyError):
            self.correction_question = None
            self.render()
            return
        ttk.Label(app.body, text="Correct: " + node.prompt, style="Heading.TLabel", wraplength=1000,
                  justify="left").pack(anchor="w", pady=(4, 2))
        ttk.Label(app.body, text=f"Recorded answer: {self._answer_text(recorded)}").pack(anchor="w")
        options = tuple((o.value, o.label) for o in node.options)
        self._render_answer_controls(app.body, node.answer_type, options, node.allow_unknown, node.minimum,
                                     node.maximum, self.submit_correction)
        self.retract_var = tk.BooleanVar(master=app.root, value=False)
        rcb = ttk.Checkbutton(app.body, text="Withdraw this answer instead (it becomes missing information)",
                              variable=self.retract_var)
        rcb.pack(anchor="w", pady=(2, 4))
        self.action_buttons["retract"] = rcb
        ttk.Label(app.body, text="Reason for the correction (required, choose one):").pack(anchor="w")
        previous_code = self.correction_reason_var.get() if self.correction_reason_var is not None else ""
        self.correction_reason_var = tk.StringVar(master=app.root,
                                                  value=previous_code if previous_code in REASON_CODES else "")
        self.reason_widgets = []
        for code in REASON_CODES:
            rb = ttk.Radiobutton(app.body, text=REASON_LABELS[code], value=code, variable=self.correction_reason_var)
            rb.pack(anchor="w")
            rb.bind("<Return>", lambda e: self.submit_correction())
            self.reason_widgets.append(rb)
            self.action_buttons[f"reason:{code}"] = rb
        ttk.Label(app.body, text=IDENTITY_NOTICE, wraplength=1000, justify="left").pack(anchor="w", pady=(4, 0))
        if self.error_text:
            ttk.Label(app.body, text=self.error_text, foreground="#8B0000").pack(anchor="w", pady=4)
        row = ttk.Frame(app.body)
        row.pack(side="top", anchor="w", pady=10)
        b = ttk.Button(row, text="Record correction (Enter)", style="Nav.TButton", command=self.submit_correction)
        b.pack(side="left", padx=(0, 8))
        self.action_buttons["record_correction"] = b
        c = ttk.Button(row, text="Cancel", style="Nav.TButton", command=self.cancel_correction)
        c.pack(side="left")
        self.action_buttons["cancel"] = c

    def set_correction_reason(self, code: str) -> None:
        """Select one of the structured reason codes (same as clicking its radio button)."""
        if self.correction_reason_var is not None and code in REASON_CODES:
            self.correction_reason_var.set(code)

    def submit_correction(self) -> None:
        if self.correction_question is None or self._state is None:
            return
        reason = self.correction_reason_var.get() if self.correction_reason_var is not None else ""
        if self.retract_var is not None and self.retract_var.get():
            value, problem = RETRACT, None
        else:
            value, problem = self._read_answer()
        if not problem and reason not in REASON_CODES:
            problem = "Choose a reason for the correction."
        if problem:
            self.error_text = problem
            self.render()
            return
        self.request_correction(self.correction_question, value, reason)

    def request_correction(self, question_id: str, value: Any, reason_code: str) -> None:
        """Ask the engine for an audited correction and show its decision."""
        if self._state is None:
            return
        try:
            result = self.engine.request_correction(self._state, question_id, value, reason_code,
                                                   CORRECTION_ACTOR)
        except MenaMedicalError as exc:
            self.error_text = str(exc)
            self.render()
            return
        self._state = result.state
        self._persist()
        self.last_correction = result
        self.correction_question = None
        self.error_text = ""
        parts = [result.message]
        if result.still_active:
            parts.append("Still active: " + ", ".join(result.still_active) + ".")
        if result.newly_triggered:
            parts.append("Newly triggered: " + ", ".join(result.newly_triggered) + ".")
        if result.cleared:
            parts.append("Cleared by the engine after correcting an input error: " + ", ".join(result.cleared) + ".")
        if result.retained:
            parts.append("Kept active by its clearance policy or the chosen reason: "
                         + ", ".join(result.retained) + ".")
        self.notice_text = " ".join(parts)
        self.render()

    def cancel_correction(self) -> None:
        self.correction_question = None
        self.error_text = ""
        self.render()

    # -- reference navigation (offline, by stable id) --------------------------------
    def finding_references(self, ev: Evaluation):
        """[(finding_kind, finding_id, [ReferenceLink...] or None, error)]"""
        repo = self.app.services.repository
        out = []
        for kind, fid in ev.findings:
            if repo is None:
                out.append((kind, fid, None, "Reference content is unavailable in this session."))
                continue
            declared = ev.protocol_ids if kind == "terminal" else ()
            try:
                links = repo.resolve_finding_references(ev.pathway_id, ev.version, kind, fid, tuple(declared))
            except MenaMedicalError:
                out.append((kind, fid, None, "Reference links could not be loaded."))
                continue
            out.append((kind, fid, links, ""))
        return out

    def _render_references(self, ev: Evaluation) -> None:
        self.reference_buttons = []
        self.reference_messages = []
        if not ev.findings:
            return
        app = self.app
        frame = ttk.Frame(app.body)
        frame.pack(side="top", anchor="w", fill="x", pady=(8, 0))
        ttk.Label(frame, text="Linked test references (offline):").pack(anchor="w")
        for kind, fid, links, error in self.finding_references(ev):
            what = "end point" if kind == "terminal" else "test escalation"
            if error:
                msg = f"\u26a0 References for {what} {fid}: {error}"
                self.reference_messages.append(msg)
                ttk.Label(frame, text=msg, wraplength=1000).pack(anchor="w")
                continue
            if not links:
                msg = f"\u26a0 No reference entry is linked to {what} {fid}."
                self.reference_messages.append(msg)
                ttk.Label(frame, text=msg, wraplength=1000).pack(anchor="w")
                continue
            for link in links:
                if link.available:
                    b = ttk.Button(frame, style="Nav.TButton",
                                   text=f"Open reference for {what} {fid}: {link.title} "
                                        f"[{link.reference_id}, protocol {link.expected_protocol_version}]",
                                   command=lambda ln=link: self.show_reference(ln))
                    b.pack(anchor="w", fill="x", pady=1)
                    self.reference_buttons.append(b)
                else:
                    msg = f"\u26a0 Reference {link.reference_id} ({what} {fid}): {link.message}"
                    self.reference_messages.append(msg)
                    ttk.Label(frame, text=msg, wraplength=1000, foreground="#8B0000").pack(anchor="w")

    def show_reference(self, link) -> None:
        """Show one available reference entry. Session state is not touched."""
        if self.evaluation is None or not getattr(link, "available", False):
            return
        app = self.app
        ev = self.evaluation
        app._clear_body()
        app.current_view, app.current_topic = "assessment", None
        self.view = "reference"
        self.current_reference = link
        self.action_buttons = {}
        nav = ttk.Frame(app.body)
        self._header(link.title)
        self._render_escalation_banner(ev)
        tk.Label(app.body, text=REFERENCE_LABEL, bg="#FFF3B0", fg="#000000", font=app.fonts["body"], anchor="w",
                 padx=8, pady=2).pack(side="top", fill="x", pady=(0, 6))
        meta = (f"Reference id {link.reference_id} \u00b7 protocol version {link.expected_protocol_version}"
                f" \u00b7 release {link.release_id} \u00b7 source: {link.source_title or link.source_id or 'none'}"
                f" (revision {link.source_revision or 'n/a'})")
        ttk.Label(app.body, text=meta, style="Small.TLabel", wraplength=1000).pack(anchor="w")
        text = app._text_area()
        text.insert("end", link.body + "\n")
        text.configure(state="disabled")
        self.reference_text = text
        nav.pack(side="top", anchor="w", pady=8)
        back = ttk.Button(nav, text="\u2190 Back to assessment (Backspace)", style="Nav.TButton",
                          command=self.back_from_reference)
        back.pack(side="left")
        back.bind("<BackSpace>", lambda e: self.back_from_reference())
        self.action_buttons["back_to_assessment"] = back
        back.focus_set()

    def back_from_reference(self) -> None:
        self.current_reference = None
        self.render()
