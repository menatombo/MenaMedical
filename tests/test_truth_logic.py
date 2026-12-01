"""Three-valued (Kleene) predicate logic. Synthetic, nonmedical pathways only."""

import itertools
import unittest

from mena_medical.assessment.definition import (UNKNOWN, Truth, parse_pathway, t_and, t_not, t_or)
from mena_medical.assessment.engine import AssessmentEngine
from tests.helpers import robot_definition

T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN
ALL = (T, F, U)


def pathway_with(predicate, extra_transitions=(), on_unknown="flag", escalation=None):
    """A tiny synthetic pathway with questions q_a (choice), q_n (integer),
    q_b (boolean), and one predicate-guarded transition from q_b."""
    d = {
        "pathway_id": "synthetic.truth_test", "version": "1", "title": "[SYNTHETIC] truth test",
        "content_class": "synthetic", "is_synthetic": True, "start": "q_a",
        "nodes": [
            {"id": "q_a", "type": "question", "prompt": "[SYNTHETIC] a", "answer_type": "choice",
             "allow_unknown": True, "options": [{"value": "x", "label": "X"}, {"value": "y", "label": "Y"}]},
            {"id": "q_n", "type": "question", "prompt": "[SYNTHETIC] n", "answer_type": "integer",
             "min": 0, "max": 9, "allow_unknown": True},
            {"id": "q_b", "type": "question", "prompt": "[SYNTHETIC] b", "answer_type": "boolean",
             "allow_unknown": True},
            {"id": "t_match", "type": "terminal", "prompt": "[SYNTHETIC] match"},
            {"id": "t_default", "type": "terminal", "prompt": "[SYNTHETIC] default"},
            {"id": "c_x", "type": "terminal", "prompt": "[SYNTHETIC] critical", "critical": True},
        ],
        "transitions": [
            {"from": "q_a", "priority": 0, "when": {"op": "always"}, "to": "q_n"},
            {"from": "q_n", "priority": 0, "when": {"op": "always"}, "to": "q_b"},
            {"from": "q_b", "priority": 10, "when": predicate, "to": "t_match"},
            {"from": "q_b", "priority": 0, "when": {"op": "always"}, "to": "t_default"},
            *extra_transitions,
        ],
        "escalations": [escalation] if escalation else [],
    }
    if not escalation:
        d["nodes"] = [n for n in d["nodes"] if n["id"] != "c_x"]
    return parse_pathway(d)


EQ_X = {"op": "eq", "question": "q_a", "value": "x"}
NEQ_X = {"op": "neq", "question": "q_a", "value": "x"}


class KleeneTableTests(unittest.TestCase):
    def test_not_table(self):
        self.assertEqual({a: t_not(a) for a in ALL}, {T: F, F: T, U: U})

    def test_and_table(self):
        expected = {(T, T): T, (T, F): F, (T, U): U, (F, T): F, (F, F): F, (F, U): F,
                    (U, T): U, (U, F): F, (U, U): U}
        for (a, b), r in expected.items():
            self.assertIs(t_and([a, b]), r, (a, b))
        self.assertIs(t_and([]), T)

    def test_or_table(self):
        expected = {(T, T): T, (T, F): T, (T, U): T, (F, T): T, (F, F): F, (F, U): U,
                    (U, T): T, (U, F): U, (U, U): U}
        for (a, b), r in expected.items():
            self.assertIs(t_or([a, b]), r, (a, b))
        self.assertIs(t_or([]), F)

    def test_de_morgan_holds_in_three_valued_logic(self):
        for a, b in itertools.product(ALL, repeat=2):
            self.assertIs(t_not(t_and([a, b])), t_or([t_not(a), t_not(b)]))
            self.assertIs(t_not(t_or([a, b])), t_and([t_not(a), t_not(b)]))

    def test_truth_is_not_usable_as_bool(self):
        with self.assertRaises(TypeError):
            bool(U)


class PredicateTableTests(unittest.TestCase):
    """Every operator against answered / unknown / missing answers."""

    def ev(self, predicate, answers):
        return pathway_with(predicate).transitions_from("q_b")[0].when.evaluate3(answers)

    def test_comparisons(self):
        cases = [
            (EQ_X, {"q_a": "x"}, T), (EQ_X, {"q_a": "y"}, F), (EQ_X, {"q_a": UNKNOWN}, U), (EQ_X, {}, U),
            (NEQ_X, {"q_a": "y"}, T), (NEQ_X, {"q_a": "x"}, F), (NEQ_X, {"q_a": UNKNOWN}, U), (NEQ_X, {}, U),
            ({"op": "in", "question": "q_a", "values": ["x"]}, {"q_a": "x"}, T),
            ({"op": "in", "question": "q_a", "values": ["x"]}, {"q_a": "y"}, F),
            ({"op": "in", "question": "q_a", "values": ["x"]}, {"q_a": UNKNOWN}, U),
            ({"op": "gte", "question": "q_n", "value": 5}, {"q_n": 5}, T),
            ({"op": "gte", "question": "q_n", "value": 5}, {"q_n": 4}, F),
            ({"op": "gte", "question": "q_n", "value": 5}, {"q_n": UNKNOWN}, U),
            ({"op": "lte", "question": "q_n", "value": 5}, {}, U),
            ({"op": "eq", "question": "q_b", "value": True}, {"q_b": UNKNOWN}, U),
        ]
        for pred, answers, expected in cases:
            self.assertIs(self.ev(pred, answers), expected, (pred, answers))

    def test_answered_and_unknown_are_two_valued(self):
        # "answered" means answered with a known value; "unknown" means the
        # explicit unknown answer. Neither is ever UNKNOWN.
        for answers, ans, unk in (({"q_a": "x"}, T, F), ({"q_a": UNKNOWN}, F, T), ({}, F, F)):
            self.assertIs(self.ev({"op": "answered", "question": "q_a"}, answers), ans)
            self.assertIs(self.ev({"op": "unknown", "question": "q_a"}, answers), unk)

    def test_not_of_unknown_is_unknown(self):
        for answers in ({"q_a": UNKNOWN}, {}):
            self.assertIs(self.ev({"op": "not", "of": [EQ_X]}, answers), U)
            self.assertIs(self.ev({"op": "not", "of": [NEQ_X]}, answers), U)
            self.assertIs(self.ev({"op": "not", "of": [{"op": "not", "of": [EQ_X]}]}, answers), U)

    def test_composites_full_table(self):
        # q_a drives EQ_X: x->T, y->F, unknown->U ; q_n gte 5: 7->T, 1->F, unknown->U
        a_vals = {"x": T, "y": F, UNKNOWN: U}
        n_vals = {7: T, 1: F, UNKNOWN: U}
        gte = {"op": "gte", "question": "q_n", "value": 5}
        for (av, at), (nv, nt) in itertools.product(a_vals.items(), n_vals.items()):
            answers = {"q_a": av, "q_n": nv}
            self.assertIs(self.ev({"op": "all", "of": [EQ_X, gte]}, answers), t_and([at, nt]))
            self.assertIs(self.ev({"op": "any", "of": [EQ_X, gte]}, answers), t_or([at, nt]))
            self.assertIs(self.ev({"op": "not", "of": [{"op": "any", "of": [EQ_X, gte]}]}, answers),
                          t_not(t_or([at, nt])))


