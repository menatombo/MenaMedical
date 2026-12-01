"""QA pass: keyboard-only walkthroughs of every screen (including the startup
consent dialog) and a warning check on every screen and dialog.

The window is mapped off-screen so real key events (Tab, Return, Space,
digits, Escape, Ctrl+T) are delivered. For each screen the test checks that a
widget has keyboard focus, that every enabled interactive widget is reachable
with Tab from that focus, and that the development banner (and, on content
screens, the synthetic-content and fictional-pathway labels) is visible.
Synthetic content only."""

import json
import unittest

from mena_medical.services import AppServices
from tests.helpers import TempAppRoot, simulate_missing_reference
from tests.test_gui_smoke import _tk_usable

if _tk_usable():
    import tkinter
    from tkinter import ttk
    from mena_medical.ui.app import CONTENT_LABEL, DEV_BANNER, MenaMedicalApp
    from mena_medical.ui.assessment_view import ASSESSMENT_LABEL, FORBIDDEN_REASSURANCE

PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
INTERACTIVE = ()
if _tk_usable():
    INTERACTIVE = (ttk.Button, ttk.Entry, ttk.Spinbox, ttk.Radiobutton, ttk.Checkbutton, tkinter.Listbox)


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class KeyboardWalkthroughTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        (self.tmp.root / "config" / "settings.local.json").write_text(
            json.dumps({"session_persistence_enabled": True}), encoding="utf-8")
        self.svc = AppServices.create(self.tmp.paths())
        self.root = tkinter.Tk()
        self.root.geometry("1100x760+-4000+-4000")  # mapped, but off-screen
        self.screens = []

    def tearDown(self):
        self.root.destroy()
        self.svc.close()
        self.tmp.cleanup()

    # -- helpers ------------------------------------------------------------------------
    def launch(self, consent=False):
        self.app = MenaMedicalApp(self.root, self.svc, request_consent=consent)
        self.a = self.app.assessment
        self.root.update()
        return self.app

    def focused(self, top=None):
        self.root.update()
        top = top or self.root
        w = self.root.focus_get()
        if w is None:  # no window-manager focus: use the widget Tk will focus in this toplevel
            name = top.focus_lastfor()
            w = self.root.nametowidget(str(name)) if name else None
        return w

    def press(self, sequence, widget=None):
        widget = widget or self.focused()
        self.assertIsNotNone(widget, f"no focused widget for {sequence}")
        widget.focus_force()
        self.root.update()
        widget.event_generate(sequence)
        self.root.update()

    def interactive(self, parent):
        out = []

        def walk(w):
            # Every *placed* widget counts, mapped or not: a widget clipped off the
            # bottom of the window is unmapped and Tab skips it, which is a defect.
            if isinstance(w, INTERACTIVE) and w.winfo_manager():
                try:
                    disabled = "disabled" in w.state()
                except (AttributeError, tkinter.TclError):
                    disabled = str(w.cget("state")) == "disabled"
                if not disabled:
                    out.append(w)
            for c in w.winfo_children():
                walk(c)
        walk(parent)
        return out

    def tab_cycle(self, start):
        seen, w = [], start
        for _ in range(400):
            seen.append(str(w))
            nxt = w.tk_focusNext()
            if nxt is None:
                break
            w = self.root.nametowidget(str(nxt))
            if str(w) == str(start):
                break
        return set(seen)

    def check_screen(self, name, content=True, assessment=False, top=None):
        self.root.update()
        top = top or self.root
        focus = self.focused(top)
        self.assertIsNotNone(focus, f"{name}: nothing has keyboard focus")
        reachable = self.tab_cycle(focus)
        for w in self.interactive(top):
            self.assertIn(str(w), reachable, f"{name}: {w.winfo_class()} '{self._text(w)}' not reachable by Tab")
        text = self.text(top)
        self.assertIn(DEV_BANNER, text, name)
        if content:
            self.assertIn(CONTENT_LABEL, text, name)
        if assessment:
            self.assertIn(ASSESSMENT_LABEL, text, name)
            for phrase in FORBIDDEN_REASSURANCE:
                self.assertNotIn(phrase, text.lower(), name)
        self.screens.append(name)

    @staticmethod
    def _text(w):
        try:
            return w.cget("text")
        except tkinter.TclError:
            return ""

    def text(self, top=None):
        out = []

        def walk(w):
            t = self._text(w)
            if t:
                out.append(str(t))
            for c in w.winfo_children():
                walk(c)
        walk(top or self.root)
        return "\n".join(out)

    def tab_to(self, predicate, top=None):
        w = self.focused(top)
        visited = []
        for _ in range(200):
            if predicate(w):
                return w
            visited.append(f"{w.winfo_class()}:{self._text(w)}")
            self.press("<Tab>", w)
            w = self.focused(top)
        self.fail(f"target not reachable by Tab; visited {visited[:30]}")

    # -- walkthroughs --------------------------------------------------------------------
    def test_consent_dialog_keyboard_only(self):
        self.launch(consent=True)
        dlg = self.app.consent_dialog
        self.assertIsNotNone(dlg)
        self.check_screen("consent dialog", top=dlg.top)
        self.assertEqual(str(self.focused(dlg.top)), str(dlg.decline_button))
        # Tab reaches Accept, Shift+Tab returns to Decline, Enter on Decline declines.
        self.press("<Tab>", dlg.decline_button)
        self.assertEqual(str(self.focused(dlg.top)), str(dlg.accept_button))
        self.press("<Return>", dlg.decline_button)
        self.assertEqual(dlg.result, "declined")
        self.assertFalse(self.svc.paths.session_database_file.exists())
        self.check_screen("home after consent", content=False)

    def test_reference_and_search_screens_keyboard_only(self):
        self.launch()
        self.check_screen("home", content=False)
        first_tile = self.focused()
        self.assertIn(first_tile, self.app.tile_buttons)
        self.press("<Return>", first_tile)
        self.assertEqual(self.app.current_view, "topic")
        self.check_screen("topic")
        self.press("<Escape>")
        self.assertEqual(self.app.current_view, "home")
        self.press("<Control-f>")
        entry = self.focused()
        self.assertIs(entry, self.app.search_entry)
        entry.insert(0, "amber")
        self.press("<Return>", entry)
        self.check_screen("search results")
        self.press("<Escape>")
        self.assertEqual(self.app.current_view, "home")

    def test_assessment_screens_keyboard_only(self):
        self.launch()
        self.press("<Control-t>")
        self.assertEqual(self.a.view, "picker")
        self.check_screen("picker", assessment=True)
        plant_button = self.tab_to(lambda w: "houseplant" in self._text(w).lower())
        self.press("<Return>", plant_button)
        self.assertEqual(self.a.view, "question")
        self.check_screen("choice question", assessment=True)
        soggy = next(i for i, (label, value) in enumerate(self.a.option_values) if value == "soggy")
        self.press(f"<Key-{soggy + 1}>")
        self.press("<Return>")
        self.assertTrue(self.a.evaluation.escalated)
        self.check_screen("escalated step", assessment=True)
        ack = self.tab_to(lambda w: w is self.a.action_buttons.get("acknowledge"))
        self.press("<space>", ack)
        self.assertTrue(self.a.evaluation.escalated)  # acknowledgment never clears
        self.check_screen("acknowledged", assessment=True)
        # correction menu and form, keyboard only
        correct = self.tab_to(lambda w: w is self.a.action_buttons.get("correct"))
        self.press("<Return>", correct)
        self.check_screen("correction menu", assessment=True)
        self.press("<Return>")  # focus starts on the first answered question
        self.check_screen("correction form", assessment=True)
        cancel = self.tab_to(lambda w: w is self.a.action_buttons.get("cancel"))
        self.press("<Return>", cancel)
        self.assertTrue(self.a.state.escalated)
        # Escape goes home; Ctrl+T and "Return to the current test session" resume it unchanged
        before = self.a.state
        self.press("<Escape>")
        self.assertEqual(self.app.current_view, "home")
        self.press("<Control-t>")
        self.press("<Return>", self.a.resume_button)
        self.assertIs(self.a.state, before)
        # reassess menu and form
        reassess = self.tab_to(lambda w: w is self.a.action_buttons.get("reassess"))
        self.press("<Return>", reassess)
        self.check_screen("reassess menu", assessment=True)
        self.press("<Return>")
        self.check_screen("reassess form", assessment=True)
        cancel = self.tab_to(lambda w: w is self.a.action_buttons.get("cancel"))
        self.press("<Return>", cancel)
        # linked reference view and back
        if self.a.reference_buttons:
            ref = self.tab_to(lambda w: w in self.a.reference_buttons)
            self.press("<Return>", ref)
            self.check_screen("reference view", assessment=False)
            self.press("<Return>")  # focus is on "Back to assessment"
            self.assertTrue(self.a.state.escalated)
        # integer question on the robot pathway
        self.press("<Control-t>")
        robot_button = self.tab_to(lambda w: "robot" in self._text(w).lower())
        self.press("<Return>", robot_button)
        on = next(i for i, (label, value) in enumerate(self.a.option_values) if value == "on")
        self.press(f"<Key-{on + 1}>")
        self.press("<Return>")
        self.check_screen("integer question", assessment=True)
        self.assertIs(self.focused(), self.a.answer_widget)
        self.a.answer_widget.insert(0, "16")
        self.press("<Return>", self.a.answer_widget)
        self.assertTrue(self.a.evaluation.escalated)
        self.press("<Control-r>")
        self.check_screen("after reset", assessment=True)

    def test_session_screens_keyboard_only(self):
        self.launch(consent=True)
        dlg = self.app.consent_dialog
        self.press("<Tab>", dlg.decline_button)
        self.press("<space>", dlg.accept_button)
        self.assertEqual(dlg.result, "accepted")
        self.a.start(*PLANT)
        self.a.choose("soggy")
        self.a.submit()
        self.a.end_session()
        self.press("<Control-t>", self.app.back_button)
        self.check_screen("picker with saving on", assessment=True)
        saved = self.tab_to(lambda w: w is self.a.persistence_buttons.get("saved"))
        self.press("<Return>", saved)
        self.check_screen("saved sessions", assessment=True)
        sid = self.svc.session_store.list_sessions()[0].session_id
        delete = self.tab_to(lambda w: w is self.a.action_buttons.get(f"delete:{sid}"))
        self.press("<Return>", delete)
        self.check_screen("confirm delete", assessment=True)
        self.assertEqual(str(self.focused()), str(self.a.action_buttons["cancel"]))  # safe default
        self.press("<Return>")
        self.assertEqual(self.a.view, "saved_sessions")
        # read-only view after a protocol change
        self.svc.conn.execute("UPDATE assessment_pathways SET definition_sha256 = 'changed' WHERE pathway_id = ?",
                              (PLANT[0],))
        resume = self.tab_to(lambda w: w is self.a.action_buttons.get(f"resume:{sid}"))
        self.press("<Return>", resume)
        self.assertEqual(self.a.view, "saved_readonly")
        self.check_screen("saved read-only", assessment=True)

    def test_blocked_and_unavailable_screens(self):
        self.launch()
        self.a.start(*ROBOT)
        from mena_medical.db.content_admin import withdraw_pathway
        withdraw_pathway(self.svc.conn, *ROBOT, "pretend withdrawal", "qa test")
        self.a.render()
        self.assertEqual(self.a.view, "blocked")
        self.check_screen("blocked (withdrawn)", assessment=True)
        self.a.end_session()
        self.check_screen("ended", assessment=True)

    def test_missing_reference_screen(self):
        self.launch()
        for rid in ("synthetic.protocol.robot_beeps", "synthetic.protocol.robot_escalation"):
            simulate_missing_reference(self.svc.conn, rid)
        self.a.start(*ROBOT)
        self.a.choose("on")
        self.a.submit()
        self.a.choose(16)
        self.a.submit()
        self.assertTrue(any("not found" in m for m in self.a.reference_messages))
        self.check_screen("missing reference", assessment=True)
        self.assertTrue(self.a.evaluation.escalated)


if __name__ == "__main__":
    unittest.main()
