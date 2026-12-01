"""UI tests for acknowledgment, reason codes, identity wording and the
consent-gated session persistence screens. Synthetic, nonmedical content only."""

import json
import unittest

from mena_medical.services import AppServices
from tests.helpers import simulate_missing_reference
from tests.test_gui_smoke import _tk_usable
from tests.test_ui_assessment import PLANT, ROBOT, EngineSpy, NoInference, UiAssessmentBase

if _tk_usable():
    import tkinter
    from tkinter import ttk
    from mena_medical.assessment.audit import IDENTITY_NOTICE, REASON_CODES, REASON_LABELS
    from mena_medical.ui.app import CONTENT_LABEL, DEV_BANNER, MenaMedicalApp
    from mena_medical.ui.assessment_view import (ACKNOWLEDGED_SUFFIX, ESCALATION_PREFIX, PERSISTENCE_OFF_NOTICE,
                                                 PERSISTENCE_ON_NOTICE, SESSION_ONLY_NOTICE)


def _widgets(root):
    out = [root]
    for c in root.winfo_children():
        out.extend(_widgets(c))
    return out


class AcknowledgeAndReasonUiTests(UiAssessmentBase):
    def escalate(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        self.assertTrue(self.a.evaluation.escalated)

    def test_acknowledge_keeps_banner_and_escalation(self):
        self.escalate()
        self.a.action_buttons["acknowledge"].invoke()
        self.assertIn("acknowledge_escalation", self.spy.calls)
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIsNotNone(self.a.escalation_label)
        t = self.text()
        self.assertIn(ESCALATION_PREFIX, t)
        self.assertIn(ACKNOWLEDGED_SUFFIX, t)
        self.assertIn(IDENTITY_NOTICE, t)
        self.assertNotIn("acknowledge", self.a.action_buttons)  # nothing left to acknowledge
        self.assert_state_from_engine()
        self.assert_warnings("after acknowledgment")
        for name in ("resolve_escalation", "dismiss_escalation"):
            self.assertNotIn(name, self.spy.calls)

    def test_correction_form_uses_reason_codes_only(self):
        self.escalate()
        self.a.action_buttons["correct"].invoke()
        self.a.action_buttons["correct:q_beeps"].invoke()
        entries = [w for w in _widgets(self.root) if isinstance(w, (ttk.Entry, tkinter.Entry, tkinter.Text))
                   and not isinstance(w, ttk.Spinbox)]
        # the only text input allowed is the numeric answer control, never a free-text reason
        self.assertLessEqual(len(entries), 1)
        self.assertEqual([str(w.cget("value")) for w in self.a.reason_widgets], list(REASON_CODES))
        t = self.text()
        for code in REASON_CODES:
            self.assertIn(REASON_LABELS[code], t)
        self.assertIn(IDENTITY_NOTICE, t)
        self.assertFalse(hasattr(self.a, "reason_entry"))

    def test_non_erroneous_reason_keeps_escalation_in_ui(self):
        self.escalate()
        self.a.action_buttons["correct"].invoke()
        self.a.action_buttons["correct:q_beeps"].invoke()
        self.a.choose(3)
        self.a.reason_widgets[REASON_CODES.index("changed_circumstances")].invoke()
        self.a.action_buttons["record_correction"].invoke()
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIn("Kept active", self.text())

    def test_missing_reference_keeps_banner(self):
        for rid in ("synthetic.protocol.robot_beeps", "synthetic.protocol.robot_escalation"):
            simulate_missing_reference(self.services.conn, rid)
        self.escalate()
        self.assertIsNotNone(self.a.escalation_label)
        self.assertIn(ESCALATION_PREFIX, self.text())
        self.assertTrue(any("not found" in m for m in self.a.reference_messages))

    def test_default_picker_is_session_only(self):
        self.a.show_picker()
        self.assertIn(SESSION_ONLY_NOTICE, self.text())
        self.assertEqual(self.a.persistence_buttons, {})
        self.assertFalse(self.services.paths.session_database_file.exists())
        self.escalate()
        self.assertFalse(self.services.paths.session_database_file.exists())


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class PersistenceUiTests(UiAssessmentBase):
    def setUp(self):
        from tests.helpers import TempAppRoot
        self.tmp = TempAppRoot()
        (self.tmp.root / "config" / "settings.local.json").write_text(
            json.dumps({"session_persistence_enabled": True}), encoding="utf-8")
        self.services = AppServices.create(self.tmp.paths())
        self.spy = EngineSpy(self.services.engine)
        self.services.engine = self.spy
        self.no_ai = NoInference(self.services.inference)
        self.services.inference = self.no_ai
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.app = MenaMedicalApp(self.root, self.services)
        self.a = self.app.assessment
        self.db = self.services.paths.session_database_file

    def opt_in(self):
        self.a.show_picker()
        self.assertIn(PERSISTENCE_OFF_NOTICE, self.text())
        self.assertEqual(self.a.persistence_buttons, {})  # no in-session opt-in
        dlg = self.app.request_persistence_consent()
        t = dlg.visible_text()
        for needed in ("not encrypted", "physical erasure", IDENTITY_NOTICE, DEV_BANNER, CONTENT_LABEL):
            self.assertIn(needed, t)
        self.assertFalse(self.db.exists())  # nothing written before consent
        dlg.accept_button.invoke()
        self.assertEqual(dlg.result, "accepted")
        self.assertTrue(self.db.exists())
        self.a.show_picker()
        self.assertIn(PERSISTENCE_ON_NOTICE, self.text())

    def test_decline_keeps_session_only(self):
        dlg = self.app.request_persistence_consent()
        dlg.decline_button.invoke()
        self.assertEqual(dlg.result, "declined")
        self.assertFalse(self.db.exists())
        self.assertIsNone(self.services.session_store)

    def test_opt_in_autosave_resume_and_delete(self):
        self.opt_in()
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        sid = self.a.state.session_id
        store = self.services.session_store
        self.assertEqual([s.session_id for s in store.list_sessions()], [sid])
        self.a.action_buttons["acknowledge"].invoke()
        self.a.end_session()
        self.assertIsNone(self.a.state)
        self.a.show_picker()
        self.a.persistence_buttons["saved"].invoke()
        self.assertEqual(self.a.view, "saved_sessions")
        self.assertIn("ESCALATION RECORDED", self.text())
        self.a.action_buttons[f"resume:{sid}"].invoke()
        self.assertEqual(self.a.state.session_id, sid)
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIn(ACKNOWLEDGED_SUFFIX, self.text())
        self.assert_state_from_engine()
        self.assert_warnings("resumed session")
        # delete one (with confirmation)
        self.a.show_picker()
        self.a.persistence_buttons["saved"].invoke()
        self.a.action_buttons[f"delete:{sid}"].invoke()
        self.assertEqual(self.a.view, "confirm_delete")
        self.assertIn("physical erasure", self.text())
        self.a.action_buttons["confirm_delete"].invoke()
        self.assertEqual(store.list_sessions(), [])

    def test_delete_all_and_read_only_mismatch_view(self):
        self.opt_in()
        for _ in range(2):
            self.a.start(*PLANT)
            self.answer("soggy")
        self.services.conn.execute("UPDATE assessment_pathways SET definition_sha256 = 'changed' "
                                   "WHERE pathway_id = ?", (PLANT[0],))
        store = self.services.session_store
        sid = store.list_sessions()[0].session_id
        self.a.end_session()
        self.a.show_picker()
        self.a.persistence_buttons["saved"].invoke()
        self.a.action_buttons[f"resume:{sid}"].invoke()
        self.assertEqual(self.a.view, "saved_readonly")
        self.assertIsNone(self.a.state)
        t = self.text()
        self.assertIn("read-only", t)
        self.assertIn("esc_soggy", t)  # escalation history still visible
        self.a.action_buttons["back"].invoke()
        self.a.action_buttons["delete_all"].invoke()
        self.a.action_buttons["confirm_delete"].invoke()
        self.assertEqual(store.list_sessions(), [])

    def test_save_failure_keeps_session_and_reports(self):
        self.opt_in()
        self.a.start(*ROBOT)
        self.answer("on")
        store = self.services.session_store

        def broken(state):
            from mena_medical.errors import SessionStoreError
            raise SessionStoreError("simulated disk full.")
        store.save = broken
        self.answer(16)
        self.assertTrue(self.a.evaluation.escalated)
        self.assertEqual(self.a.state.current_node, "c_end")
        self.assertIn("could not be saved", self.text())
        self.assertIn("in memory only", self.text())

    def test_stop_saving(self):
        self.opt_in()
        self.a.persistence_buttons["stop"].invoke()
        self.assertIsNone(self.services.session_store)
        self.assertIn(PERSISTENCE_OFF_NOTICE, self.text())


if __name__ == "__main__":
    unittest.main()
