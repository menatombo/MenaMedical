"""UI tests for the audited correction flow and offline reference navigation.
The UI may only request corrections and display engine results; it never
clears an escalation. Synthetic, nonmedical content only.

Adjusted in round 2: the free-text reason field became structured reason-code
radio buttons, and the missing-reference case is simulated after a validated
load (the shipped link package must be complete to load)."""

import unittest

from mena_medical.assessment.definition import UNKNOWN
from mena_medical.db.content_admin import withdraw_pathway
from tests.helpers import simulate_missing_reference
from tests.test_gui_smoke import _tk_usable
from tests.test_ui_assessment import PLANT, ROBOT, UiAssessmentBase

if _tk_usable():
    from tkinter import ttk
    from mena_medical.ui.assessment_view import REFERENCE_LABEL


class CorrectionUiTests(UiAssessmentBase):
    def escalate_both(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        self.a.reassess("q_glitter", True)
        self.assertTrue(self.a.evaluation.escalated)

    def correct_via_form(self, qid, value, reason="accidental_selection", retract=False):
        self.a.action_buttons["correct"].invoke()
        self.assertEqual(self.a.view, "correct_menu")
        self.assert_warnings("correction menu")
        self.a.action_buttons[f"correct:{qid}"].invoke()
        self.assertEqual(self.a.view, "correct")
        self.assert_warnings("correction form")
        if retract:
            self.a.retract_var.set(True)
        else:
            self.a.choose(value)
        if reason is not None:
            self.a.set_correction_reason(reason)
        self.a.action_buttons["record_correction"].invoke()
        self.root.update_idletasks()

    def test_keyboard_reachable_correction_flow(self):
        self.escalate_both()
        self.correct_via_form("q_beeps", 3)
        self.assertIn("request_correction", self.spy.calls)
        self.assert_state_from_engine()
        self.assertTrue(self.a.evaluation.escalated)  # esc_glitter still applies
        self.assertIsNotNone(self.a.escalation_label)
        self.assertIn("escalation stays active", self.text())
        self.correct_via_form("q_glitter", False)
        self.assertFalse(self.a.evaluation.escalated)
        self.assertIsNone(self.a.escalation_label)
        self.assertNotIn("clear_escalation", self.spy.calls)
        self.assert_warnings("after correction")

    def test_ui_never_dismisses_escalation(self):
        self.escalate_both()
        self.correct_via_form("q_glitter", UNKNOWN)
        self.assertTrue(self.a.evaluation.escalated)
        self.assertNotIn("clear_escalation", self.spy.calls)
        self.assertFalse(hasattr(self.a, "clear_escalation"))
        self.assertFalse(hasattr(self.a, "dismiss_escalation"))

    def test_reason_required_and_nothing_sent(self):
        self.escalate_both()
        n = len(self.spy.calls)
        self.correct_via_form("q_beeps", 3, reason=None)
        self.assertEqual(self.a.view, "correct")
        self.assertIn("Choose a reason", self.text())
        self.assertNotIn("request_correction", self.spy.calls[n:])
        self.a.set_correction_reason("free text is not a code")  # ignored: only listed codes can be chosen
        self.a.action_buttons["record_correction"].invoke()
        self.assertNotIn("request_correction", self.spy.calls[n:])

    def test_retraction_keeps_escalation(self):
        self.escalate_both()
        self.correct_via_form("q_beeps", None, retract=True)
        self.assertTrue(self.a.evaluation.escalated)
        self.assertNotIn("q_beeps", self.a.state.answers)

    def test_failed_reevaluation_keeps_banner(self):
        self.escalate_both()
        real = self.spy._engine

        def boom(*a, **k):
            raise RuntimeError("simulated")
        real._newly_triggered = boom
        try:
            self.correct_via_form("q_beeps", 3)
        finally:
            del real._newly_triggered
        self.assertEqual(self.a.last_correction.outcome, "failed")
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIsNotNone(self.a.escalation_label)
        self.assertIn("Nothing was changed", self.text())

    def test_cancel_returns_to_same_state(self):
        self.escalate_both()
        before = self.a.state
        self.a.action_buttons["correct"].invoke()
        self.a.action_buttons["cancel"].invoke()
        self.assertIs(self.a.state, before)

    def test_withdrawn_content_offers_no_correction(self):
        self.escalate_both()
        withdraw_pathway(self.services.conn, *ROBOT, "pretend withdrawal", "test")
        self.a.render()
        self.assertEqual(self.a.view, "blocked")
        self.assertNotIn("correct", self.a.action_buttons)
        self.assertTrue(self.a.evaluation.escalated)


class ReferenceUiTests(UiAssessmentBase):
    def test_terminal_reference_preserves_state(self):
        self.a.start(*ROBOT)
        for v in ("on", 3, False, "full"):
            self.answer(v)
        self.assertEqual(self.a.evaluation.current_node, "t_end")
        self.assertEqual(len(self.a.reference_buttons), 1)
        before, before_dict = self.a.state, self.a.state.to_dict()
        self.a.reference_buttons[0].invoke()
        self.assertEqual(self.a.view, "reference")
        t = self.text()
        self.assertIn(REFERENCE_LABEL, t)
        self.assertIn("synthetic.protocol.robot_end", t)
        self.assertIn("protocol version 1.0.0-synthetic", t)
        self.assertIn("SYNTHETIC TEST FIXTURE", self.a.reference_text.get("1.0", "end"))
        self.assert_warnings("reference view")
        self.a.action_buttons["back_to_assessment"].invoke()
        self.assertIs(self.a.state, before)
        self.assertEqual(self.a.state.to_dict(), before_dict)
        self.assertEqual(self.a.evaluation.current_node, "t_end")

    def test_escalation_references_keep_banner(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        self.assertGreaterEqual(len(self.a.reference_buttons), 2)  # esc_beeps + c_end
        self.a.reference_buttons[0].invoke()
        self.assertIsNotNone(self.a.escalation_label)
        self.assertEqual(self.a.view, "reference")
        self.a.back_from_reference()
        self.assertTrue(self.a.evaluation.escalated)

    def test_home_and_resume_keep_session(self):
        self.a.start(*ROBOT)
        self.answer("on")
        before = self.a.state
        self.app.key_bindings["<Escape>"](None)
        self.app.key_bindings["<Control-t>"](None)
        self.assertIsNotNone(self.a.resume_button)
        self.a.resume_button.invoke()
        self.assertIs(self.a.state, before)
        self.assertEqual(self.a.evaluation.current_node, "q_beeps")

    def test_missing_reference_message(self):
        simulate_missing_reference(self.services.conn, "synthetic.protocol.plant_unsure")
        self.a.start(*PLANT)
        self.answer(UNKNOWN)
        self.answer(False)
        self.assertEqual(self.a.evaluation.current_node, "t_unsure")
        self.assertEqual(self.a.reference_buttons, [])
        self.assertTrue(any("not found" in m for m in self.a.reference_messages))
        self.assertIn("synthetic.protocol.plant_unsure", self.text())

    def test_incompatible_and_withdrawn_messages(self):
        conn = self.services.conn
        conn.execute("UPDATE protocol_references SET protocol_version = '9.9.9-synthetic' "
                     "WHERE reference_id = 'synthetic.protocol.robot_off'")
        conn.execute("UPDATE protocol_references SET is_withdrawn = 1, review_status = 'withdrawn' "
                     "WHERE reference_id = 'synthetic.protocol.robot_end'")
        self.a.start(*ROBOT)
        self.answer("off")
        self.assertTrue(any("Incompatible" in m for m in self.a.reference_messages))
        self.assertEqual(self.a.reference_buttons, [])
        self.a.reset()
        for v in ("on", 3, False, "full"):
            self.answer(v)
        self.assertTrue(any("withdrawn" in m for m in self.a.reference_messages))
        self.assertNotIn("paper-comet", self.text())

    def test_reference_buttons_are_keyboard_focusable(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        for b in self.a.reference_buttons:
            self.assertIsInstance(b, ttk.Button)
            self.assertNotEqual(str(b.cget("takefocus")), "0")
        self.a.reference_buttons[0].invoke()
        back = self.a.action_buttons["back_to_assessment"]
        self.assertTrue(back.bind("<BackSpace>"))


if __name__ == "__main__":
    unittest.main()
