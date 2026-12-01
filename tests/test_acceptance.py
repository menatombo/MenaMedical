"""Acceptance tests (regression and acceptance criteria). Synthetic content only.

* Assessment decisions are deterministic.
* No AI inference is needed to run an assessment.
* Escalation authority stays inside the engine.
* Unknown information is never silently treated as reassuring.
* Every screen keeps its development and fictional-content warnings.
* Keyboard accessibility is intact.
* The application works without internet access.
"""

import ast
import itertools
import socket
import subprocess
import sys
import unittest
from pathlib import Path

from mena_medical.assessment.definition import UNKNOWN, Truth, parse_pathway
from mena_medical.assessment.engine import AssessmentEngine
from mena_medical.services import AppServices
from tests.helpers import REAL_ROOT, TempAppRoot, operator, plant_definition, robot_definition
from tests.test_gui_smoke import _tk_usable

PKG = REAL_ROOT / "mena_medical"
ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
REASSURING = ("all clear", "you are safe", "you're safe", "no action needed", "nothing to worry", "you are fine",
              "you're fine", "safe to", "normal")


def engine():
    ps = {(p.pathway_id, p.version): p for p in (parse_pathway(robot_definition()), parse_pathway(plant_definition()))}
    return AssessmentEngine(lambda a, b: ps[(a, b)])


def scrub(state):
    d = state.to_dict()
    d["session_id"] = "-"
    for ev in d["audit"]:
        ev["at"] = "-"
    return d


def script(e):
    s = e.start(*ROBOT)
    s = e.submit(s, "q_power", "on")
    s = e.submit(s, "q_beeps", 16)
    s = e.reassess(s, {"q_glitter": True})
    s = e.request_correction(s, "q_beeps", 3, "accidental_selection", operator()).state
    s = e.acknowledge_escalation(s, "esc_glitter", operator())
    s = e.request_correction(s, "q_glitter", UNKNOWN, "misunderstood_question", operator()).state
    s = e.request_correction(s, "q_glitter", False, "incorrect_information", operator()).state
    return s


class DeterminismTests(unittest.TestCase):
    def test_same_inputs_same_decisions(self):
        a, b = script(engine()), script(engine())
        self.assertEqual(scrub(a), scrub(b))
        ea, eb = engine().evaluate(a), engine().evaluate(b)
        self.assertEqual(ea, eb)

    def test_exhaustive_robot_answers_are_stable(self):
        values = {"q_power": ["on", "off", "flickering", UNKNOWN], "q_beeps": [0, 14, 15, 20, UNKNOWN],
                  "q_glitter": [True, False, UNKNOWN], "q_oil": ["full", "low", "empty", UNKNOWN]}
        e1, e2 = engine(), engine()
        for combo in itertools.product(*values.values()):
            answers = dict(zip(values, combo))
            outs = []
            for e in (e1, e2):
                s = e.start(*ROBOT)
                while s.status != "complete" and s.current_node in answers:
                    s = e.submit(s, s.current_node, answers[s.current_node])
                outs.append((s.current_node, tuple(s.active_escalations), tuple(s.path)))
            self.assertEqual(outs[0], outs[1], answers)


