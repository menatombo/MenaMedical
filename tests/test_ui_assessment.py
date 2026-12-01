"""Integration tests: the Tkinter UI driving the deterministic engine through
synthetic (fictional robot / houseplant) pathways. Skipped when Tk is not
available. No clinical content and no inference are involved."""

import ast
import copy
import json
import unittest
from pathlib import Path

from mena_medical.assessment.definition import UNKNOWN
from mena_medical.db.content_admin import withdraw_pathway
from mena_medical.services import AppServices
from tests.helpers import REAL_ROOT, TempAppRoot, robot_definition
from tests.test_gui_smoke import _tk_usable

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")

if _tk_usable():
    import tkinter
    from mena_medical.ui.app import CONTENT_LABEL, DEV_BANNER, MenaMedicalApp
    from mena_medical.ui.assessment_view import ASSESSMENT_LABEL, ESCALATION_PREFIX, FORBIDDEN_REASSURANCE


class EngineSpy:
    """Wraps the real engine and records every state it returns, so tests can
    prove the UI only holds states produced by engine APIs."""

    def __init__(self, engine):
        self._engine = engine
        self.calls = []
        self.returned = []

    def __getattr__(self, name):
        target = getattr(self._engine, name)
        if not callable(target):
            return target

        def wrapper(*args, **kwargs):
            self.calls.append(name)
            result = target(*args, **kwargs)
            if name in ("start", "submit", "reassess", "reset", "restart_on_current",
                        "acknowledge_escalation", "restore"):
                self.returned.append(result)
            elif name == "request_correction":
                self.returned.append(result.state)
            return result
        return wrapper