class ConservativeBranchingTests(unittest.TestCase):
    def run_to_end(self, pathway, a, n=1, b=False):
        engine = AssessmentEngine(lambda pid, ver: pathway)
        s = engine.start(pathway.pathway_id, pathway.version)
        for q, v in (("q_a", a), ("q_n", n), ("q_b", b)):
            s = engine.submit(s, q, v)
        return engine, s

    def test_negation_never_matches_on_unknown(self):
        for pred in ({"op": "not", "of": [EQ_X]}, NEQ_X, {"op": "not", "of": [{"op": "in", "question": "q_a",
                                                                           "values": ["x", "y"]}]}):
            engine, s = self.run_to_end(pathway_with(pred), UNKNOWN)
            self.assertEqual(s.current_node, "t_default", pred)
            unresolved = [e for e in s.audit if e["action"] == "transition_unresolved"]
            self.assertEqual(len(unresolved), 1)
            self.assertEqual(unresolved[0]["questions"], ["q_a"])
            self.assertIn("q_a", engine.evaluate(s).missing_information)

    def test_known_answers_still_branch(self):
        _, s = self.run_to_end(pathway_with({"op": "not", "of": [EQ_X]}), "y")
        self.assertEqual(s.current_node, "t_match")
        _, s = self.run_to_end(pathway_with({"op": "not", "of": [EQ_X]}), "x")
        self.assertEqual(s.current_node, "t_default")

    def test_or_with_true_branch_still_taken(self):
        pred = {"op": "any", "of": [EQ_X, {"op": "eq", "question": "q_b", "value": True}]}
        _, s = self.run_to_end(pathway_with(pred), UNKNOWN, b=True)
        self.assertEqual(s.current_node, "t_match")

    def _esc(self, on_unknown):
        return {"id": "esc_x", "priority": 1, "when": {"op": "not", "of": [{"op": "eq", "question": "q_b",
                                                                               "value": False}]},
                "target": "c_x", "reason": "[SYNTHETIC] test escalation", "on_unknown": on_unknown,
                "clearance": "auto_on_correction"}

    def test_escalation_on_unknown_escalate(self):
        p = pathway_with(EQ_X, escalation=self._esc("escalate"))
        engine, s = self.run_to_end(p, "y", b=UNKNOWN)
        self.assertTrue(s.escalated)
        self.assertEqual(s.current_node, "c_x")
        self.assertEqual(s.audit[-1]["basis"], "unknown")
        # cannot be cleared while the condition is still UNKNOWN
        from mena_medical.errors import InvalidTransitionError
        from tests.helpers import operator
        with self.assertRaises(InvalidTransitionError):
            engine.resolve_escalation(s, "esc_x", "newly_available_information", operator())
        r = engine.request_correction(s, "q_b", False, "incorrect_information", operator())
        self.assertFalse(r.state.escalated)
        self.assertEqual(r.cleared, ("esc_x",))

    def test_escalation_on_unknown_escalate_waits_until_question_reached(self):
        p = pathway_with(EQ_X, escalation=self._esc("escalate"))
        engine = AssessmentEngine(lambda pid, ver: p)
        s = engine.submit(engine.start(p.pathway_id, p.version), "q_a", "x")
        self.assertFalse(s.escalated)  # q_b not reached yet: no spurious escalation

    def test_escalation_on_unknown_flag(self):
        p = pathway_with(EQ_X, escalation=self._esc("flag"))
        engine, s = self.run_to_end(p, "y", b=UNKNOWN)
        self.assertFalse(s.escalated)
        ev = engine.evaluate(s)
        self.assertEqual(ev.unresolved_escalation_checks, ("esc_x",))
        self.assertIn("unknown", ev.limitation_notice)

    def test_shipped_robot_escalations_declare_on_unknown(self):
        p = parse_pathway(robot_definition())
        self.assertTrue(all(e.on_unknown in ("escalate", "flag") for e in p.escalations))


if __name__ == "__main__":
    unittest.main()
