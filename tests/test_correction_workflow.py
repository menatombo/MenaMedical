"""Audited escalation correction workflow.
Synthetic, nonmedical pathways only (pretend robot / houseplant).

Adjusted in round 2: free-text reasons became structured reason codes,
string actors became structured unauthenticated operators, the result field
``resolved`` became ``cleared``, the correction effect event is
``escalation_cleared_by_correction`` and the global retain/resolve policy was
replaced by per-condition clearance (see test_escalation_operations.py)."""

import copy
import unittest

from mena_medical.assessment.definition import UNKNOWN, parse_pathway
from mena_medical.assessment.engine import (CONTENT_ACTIVE, CONTENT_MISSING, CONTENT_WITHDRAWN, CORRECTION_APPLIED,
                                            CORRECTION_BLOCKED, CORRECTION_FAILED, RETRACT,
                                            AssessmentEngine, PathwayStatus)
from mena_medical.config import ContentGate
from mena_medical.content.repository import ContentRepository
from mena_medical.db.content_admin import withdraw_pathway
from mena_medical.errors import InvalidAnswerError, InvalidTransitionError, StateValidationError
from tests.helpers import operator, plant_definition, robot_definition

OP = operator()
CODE = "accidental_selection"
from tests.test_repository_search import loaded_db

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")


def make_engine(status=None, **kw):
    ps = {(p.pathway_id, p.version): p for p in (parse_pathway(robot_definition()), parse_pathway(plant_definition()))}
    return AssessmentEngine(lambda a, b: ps[(a, b)], status, **kw)


def double_escalated(e):
    """esc_beeps (via answer) and esc_glitter (via reassessment) both active."""
    s = e.start(*ROBOT)
    s = e.submit(s, "q_power", "on")
    s = e.submit(s, "q_beeps", 16)
    s = e.reassess(s, {"q_glitter": True})
    assert sorted(s.active_escalations) == ["esc_beeps", "esc_glitter"]
    return s


class CorrectionRecordTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def test_original_events_are_immutable_and_correction_is_separate(self):
        s = double_escalated(self.e)
        before = copy.deepcopy(s.audit)
        r = self.e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assertEqual(r.outcome, CORRECTION_APPLIED)
        self.assertEqual(r.state.audit[:len(before)], before)  # nothing earlier rewritten
        self.assertEqual(s.audit, before)  # input state untouched
        corr = r.state.audit[len(before)]
        self.assertEqual(corr["action"], "correct")
        self.assertEqual(corr["changes"], {"q_beeps": 3})
        self.assertEqual(corr["previous"], {"q_beeps": 16})
        self.assertEqual(corr["reason_code"], CODE)
        self.assertEqual(corr["actor"], OP.to_dict())
        self.assertNotIn("reason", corr)  # no free text is stored
        self.assertTrue(corr["at"])
        summary = r.state.audit[-1]
        self.assertEqual(summary["action"], "correction_reevaluated")
        self.assertEqual(summary["correction_seq"], corr["seq"])
        # the original answer event is still present with the original value
        self.assertIn({"q_beeps": 16}, [{e["question_id"]: e["answer"]} for e in r.state.audit
                                         if e["action"] == "answer"])
        self.e.restore(r.state.to_dict())

    def test_input_errors_raise_and_record_nothing(self):
        s = double_escalated(self.e)
        snapshot = s.to_dict()
        for args in (("q_beeps", 3, "", OP), ("q_beeps", 3, "pretend typo", OP), ("q_beeps", 3, CODE, "tester"),
                     ("q_beeps", 3, CODE, {"kind": "clinician", "label": "x", "verified": True}),
                     ("q_beeps", 3, CODE, {"kind": "unauthenticated_local_operator", "label": "x", "verified": True}),
                     ("q_oil", "low", CODE, OP), ("q_beeps", 99, CODE, OP), ("q_beeps", 16, CODE, OP),
                     ("q_beeps", True, CODE, OP), (None, 3, CODE, OP), ("q_beeps", 3, "x" * 5000, OP)):
            with self.assertRaises((InvalidAnswerError, InvalidTransitionError)):
                self.e.request_correction(s, *args)
        self.assertEqual(s.to_dict(), snapshot)

    def test_correction_on_non_escalated_session_replays(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        r = self.e.request_correction(s, "q_power", "off", CODE, OP)
        self.assertEqual(r.state.current_node, "t_off")
        self.assertEqual(r.cleared, ())
        self.assertFalse(r.state.escalated)


class SimultaneousEscalationTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def test_other_active_condition_keeps_escalation(self):
        s = double_escalated(self.e)
        r = self.e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assertEqual(r.cleared, ("esc_beeps",))
        self.assertEqual(r.still_active, ("esc_glitter",))
        self.assertTrue(r.state.escalated)
        ev = self.e.evaluate(r.state)
        self.assertTrue(ev.escalated)
        self.assertTrue(ev.at_critical_node)
        self.assertIn("[SYNTHETIC] Pretend glitter smoke reported (test escalation).", ev.escalation_reasons)
        self.assertNotIn("escalation_resolved", [e["action"] for e in r.state.audit])

    def test_all_conditions_disproved_only_then_escalation_lifts(self):
        s = double_escalated(self.e)
        r1 = self.e.request_correction(s, "q_glitter", False, CODE, OP)
        self.assertTrue(r1.state.escalated)  # esc_beeps still holds
        r2 = self.e.request_correction(r1.state, "q_beeps", 3, CODE, OP)
        self.assertFalse(r2.state.escalated)
        self.assertEqual(r2.state.current_node, "q_oil")
        self.assertEqual(sorted(r2.state.cleared_escalations), ["esc_beeps", "esc_glitter"])
        self.e.restore(r2.state.to_dict())

    def test_unrelated_correction_never_resolves(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 16)
        s = self.e.reassess(s, {"q_beeps": 2})  # situation changed: condition FALSE, but escalation is sticky
        self.assertTrue(s.escalated)
        r = self.e.request_correction(s, "q_power", "flickering", CODE, OP)
        self.assertEqual(r.cleared, ())
        self.assertTrue(r.state.escalated)

    def test_correction_can_trigger_a_new_escalation(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 3)
        r = self.e.request_correction(s, "q_beeps", 17, CODE, OP)
        self.assertEqual(r.newly_triggered, ("esc_beeps",))
        self.assertEqual(r.state.current_node, "c_end")


class RepeatedCorrectionTests(unittest.TestCase):
    def test_flip_flop_is_audited_and_deterministic(self):
        e = make_engine()
        s = e.start(*ROBOT)
        s = e.submit(s, "q_power", "on")
        s = e.submit(s, "q_beeps", 16)
        seq = [(3, False), (18, True), (2, False), (15, True)]
        for value, escalated in seq:
            r = e.request_correction(s, "q_beeps", value, CODE, OP)
            self.assertEqual(r.outcome, CORRECTION_APPLIED)
            self.assertEqual(r.state.escalated, escalated, value)
            e.restore(r.state.to_dict())
            s = r.state
        actions = [ev["action"] for ev in s.audit]
        self.assertEqual(actions.count("correct"), 4)
        self.assertEqual(actions.count("escalation_cleared_by_correction"), 2)
        self.assertEqual(actions.count("escalation_triggered"), 3)
        self.assertEqual([ev["previous"]["q_beeps"] for ev in s.audit if ev["action"] == "correct"], [16, 3, 18, 2])


class UnknownAnswerTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def test_correcting_to_unknown_keeps_escalation(self):
        s = double_escalated(self.e)
        r = self.e.request_correction(s, "q_glitter", UNKNOWN, CODE, OP)
        self.assertIn("esc_glitter", r.state.active_escalations)
        self.assertEqual(r.cleared, ())

    def test_retracted_answer_is_missing_not_negative(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 16)
        r = self.e.request_correction(s, "q_beeps", RETRACT, CODE, OP)
        self.assertEqual(r.outcome, CORRECTION_APPLIED)
        self.assertNotIn("q_beeps", r.state.answers)
        self.assertEqual(r.state.active_escalations, ["esc_beeps"])
        self.assertTrue(self.e.evaluate(r.state).escalated)
        restored = self.e.restore(r.state.to_dict())
        self.assertNotIn("q_beeps", restored.answers)

    def test_retraction_on_non_escalated_session_reopens_question(self):
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 3)
        r = self.e.request_correction(s, "q_beeps", RETRACT, CODE, OP)
        self.assertEqual(r.state.current_node, "q_beeps")
        self.assertIn("q_beeps", self.e.evaluate(r.state).missing_information)

    def test_on_unknown_escalate_rule(self):
        s = self.e.start(*PLANT)
        s = self.e.submit(s, "q_soil", "dry")
        s = self.e.submit(s, "q_glowing", UNKNOWN)
        self.assertEqual(s.active_escalations, ["esc_purple"])
        r = self.e.request_correction(s, "q_glowing", True, CODE, OP)
        self.assertEqual(r.state.active_escalations, ["esc_purple"])
        r2 = self.e.request_correction(r.state, "q_glowing", False, CODE, OP)
        self.assertEqual(r2.cleared, ("esc_purple",))
        r3 = self.e.request_correction(r2.state, "q_glowing", UNKNOWN, CODE, OP)
        self.assertEqual(r3.newly_triggered, ("esc_purple",))
        self.assertTrue(r3.state.escalated)


