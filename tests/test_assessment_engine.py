"""Engine tests using fictional, nonmedical pathways (a pretend robot and a
pretend houseplant). No clinical logic is represented here."""

import json
import unittest

from mena_medical.assessment.definition import UNKNOWN, parse_pathway
from mena_medical.assessment.engine import STATUS_COMPLETE, STATUS_IN_PROGRESS, AssessmentEngine, AssessmentState
from mena_medical.errors import (InvalidAnswerError, InvalidTransitionError, PathwayDefinitionError,
                                 PathwayUnavailableError, TerminalStateError)
from tests.helpers import operator, plant_definition, robot_definition

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")


def make_engine():
    pathways = {ROBOT: parse_pathway(robot_definition()), PLANT: parse_pathway(plant_definition())}

    def loader(pid, ver):
        try:
            return pathways[(pid, ver)]
        except KeyError:
            raise PathwayUnavailableError("missing")
    return AssessmentEngine(loader)


class QuestionFlowTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def test_question_presentation(self):
        s = self.e.start(*ROBOT)
        ev = self.e.evaluate(s)
        self.assertEqual(ev.current_node, "q_power")
        self.assertEqual(ev.node_type, "question")
        self.assertEqual(ev.answer_type, "choice")
        self.assertEqual([v for v, _ in ev.options], ["on", "off", "flickering"])
        self.assertTrue(ev.allow_unknown)
        self.assertTrue(ev.prompt.startswith("[SYNTHETIC]"))
        self.assertTrue(ev.is_synthetic)
        self.assertEqual(ev.status, STATUS_IN_PROGRESS)
        self.assertIn("answer", ev.allowed_actions)
        self.assertEqual(ev.missing_information, ("q_power",))

    def test_answer_validation(self):
        s = self.e.start(*ROBOT)
        for bad in (None, "OFF", "maybe", 1, True, ["on"]):
            with self.assertRaises(InvalidAnswerError):
                self.e.submit(s, "q_power", bad)
        s = self.e.submit(s, "q_power", "on")
        for bad in ("3", 3.0, True, -1, 21):
            with self.assertRaises(InvalidAnswerError):
                self.e.submit(s, "q_beeps", bad)
        s = self.e.submit(s, "q_beeps", 3)
        for bad in ("yes", 1, 0, None):
            with self.assertRaises(InvalidAnswerError):
                self.e.submit(s, "q_glitter", bad)

    def test_conditional_branching(self):
        s = self.e.start(*ROBOT)
        off = self.e.submit(s, "q_power", "off")
        self.assertEqual(off.current_node, "t_off")
        self.assertEqual(off.status, STATUS_COMPLETE)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 2)
        s = self.e.submit(s, "q_glitter", False)
        low = self.e.submit(s, "q_oil", "low")
        full = self.e.submit(s, "q_oil", "full")
        self.assertEqual(low.current_node, "t_refill")
        self.assertEqual(full.current_node, "t_end")
        self.assertEqual(full.path, ["q_power", "q_beeps", "q_glitter", "q_oil"])
        self.assertFalse(full.escalated)

    def test_states_are_not_mutated(self):
        s = self.e.start(*ROBOT)
        before = json.dumps(s.to_dict(), sort_keys=True)
        self.e.submit(s, "q_power", "on")
        self.assertEqual(json.dumps(s.to_dict(), sort_keys=True), before)

    def test_invalid_transitions_rejected(self):
        s = self.e.start(*ROBOT)
        with self.assertRaises(InvalidTransitionError):
            self.e.submit(s, "q_oil", "full")  # not the current question
        with self.assertRaises(InvalidTransitionError):
            self.e.submit(s, "t_end", "full")
        with self.assertRaises(InvalidTransitionError):
            self.e.submit(s, "nonexistent", "x")
        with self.assertRaises(InvalidTransitionError):
            self.e.request_correction(s, "q_power", "off", "accidental_selection", operator())  # never answered

    def test_terminal_state(self):
        s = self.e.submit(self.e.start(*ROBOT), "q_power", "off")
        ev = self.e.evaluate(s)
        self.assertEqual(ev.node_type, "terminal")
        self.assertEqual(ev.protocol_ids, ("synthetic.protocol.robot_off",))
        self.assertNotIn("answer", ev.allowed_actions)
        self.assertIn("not a confirmation", ev.limitation_notice)
        with self.assertRaises(TerminalStateError):
            self.e.submit(s, "q_power", "on")

    def test_missing_information_and_unknown(self):
        s = self.e.start(*PLANT)
        s = self.e.submit(s, "q_soil", UNKNOWN)
        s = self.e.submit(s, "q_glowing", False)
        ev = self.e.evaluate(s)
        self.assertEqual(ev.current_node, "t_unsure")
        self.assertEqual(ev.missing_information, ("q_soil",))
        self.assertIn("unknown", ev.limitation_notice)
        # esc_purple is on_unknown="escalate": an unknown answer to its question
        # escalates (conservative), with the basis recorded.
        s2 = self.e.submit(self.e.start(*PLANT), "q_soil", "dry")
        s2 = self.e.submit(s2, "q_glowing", UNKNOWN)
        self.assertEqual(s2.current_node, "c_purple")
        self.assertTrue(s2.escalated)
        self.assertEqual(s2.audit[-1]["basis"], "unknown")
        self.assertEqual(self.e.evaluate(s2).missing_information, ("q_glowing",))
        # esc_glitter is on_unknown="flag": no escalation, but the unresolved
        # check is reported and the answer is listed as missing information.
        r = self.e.start(*ROBOT)
        for q, a in (("q_power", "on"), ("q_beeps", 2), ("q_glitter", UNKNOWN)):
            r = self.e.submit(r, q, a)
        self.assertFalse(r.escalated)
        ev = self.e.evaluate(r)
        self.assertEqual(ev.unresolved_escalation_checks, ("esc_glitter",))
        self.assertIn("q_glitter", ev.missing_information)

    def test_unknown_rejected_where_not_allowed(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 1)
        s = self.e.submit(s, "q_glitter", True)  # escalates to c_sandbox (no unknown allowed)
        with self.assertRaises(InvalidAnswerError):
            self.e.submit(s, "c_sandbox", UNKNOWN)

    def test_session_reset(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 16)  # escalates
        self.assertTrue(s.escalated)
        r = self.e.reset(s)
        self.assertNotEqual(r.session_id, s.session_id)
        self.assertEqual(r.current_node, "q_power")
        self.assertEqual(r.answers, {})
        self.assertFalse(r.escalated)
        self.assertEqual(r.audit[-1]["action"], "reset_from")
        self.assertEqual(r.audit[-1]["previous_active_escalations"], ["esc_beeps"])

    def test_serialization_round_trip(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        restored = AssessmentState.from_dict(json.loads(json.dumps(s.to_dict())))
        self.assertEqual(restored, s)
        self.assertEqual(self.e.restore(json.loads(json.dumps(s.to_dict()))), s)
        s2 = self.e.submit(restored, "q_beeps", 4)
        self.assertEqual(s2.current_node, "q_glitter")
        with self.assertRaises(InvalidTransitionError):
            AssessmentState.from_dict({"state_format": 999})
        with self.assertRaises(InvalidTransitionError):
            AssessmentState.from_dict({"state_format": 1, "bogus": True})

    def test_unavailable_pathway(self):
        with self.assertRaises(PathwayUnavailableError):
            self.e.start("synthetic.nope", "1")

    def test_loader_failure_is_contained(self):
        def broken(pid, ver):
            raise RuntimeError("disk on fire (pretend)")
        with self.assertRaises(PathwayUnavailableError):
            AssessmentEngine(broken).start(*ROBOT)

    def test_malformed_loader_result(self):
        with self.assertRaises(PathwayUnavailableError):
            AssessmentEngine(lambda p, v: {"not": "a pathway"}).start(*ROBOT)

    def test_invalid_definition_from_loader_propagates(self):
        def bad(pid, ver):
            return parse_pathway({"pathway_id": "x"})
        with self.assertRaises(PathwayDefinitionError):
            AssessmentEngine(bad).start(*ROBOT)


class CriticalStateTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def _to_glitter(self, beeps=1):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        return self.e.submit(s, "q_beeps", beeps)

    def test_escalation_takes_precedence_over_transition(self):
        s = self.e.submit(self._to_glitter(), "q_glitter", True)
        self.assertTrue(s.escalated)
        self.assertEqual(s.active_escalations, ["esc_glitter"])
        self.assertEqual(s.current_node, "c_sandbox")  # not q_oil
        ev = self.e.evaluate(s)
        self.assertTrue(ev.at_critical_node)
        self.assertEqual(ev.escalation_reasons, ("[SYNTHETIC] Pretend glitter smoke reported (test escalation).",))
        self.assertIn("acknowledge_escalation", ev.allowed_actions)
        self.assertNotIn("resolve_escalation", ev.allowed_actions)  # condition still TRUE

    def test_escalation_is_sticky_across_answers(self):
        s = self.e.submit(self._to_glitter(), "q_glitter", True)
        s = self.e.submit(s, "c_sandbox", False)
        self.assertEqual(s.current_node, "c_end")
        self.assertTrue(s.escalated)
        self.assertEqual(s.status, STATUS_COMPLETE)

    def test_reassessment_does_not_clear_escalation(self):
        s = self.e.submit(self._to_glitter(), "q_glitter", True)
        s = self.e.reassess(s, {"q_glitter": False})
        self.assertTrue(s.escalated)
        self.assertEqual(s.current_node, "c_sandbox")
        self.assertEqual(s.audit[-1]["action"], "reassess")

    def test_non_erroneous_correction_does_not_clear_escalation(self):
        # Adjusted (round 2): a correction whose reason code does not say the
        # input was erroneous never clears an escalation, even when the
        # condition becomes FALSE.
        s = self.e.submit(self._to_glitter(), "q_glitter", True)
        r = self.e.request_correction(s, "q_glitter", False, "changed_circumstances", operator())
        self.assertTrue(r.state.escalated)
        self.assertEqual(r.retained, ("esc_glitter",))
        correct = [a for a in r.state.audit if a["action"] == "correct"][0]
        self.assertEqual(correct["previous"], {"q_glitter": True})
        self.assertEqual(correct["reason_code"], "changed_circumstances")
        self.assertEqual(correct["actor"]["kind"], "unauthenticated_local_operator")
        self.assertIs(correct["actor"]["verified"], False)

    def test_resolution_requires_code_actor_and_resolved_condition(self):
        # Adjusted (round 2): replaces the free-text clear_escalation test.
        s = self.e.submit(self._to_glitter(), "q_glitter", True)
        with self.assertRaises(InvalidTransitionError):
            self.e.resolve_escalation(s, "esc_glitter", "free text reason", operator())
        with self.assertRaises(InvalidTransitionError):
            self.e.resolve_escalation(s, "esc_glitter", "changed_circumstances", "tester")  # unstructured actor
        with self.assertRaises(InvalidTransitionError):  # condition still true
            self.e.resolve_escalation(s, "esc_glitter", "changed_circumstances", operator())
        with self.assertRaises(InvalidTransitionError):
            self.e.resolve_escalation(s, "esc_beeps", "changed_circumstances", operator())  # not active
        s = self.e.request_correction(s, "q_glitter", False, "newly_available_information", operator()).state
        self.assertTrue(s.escalated)  # a non-erroneous correction keeps it
        with self.assertRaises(InvalidTransitionError):  # erroneous-input codes belong to correction
            self.e.resolve_escalation(s, "esc_glitter", "accidental_selection", operator())
        resolved = self.e.resolve_escalation(s, "esc_glitter", "newly_available_information", operator())
        self.assertFalse(resolved.escalated)
        self.assertEqual(resolved.cleared_escalations, ["esc_glitter"])
        self.assertEqual(resolved.current_node, "q_oil")  # replayed ordinary navigation
        actions = [a["action"] for a in resolved.audit]
        self.assertIn("escalation_triggered", actions)
        self.assertIn("escalation_resolved", actions)
        self.assertNotIn("escalation_cleared_by_correction", actions)

    def test_escalation_via_integer_threshold_and_priority(self):
        s = self._to_glitter(beeps=15)
        self.assertEqual(s.active_escalations, ["esc_beeps"])
        self.assertEqual(s.current_node, "c_end")
        with self.assertRaises(TerminalStateError):
            self.e.submit(s, "q_glitter", False)
        # Both escalations triggered by one reassessment: highest priority target wins.
        s = self._to_glitter(beeps=1)
        s = self.e.reassess(s, {"q_beeps": 18, "q_glitter": True})
        self.assertEqual(set(s.active_escalations), {"esc_beeps", "esc_glitter"})
        self.assertEqual(s.current_node, "c_sandbox")

    def test_reassess_without_escalation_replays_branch(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 1)
        s = self.e.submit(s, "q_glitter", False)
        s = self.e.submit(s, "q_oil", "full")
        self.assertEqual(s.current_node, "t_end")
        s = self.e.reassess(s, {"q_oil": "empty"})
        self.assertEqual(s.current_node, "t_refill")
        with self.assertRaises(InvalidAnswerError):
            self.e.reassess(s, {})
        with self.assertRaises(InvalidAnswerError):
            self.e.reassess(s, {"t_end": "x"})