class NoInference:
    """Inference stand-in that fails the test if anything but availability is used."""

    def __init__(self, real):
        self._real = real
        self.used = []

    def availability(self):
        return self._real.availability()

    def explain(self, request):  # pragma: no cover - must never run
        self.used.append("explain")
        raise AssertionError("the assessment UI must not call inference")

    def shutdown(self):
        self._real.shutdown()


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class UiAssessmentBase(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()
        self.services = AppServices.create(self.tmp.paths())
        self.spy = EngineSpy(self.services.engine)
        self.services.engine = self.spy
        self.no_ai = NoInference(self.services.inference)
        self.services.inference = self.no_ai
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.app = MenaMedicalApp(self.root, self.services)
        self.a = self.app.assessment

    def tearDown(self):
        self.root.destroy()
        self.services.close()
        self.tmp.cleanup()
        self.assertEqual(self.no_ai.used, [])

    # helpers
    def answer(self, value):
        self.a.choose(value)
        self.a.submit()
        self.root.update_idletasks()

    def text(self):
        self.root.update_idletasks()
        return self.a.visible_text()

    def assert_warnings(self, where):
        t = self.text()
        self.assertIn(DEV_BANNER, t, where)
        self.assertIn(CONTENT_LABEL, t, where)
        self.assertIn(ASSESSMENT_LABEL, t, where)
        lower = t.lower()
        for phrase in FORBIDDEN_REASSURANCE:
            self.assertNotIn(phrase, lower, where)

    def assert_state_from_engine(self):
        if self.a.state is not None:
            self.assertIs(self.a.state, self.spy.returned[-1])


class FlowTests(UiAssessmentBase):
    def test_entry_points(self):
        self.app.assessment_button.invoke()
        self.assertEqual(self.a.view, "picker")
        self.assertEqual(len(self.a.pathway_buttons), 2)
        self.app.show_home()
        self.app.key_bindings["<Control-t>"](None)
        self.assertEqual(self.a.view, "picker")
        self.a.pathway_buttons[0].invoke()
        self.assertEqual(self.a.view, "question")

    def test_complete_path_to_ordinary_end(self):
        self.a.start(*ROBOT)
        self.assertIn("Not sure / unknown", self.text())
        self.answer("on")
        self.assertEqual(self.a.evaluation.current_node, "q_beeps")
        self.answer(3)
        self.answer(False)
        self.answer("full")
        ev = self.a.evaluation
        self.assertEqual((self.a.view, ev.current_node), ("terminal", "t_end"))
        t = self.text()
        self.assertIn("End of this pathway", t)
        self.assertIn("not a confirmation", t)
        self.assertNotIn("answer", self.a.action_buttons)
        self.assertIn("reset", self.a.action_buttons)
        self.assert_warnings("terminal")
        self.assert_state_from_engine()
        self.assertEqual(self.spy.calls.count("submit"), 4)

    def test_branching_is_deterministic(self):
        ends = set()
        for _ in range(3):
            self.a.start(*ROBOT)
            self.answer("off")
            ends.add(self.a.evaluation.current_node)
        self.assertEqual(ends, {"t_off"})

    def test_invalid_input_never_advances(self):
        self.a.start(*ROBOT)
        before = self.a.state
        self.a.submit()  # nothing selected
        self.assertIn("Choose one of the options", self.text())
        self.assertIs(self.a.state, before)
        self.answer("on")
        before = self.a.state
        self.a.answer_var.set("abc")
        self.a.submit()
        self.assertIn("Enter a whole number from 0 to 20", self.text())
        self.assertIs(self.a.state, before)
        self.a.answer_var.set("25")
        self.a.submit()
        self.assertIs(self.a.state, before)  # range is enforced by the engine
        self.assertEqual(self.a.evaluation.current_node, "q_beeps")
        self.assertTrue(self.a.error_text)

    def test_unknown_answers_and_missing_information(self):
        self.a.start(*PLANT)
        self.answer(UNKNOWN)
        self.answer(False)
        self.assertEqual(self.a.evaluation.current_node, "t_unsure")
        t = self.text()
        self.assertIn("Missing or unknown information", t)
        self.assertIn("How does the pretend soil feel?", t)
        self.assertIn("Some answers were unknown", t)
        # flag-type escalation on unknown: reported, not escalated
        self.a.start(*ROBOT)
        self.answer("on")
        self.a.unknown_var.set(True)
        self.a.submit()
        self.assertEqual(self.a.evaluation.current_node, "q_glitter")
        self.answer(UNKNOWN)
        self.assertFalse(self.a.evaluation.escalated)
        self.assertIn("Unresolved test checks", self.text())
        self.assertIn("esc_glitter", self.text())

    def test_unknown_can_escalate_when_reviewers_chose_so(self):
        self.a.start(*PLANT)
        self.answer("dry")
        self.answer(UNKNOWN)  # esc_purple: on_unknown = escalate
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIn(ESCALATION_PREFIX, self.text())


class EscalationTests(UiAssessmentBase):
    def test_escalation_banner_persists_across_answers_and_reassessment(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(4)
        self.answer(True)  # glitter -> critical question c_sandbox
        self.assertEqual(self.a.evaluation.current_node, "c_sandbox")
        self.assertIn(ESCALATION_PREFIX, self.text())
        self.assertNotIn("Not sure / unknown", self.text())  # critical question disallows unknown
        self.answer(False)
        self.assertEqual(self.a.evaluation.current_node, "c_end")
        self.assertIn(ESCALATION_PREFIX, self.text())
        # reassessment: change glitter back to False; escalation stays
        self.a.action_buttons["reassess"].invoke()
        self.assertEqual(self.a.view, "reassess_menu")
        self.assertIn(ESCALATION_PREFIX, self.text())
        self.assert_warnings("reassess menu")
        self.a.open_reassess("q_glitter")
        self.assertEqual(self.a.view, "reassess")
        self.assert_warnings("reassess form")
        self.a.choose(False)
        self.a.submit_reassess()
        self.assertTrue(self.a.evaluation.escalated)
        self.assertIn(ESCALATION_PREFIX, self.text())
        self.assertIn("reassess", self.spy.calls)
        self.assertNotIn("clear_escalation", self.spy.calls)
        self.assert_state_from_engine()

    def test_no_ui_control_clears_an_escalation(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        self.assertTrue(self.a.evaluation.escalated)
        labels = " ".join(b.cget("text") for b in self.a.action_buttons.values()).lower()
        self.assertNotIn("clear", labels)
        self.assertFalse(hasattr(self.a, "clear_escalation"))

    def test_reset_starts_fresh_session_and_records_prior_escalation(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        old = self.a.state
        self.app.key_bindings["<Control-r>"](None)
        new = self.a.state
        self.assertNotEqual(new.session_id, old.session_id)
        self.assertFalse(self.a.evaluation.escalated)
        self.assertEqual(self.a.evaluation.current_node, "q_power")
        self.assertEqual(new.audit[-1]["action"], "reset_from")
        self.assertIn("Earlier session had active test escalations: esc_beeps", self.text())
        self.assert_state_from_engine()


class BlockedSessionTests(UiAssessmentBase):
    def test_withdrawn_session_shows_notice_and_only_end_session(self):
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        withdraw_pathway(self.services.conn, *ROBOT, "test withdrawal", "tester")
        self.a.reset()  # any progression attempt is refused by the engine
        self.assertEqual(self.a.view, "blocked")
        self.assertEqual(list(self.a.action_buttons), ["end_session"])
        t = self.text()
        self.assertIn("withdrawn", t)
        self.assertIn(ESCALATION_PREFIX, t)  # escalation preserved
        self.assertNotIn("Not sure / unknown", t)
        self.assert_warnings("blocked")
        self.a.action_buttons["end_session"].invoke()
        self.assertEqual(self.a.view, "ended")
        self.assertIsNone(self.a.state)
        self.assert_warnings("ended")
        self.app.show_assessments()
        listed = [b.cget("text") for b in self.a.pathway_buttons]
        self.assertEqual(len(listed), 1)  # the withdrawn robot pathway is no longer offered
        self.assertIn("houseplant", listed[0].lower())

    def test_superseded_session_offers_only_restart(self):
        from tests.test_content_lifecycle import NEW_VERSION, publish_replacement
        self.a.start(*ROBOT)
        self.answer("on")
        self.answer(16)
        publish_replacement(self.services.conn)
        self.a.render()
        self.assertEqual(self.a.view, "blocked")
        self.assertEqual(list(self.a.action_buttons), ["restart_on_current_release"])
        self.assertIn(ESCALATION_PREFIX, self.text())
        self.a.action_buttons["restart_on_current_release"].invoke()
        self.assertEqual(self.a.state.version, NEW_VERSION)
        self.assertEqual(self.a.view, "question")
        self.assertIn("esc_beeps", self.text())  # prior escalation shown
        self.assert_state_from_engine()
        # the picker lists only the current version
        self.app.show_assessments()
        listed = [b.cget("text") for b in self.a.pathway_buttons]
        self.assertTrue(any(NEW_VERSION in t for t in listed))
        self.assertFalse(any("1.0.0-synthetic)" in t and "robot" in t.lower() for t in listed))


class SafetyTests(UiAssessmentBase):
    def test_warnings_on_every_assessment_view(self):
        self.app.show_assessments()
        self.assert_warnings("picker")
        self.a.start(*ROBOT)
        self.assert_warnings("choice question")
        self.answer("on")
        self.assert_warnings("integer question")
        self.answer(2)
        self.assert_warnings("boolean question")
        self.answer(True)
        self.assert_warnings("critical question")
        self.answer(True)
        self.assert_warnings("critical end")
        self.a.show_reassess_menu()
        self.assert_warnings("reassess menu")
        self.a.open_reassess("q_power")
        self.assert_warnings("reassess form")
        self.a.cancel_reassess()
        self.assert_warnings("after cancel")
        self.a.end_session()
        self.assert_warnings("ended")

    def test_no_clinical_content_can_appear(self):
        conn = self.services.conn
        conn.execute("INSERT INTO content_releases VALUES ('test-clinical-release', 'clinical', 0, 'fake', '0',"
                     " 'candidate', 'now', NULL)")
        d = robot_definition()
        d.update(pathway_id="fake.clinical_gate_test", content_class="clinical", is_synthetic=False,
                 title="FAKE CLINICAL-CLASS GATE TEST")
        conn.execute("INSERT INTO assessment_pathways(pathway_id, version, release_id, content_class, is_synthetic,"
                     " title, start_node_id, review_status, is_withdrawn, definition_json, definition_sha256,"
                     " created_at) VALUES (?, ?, 'test-clinical-release', 'clinical', 0, ?, 'q_power', 'approved',"
                     " 0, ?, 'x', 'now')", (d["pathway_id"], d["version"], d["title"], json.dumps(d)))
        self.app.show_assessments()
        listed = [b.cget("text") for b in self.a.pathway_buttons]
        self.assertEqual(len(listed), 2)
        self.assertTrue(all(t.startswith("[SYNTHETIC]") for t in listed))
        self.a.start("fake.clinical_gate_test", d["version"])
        self.assertIsNone(self.a.state)
        self.assertNotIn("start", self.spy.calls)
        self.assertNotIn("FAKE CLINICAL", self.text())
        # Every prompt shown during a full run is marked synthetic.
        self.a.start(*ROBOT)
        for v in ("on", 1, False, "low"):
            self.assertTrue(self.a.evaluation.prompt.startswith("[SYNTHETIC]"))
            self.assertTrue(self.a.evaluation.is_synthetic)
            self.answer(v)
        self.assertTrue(self.a.evaluation.prompt.startswith("[SYNTHETIC]"))

    def test_ai_stays_unavailable_and_unused(self):
        self.assertIn("unavailable", self.app.ai_label.cget("text"))
        self.a.start(*ROBOT)
        for v in ("on", 16):
            self.answer(v)
        self.a.reset()
        self.assertEqual(self.no_ai.used, [])
        src = (REAL_ROOT / "mena_medical" / "ui" / "assessment_view.py").read_text(encoding="utf-8")
        self.assertNotIn("inference", src.split('"""', 2)[2])  # no use outside the module docstring

    def test_keyboard_access(self):
        bound = self.root.bind()
        for seq in ("<Control-Key-t>", "<Control-Key-r>", "<Key-Escape>"):
            self.assertIn(seq, bound)
        self.a.start(*ROBOT)
        rb = self.a.option_widgets[0]
        for seq in ("<Key-Return>", "<Key-Down>", "<Key-Up>", "1", "4", "<Key-space>"):
            self.assertIn(seq, rb.bind())
        # Withdrawn windows receive no synthetic key events, so call the bound handlers' targets.
        self.a.choose_index(1)
        self.assertEqual(self.a.answer_var.get(), "1")
        self.a.submit()
        self.assertEqual(self.a.evaluation.current_node, "t_off")
        self.assertIn("reset", self.a.action_buttons)
        self.app.key_bindings["<Escape>"](None)
        self.assertEqual(self.app.current_view, "home")

    def test_ui_never_mutates_state_directly(self):
        """Static check: the assessment view never assigns into state objects."""
        path = REAL_ROOT / "mena_medical" / "ui" / "assessment_view.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        offenders = []

        def rooted_in_state(node):
            while isinstance(node, (ast.Attribute, ast.Subscript)):
                if isinstance(node, ast.Attribute) and node.attr in ("_state", "state") and \
                        isinstance(node.value, ast.Name) and node.value.id == "self":
                    return True
                node = node.value
            return False

        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for t in targets:
                if isinstance(t, (ast.Attribute, ast.Subscript)) and rooted_in_state(t) and not (
                        isinstance(t, ast.Attribute) and t.attr == "_state"):
                    offenders.append(ast.dump(t))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                    node.func.attr in ("append", "remove", "update", "pop", "clear", "extend", "__setitem__") \
                    and rooted_in_state(node.func.value):
                offenders.append(ast.dump(node.func))
        self.assertEqual(offenders, [])
        # Runtime check: every state the UI holds came from an engine API.
        self.a.start(*PLANT)
        self.assert_state_from_engine()
        snapshot = copy.deepcopy(self.a.state)
        self.a.choose("damp")
        self.a.render()
        self.assertEqual(self.a.state, snapshot)  # selecting/rendering changes nothing
        self.a.submit()
        self.assert_state_from_engine()


if __name__ == "__main__":
    unittest.main()