class FailedReevaluationTests(unittest.TestCase):
    def assert_unchanged(self, before, result):
        self.assertIn(result.outcome, (CORRECTION_FAILED, CORRECTION_BLOCKED))
        self.assertEqual(result.state.active_escalations, before.active_escalations)
        self.assertEqual(result.state.cleared_escalations, before.cleared_escalations)
        self.assertEqual(result.state.answers, before.answers)
        self.assertEqual(result.state.current_node, before.current_node)
        self.assertEqual(result.state.audit[:-1], before.audit)
        self.assertEqual(result.state.audit[-1]["action"], "correction_failed")
        self.assertEqual(result.cleared, ())

    def test_exception_during_reevaluation(self):
        e = make_engine()
        s = double_escalated(e)

        def boom(*a, **k):
            raise RuntimeError("simulated evaluation fault")
        e._newly_triggered = boom
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assert_unchanged(s, r)
        self.assertEqual(r.outcome, CORRECTION_FAILED)
        self.assertNotIn("simulated", r.message)  # no internals leaked to the UI
        del e._newly_triggered
        e.restore(r.state.to_dict())

    def test_postcondition_failure_keeps_state(self):
        e = make_engine()
        s = double_escalated(e)
        e.restore = lambda data: (_ for _ in ()).throw(StateValidationError("simulated"))
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assert_unchanged(s, r)

    def test_loader_failure(self):
        e = make_engine()
        s = double_escalated(e)
        e.invalidate()
        e._load = lambda a, b: (_ for _ in ()).throw(OSError("disk gone"))
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assert_unchanged(s, r)

    def test_unverifiable_content_status_blocks(self):
        def broken(*_):
            raise RuntimeError("status store offline")
        e = make_engine(status=broken)
        good = make_engine()
        s = double_escalated(good)
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assert_unchanged(s, r)
        self.assertEqual(r.outcome, CORRECTION_BLOCKED)


class WithdrawalTests(unittest.TestCase):
    def test_withdrawn_pathway_blocks_correction_and_keeps_escalation(self):
        conn = loaded_db()
        repo = ContentRepository(conn, ContentGate.synthetic())
        e = AssessmentEngine(repo.load_pathway_for_engine, repo.pathway_status)
        s = double_escalated(e)
        withdraw_pathway(conn, *ROBOT, "pretend withdrawal", "test")
        e.invalidate()
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        self.assertEqual(r.outcome, CORRECTION_BLOCKED)
        self.assertEqual(sorted(r.state.active_escalations), ["esc_beeps", "esc_glitter"])
        ev = e.evaluate(r.state)
        self.assertTrue(ev.escalated)
        self.assertEqual(ev.content_status, CONTENT_WITHDRAWN)
        self.assertNotIn("correct", ev.allowed_actions)
        restored = e.restore(r.state.to_dict())  # still restorable for display
        self.assertTrue(restored.escalated)
        conn.close()

    def test_status_provider_withdrawn_and_missing(self):
        for state in (CONTENT_WITHDRAWN, CONTENT_MISSING):
            current = {"v": PathwayStatus(CONTENT_ACTIVE)}
            e = make_engine(status=lambda a, b: current["v"])
            s = double_escalated(e)
            current["v"] = PathwayStatus(state, None, "pretend notice")
            r = e.request_correction(s, "q_glitter", False, CODE, OP)
            self.assertEqual(r.outcome, CORRECTION_BLOCKED, state)
            self.assertTrue(r.state.escalated)


class PolicyAndValidationTests(unittest.TestCase):
    def test_no_global_correction_policy(self):
        # Adjusted (round 2): the global correction_policy toggle was removed;
        # clearance is a per-condition property of the pathway definition.
        with self.assertRaises(TypeError):
            make_engine(correction_policy="retain")
        self.assertFalse(hasattr(make_engine(), "correction_policy"))

    def test_restore_rejects_forged_resolution(self):
        e = make_engine()
        s = e.start(*ROBOT)
        s = e.submit(s, "q_power", "on")
        d = s.to_dict()
        d["audit"].append({"seq": len(d["audit"]) + 1, "at": "x", "action": "escalation_resolved",
                           "escalation_id": "esc_beeps", "basis": "false", "reason_code": "other_unspecified",
                           "actor": OP.to_dict()})
        with self.assertRaises(StateValidationError):
            e.restore(d)

    def test_restore_rejects_retraction_outside_correction(self):
        e = make_engine()
        s = e.start(*ROBOT)
        s = e.submit(s, "q_power", "on")
        d = s.to_dict()
        d["audit"].append({"seq": len(d["audit"]) + 1, "at": "x", "action": "reassess",
                           "changes": {"q_power": None}, "previous": {"q_power": "on"}})
        del d["answers"]["q_power"]
        with self.assertRaises(StateValidationError):
            e.restore(d)

    def test_restore_rejects_bad_basis_and_failure_kind(self):
        e = make_engine()
        s = double_escalated(e)
        r = e.request_correction(s, "q_beeps", 3, CODE, OP)
        d = r.state.to_dict()
        for ev in d["audit"]:
            if ev["action"] == "escalation_cleared_by_correction":
                ev["basis"] = "true"
        with self.assertRaises(StateValidationError):
            e.restore(d)


if __name__ == "__main__":
    unittest.main()