class NoInferenceTests(unittest.TestCase):
    def test_assessment_modules_do_not_import_inference(self):
        for path in list((PKG / "assessment").glob("*.py")) + [PKG / "ui" / "assessment_view.py",
                                                               PKG / "content" / "repository.py"]:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn("inference", node.module or "", path.name)
                elif isinstance(node, ast.Import):
                    for n in node.names:
                        self.assertNotIn("inference", n.name, path.name)

    def test_engine_runs_with_inference_package_blocked(self):
        code = ("import sys; sys.modules['mena_medical.inference'] = None\n"
                "from mena_medical.assessment.definition import parse_pathway\n"
                "from mena_medical.assessment.engine import AssessmentEngine\n"
                "from tests.helpers import operator, robot_definition\n"
                "p = parse_pathway(robot_definition()); e = AssessmentEngine(lambda a, b: p)\n"
                "s = e.start(p.pathway_id, p.version); s = e.submit(s, 'q_power', 'on')\n"
                "s = e.submit(s, 'q_beeps', 16)\n"
                "s = e.request_correction(s, 'q_beeps', 3, 'accidental_selection', operator()).state\n"
                "assert 'mena_medical.inference.adapter' not in sys.modules\n"
                "print(s.current_node, s.escalated)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(REAL_ROOT), capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split(), ["q_glitter", "False"])


class EscalationAuthorityTests(unittest.TestCase):
    def test_ui_has_no_escalation_mutation(self):
        for path in (PKG / "ui").glob("*.py"):
            src = path.read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, ("clear_escalation", "active_escalations", "cleared_escalations",
                                                 "_apply_escalations", "_apply_correction", "_audit",
                                                 "resolve_escalation", "dismiss_escalation"), path.name)
                if isinstance(node, (ast.Assign, ast.AugAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for t in targets:
                        if isinstance(t, ast.Attribute):
                            self.assertNotEqual(t.attr, "escalated", path.name)

    def test_only_engine_writes_escalation_events(self):
        for path in PKG.rglob("*.py"):
            if path.name == "engine.py":
                continue
            src = path.read_text(encoding="utf-8")
            for word in ('"escalation_triggered"', '"escalation_resolved"', '"escalation_cleared"',
                         '"escalation_cleared_by_correction"', '"escalation_acknowledged"',
                         '"escalation_dismissed"'):
                self.assertNotIn(word, src, path.name)


class UnknownNeverReassuringTests(unittest.TestCase):
    def test_escalation_predicates_with_unknowns_never_false(self):
        for d in (robot_definition(), plant_definition()):
            p = parse_pathway(d)
            for esc in p.escalations:
                answers = {q: UNKNOWN for q in esc.when.questions()}
                self.assertIsNot(esc.when.evaluate3(answers), Truth.FALSE, esc.escalation_id)
                self.assertIsNot(esc.when.evaluate3({}), Truth.FALSE, esc.escalation_id)

    def test_unknown_or_missing_corrections_never_resolve(self):
        e = engine()
        s = e.start(*ROBOT)
        s = e.submit(s, "q_power", "on")
        s = e.submit(s, "q_beeps", 16)
        for value in (UNKNOWN, None):
            r = e.request_correction(s, "q_beeps", value, "accidental_selection", operator())
            self.assertTrue(r.state.escalated, value)
            self.assertEqual(r.cleared, ())

    def test_terminal_notices_are_never_reassuring(self):
        e = engine()
        s = e.start(*PLANT)
        s = e.submit(s, "q_soil", UNKNOWN)
        s = e.submit(s, "q_glowing", False)
        ev = e.evaluate(s)
        self.assertIn("not a confirmation", ev.limitation_notice)
        self.assertIn("unknown", ev.limitation_notice.lower())
        self.assertIn("q_soil", ev.missing_information)
        for text in (ev.limitation_notice, ev.prompt):
            for phrase in REASSURING:
                self.assertNotIn(phrase, text.lower())


@unittest.skipUnless(_tk_usable(), "Tk is not available (no tkinter or no display)")
class EveryScreenTests(unittest.TestCase):
    """Walk every screen and check warnings and keyboard reachability."""

    def setUp(self):
        import tkinter
        from mena_medical.ui.app import CONTENT_LABEL, DEV_BANNER, MenaMedicalApp
        from mena_medical.ui.assessment_view import ASSESSMENT_LABEL
        self.labels = (DEV_BANNER, CONTENT_LABEL, ASSESSMENT_LABEL)
        self.tmp = TempAppRoot()
        self.services = AppServices.create(self.tmp.paths())
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.app = MenaMedicalApp(self.root, self.services)
        self.a = self.app.assessment

    def tearDown(self):
        self.root.destroy()
        self.services.close()
        self.tmp.cleanup()

    def check(self, name, assessment=True):
        from tkinter import ttk
        self.root.update_idletasks()
        text = self.a.visible_text()
        self.assertIn(self.labels[0], text, name)
        if name != "home":
            self.assertIn(self.labels[1], text, name)
        if assessment:
            self.assertIn(self.labels[2], text, name)
        buttons = []

        def walk(w):
            if isinstance(w, (ttk.Button, ttk.Radiobutton, ttk.Checkbutton, ttk.Entry, ttk.Spinbox)):
                buttons.append(w)
            for c in w.winfo_children():
                walk(c)
        walk(self.app.body)
        self.assertTrue(buttons, name)
        for b in buttons:
            self.assertNotEqual(str(b.cget("takefocus")), "0", f"{name}: {b}")
        self.seen.append(name)

    def test_all_screens(self):
        self.seen = []
        self.check("home", assessment=False)
        self.app.show_topic("bleeding")
        self.check("topic", assessment=False)
        self.app.run_search("amber")
        self.check("search", assessment=False)
        self.a.show_picker()
        self.check("picker")
        self.a.start(*ROBOT)
        self.check("question")
        self.a.choose("on")
        self.a.submit()
        self.a.choose(16)
        self.a.submit()
        self.check("escalated terminal")
        self.a.show_reassess_menu()
        self.check("reassess menu")
        self.a.open_reassess("q_beeps")
        self.check("reassess form")
        self.a.cancel_reassess()
        self.a.show_correction_menu()
        self.check("correction menu")
        self.a.open_correction("q_beeps")
        self.check("correction form")
        self.a.cancel_correction()
        self.a.reference_buttons[0].invoke()
        self.check("reference")
        self.a.back_from_reference()
        from mena_medical.db.content_admin import withdraw_pathway
        withdraw_pathway(self.services.conn, *ROBOT, "pretend", "test")
        self.a.render()
        self.check("blocked")
        self.a.end_session()
        self.check("ended")
        self.assertEqual(len(self.seen), 13)

    def test_global_key_bindings(self):
        for seq in ("<Escape>", "<Control-f>", "<Control-t>", "<Control-r>", "<Alt-Left>"):
            self.assertIn(seq, self.app.key_bindings)
            self.assertTrue(self.root.bind(seq), seq)
        self.assertTrue(self.root.bind_class("TButton", "<Return>"))


class OfflineTests(unittest.TestCase):
    def test_startup_and_assessment_without_network(self):
        real_socket, real_conn = socket.socket, socket.create_connection
        calls = []

        def refuse(*a, **k):
            calls.append(a)
            raise OSError("network disabled for this test")
        socket.socket = refuse
        socket.create_connection = refuse
        tmp = TempAppRoot()
        try:
            services = AppServices.create(tmp.paths())
            try:
                self.assertTrue(services.status.reference_ready)
                e = services.engine
                s = script(e)
                self.assertEqual(s.current_node, "q_oil")
                links = services.repository.resolve_finding_references(*ROBOT, "escalation", "esc_beeps")
                self.assertEqual(links[0].status, "available")
                if _tk_usable():
                    from mena_medical.ui.app import run_smoke_test
                    self.assertTrue(run_smoke_test(services)["assessment"]["ok"])
            finally:
                services.close()
        finally:
            socket.socket, socket.create_connection = real_socket, real_conn
            tmp.cleanup()
        self.assertEqual(calls, [])

    def test_no_network_modules_in_package(self):
        banned = {"socket", "urllib", "http", "requests", "httpx", "ssl", "ftplib", "smtplib"}
        allowed = {PKG / "inference" / "adapter.py"}  # optional localhost model adapter, never used by assessment
        for path in PKG.rglob("*.py"):
            if path in allowed:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [n.name.split(".")[0] for n in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module.split(".")[0]]
                for n in names:
                    self.assertNotIn(n, banned, path.name)


if __name__ == "__main__":
    unittest.main()
