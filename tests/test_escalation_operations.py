"""Correction, resolution, acknowledgment and dismissal are four distinct,
separately audited engine operations; clearance is a per-condition pathway
property, never a global setting. Synthetic, nonmedical pathways only."""

import copy
import unittest

from mena_medical.assessment.audit import (ACTOR_KINDS, ERRONEOUS_INPUT_REASONS, LOCAL_OPERATOR, REASON_CODES,
                                           RESOLUTION_REASONS, Actor)
from mena_medical.assessment.definition import (CLEARANCE_AUTO, CLEARANCE_NOT_AUTO, DISMISSAL_NOT_PERMITTED,
                                                DISMISSAL_PROTOCOL, UNKNOWN, parse_pathway)
from mena_medical.assessment.engine import _EVENT_KEYS, AssessmentEngine
from mena_medical.errors import InvalidTransitionError, PathwayDefinitionError, StateValidationError
from tests.helpers import operator, plant_definition, robot_definition

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
OP = operator()


def engine_for(*definitions):
    ps = {(p.pathway_id, p.version): p for p in map(parse_pathway, definitions)}
    return AssessmentEngine(lambda a, b: ps[(a, b)])


def default_engine():
    return engine_for(robot_definition(), plant_definition())


def beeps_escalated(e):
    s = e.start(*ROBOT)
    s = e.submit(s, "q_power", "on")
    return e.submit(s, "q_beeps", 16)


def soggy_escalated(e):
    s = e.start(*PLANT)
    s = e.submit(s, "q_soil", "soggy")
    assert s.active_escalations == ["esc_soggy"], s.active_escalations
    return s


class DistinctOperationsTests(unittest.TestCase):
    def test_each_operation_has_its_own_event_type(self):
        for action in ("correct", "escalation_cleared_by_correction", "escalation_resolved",
                       "escalation_acknowledged", "escalation_dismissed"):
            self.assertIn(action, _EVENT_KEYS)
        self.assertNotIn("escalation_cleared", _EVENT_KEYS)  # the ambiguous round-1 event is gone
        e = default_engine()
        for name in ("request_correction", "resolve_escalation", "acknowledge_escalation", "dismiss_escalation"):
            self.assertTrue(callable(getattr(e, name)))
        for removed in ("clear_escalation", "correct", "correction_policy"):
            self.assertFalse(hasattr(e, removed), removed)

    def test_no_global_clearance_setting(self):
        with self.assertRaises(TypeError):
            AssessmentEngine(lambda a, b: None, None, "retain")
        with self.assertRaises(TypeError):
            AssessmentEngine(lambda a, b: None, correction_policy="resolve")


class AcknowledgmentTests(unittest.TestCase):
    def test_acknowledgment_never_dismisses(self):
        e = default_engine()
        s = beeps_escalated(e)
        before = copy.deepcopy(s)
        a = e.acknowledge_escalation(s, "esc_beeps", OP)
        self.assertEqual(a.active_escalations, ["esc_beeps"])
        self.assertEqual(a.cleared_escalations, [])
        self.assertTrue(a.escalated)
        self.assertEqual((a.current_node, a.status, a.answers, a.path),
                         (before.current_node, before.status, before.answers, before.path))
        self.assertEqual(a.audit[:-1], before.audit)
        ev = a.audit[-1]
        self.assertEqual(ev["action"], "escalation_acknowledged")
        self.assertEqual(ev["actor"], OP.to_dict())
        evaluation = e.evaluate(a)
        self.assertTrue(evaluation.escalated)
        self.assertEqual(evaluation.acknowledged_escalations, ("esc_beeps",))
        self.assertIn("[SYNTHETIC] Fifteen or more pretend beeps (test escalation).", evaluation.escalation_reasons)
        # repeated acknowledgment is recorded but still never clears
        a2 = e.acknowledge_escalation(a, "esc_beeps", OP)
        self.assertTrue(a2.escalated)
        e.restore(a2.to_dict())

    def test_acknowledging_inactive_escalation_refused(self):
        e = default_engine()
        s = beeps_escalated(e)
        for eid in ("esc_glitter", "nope", None):
            with self.assertRaises(InvalidTransitionError):
                e.acknowledge_escalation(s, eid, OP)

    def test_acknowledgment_then_reassessment_keeps_escalation(self):
        e = default_engine()
        s = e.acknowledge_escalation(beeps_escalated(e), "esc_beeps", OP)
        s = e.reassess(s, {"q_beeps": 2})
        self.assertTrue(s.escalated)

    def test_forged_acknowledgment_of_inactive_escalation_rejected(self):
        e = default_engine()
        s = beeps_escalated(e)
        d = s.to_dict()
        d["audit"].append({"seq": len(d["audit"]) + 1, "at": "x", "action": "escalation_acknowledged",
                           "escalation_id": "esc_glitter", "actor": OP.to_dict()})
        with self.assertRaises(StateValidationError):
            e.restore(d)


class NotAutoClearableTests(unittest.TestCase):
    def test_synthetic_condition_is_declared_not_auto_clearable(self):
        p = parse_pathway(plant_definition())
        by_id = {x.escalation_id: x for x in p.escalations}
        self.assertEqual(by_id["esc_soggy"].clearance, CLEARANCE_NOT_AUTO)
        self.assertEqual(by_id["esc_purple"].clearance, CLEARANCE_AUTO)
        self.assertEqual(by_id["esc_soggy"].dismissal, DISMISSAL_NOT_PERMITTED)

    def test_erroneous_input_correction_does_not_clear_it(self):
        e = default_engine()
        s = soggy_escalated(e)
        for code in ERRONEOUS_INPUT_REASONS:
            r = e.request_correction(s, "q_soil", "dry", code, OP)
            self.assertEqual(r.outcome, "applied")
            self.assertTrue(r.state.escalated, code)
            self.assertEqual(r.cleared, ())
            self.assertEqual(r.retained, ("esc_soggy",))
            self.assertEqual(r.state.current_node, "c_purple")
            e.restore(r.state.to_dict())

    def test_resolution_and_dismissal_refused(self):
        e = default_engine()
        s = e.request_correction(soggy_escalated(e), "q_soil", "dry", "accidental_selection", OP).state
        with self.assertRaises(InvalidTransitionError):
            e.resolve_escalation(s, "esc_soggy", "newly_available_information", OP)
        with self.assertRaises(InvalidTransitionError):
            e.dismiss_escalation(s, "esc_soggy", "other_unspecified", OP)
        self.assertNotIn("resolve_escalation", e.evaluate(s).allowed_actions)
        self.assertEqual(e.evaluate(s).not_auto_clearable_escalations, ("esc_soggy",))

    def test_forged_clearance_of_not_auto_clearable_rejected(self):
        e = default_engine()
        s = e.request_correction(soggy_escalated(e), "q_soil", "dry", "accidental_selection", OP).state
        for action, extra in (("escalation_cleared_by_correction", {"basis": "false", "correction_seq": 3}),
                              ("escalation_resolved", {"basis": "false", "reason_code": "other_unspecified",
                                                       "actor": OP.to_dict()})):
            d = s.to_dict()
            d["audit"].append(dict({"seq": len(d["audit"]) + 1, "at": "x", "action": action,
                                    "escalation_id": "esc_soggy"}, **extra))
            d["active_escalations"], d["cleared_escalations"] = [], ["esc_soggy"]
            with self.assertRaises(StateValidationError, msg=action):
                e.restore(d)


class ReasonCodeTests(unittest.TestCase):
    def test_codes_are_the_approved_set(self):
        self.assertEqual(set(REASON_CODES), {"accidental_selection", "misunderstood_question",
                                             "incorrect_information", "newly_available_information",
                                             "changed_circumstances", "other_unspecified"})
        self.assertEqual(set(ERRONEOUS_INPUT_REASONS) | set(RESOLUTION_REASONS), set(REASON_CODES))
        self.assertFalse(set(ERRONEOUS_INPUT_REASONS) & set(RESOLUTION_REASONS))

    def test_only_erroneous_input_codes_clear_auto_clearable(self):
        for code in REASON_CODES:
            e = default_engine()
            r = e.request_correction(beeps_escalated(e), "q_beeps", 3, code, OP)
            self.assertEqual(r.state.escalated, code not in ERRONEOUS_INPUT_REASONS, code)

    def test_unknown_codes_and_free_text_rejected(self):
        e = default_engine()
        s = beeps_escalated(e)
        for code in ("", "typo", "Accidental_selection", None, 3, ["accidental_selection"]):
            with self.assertRaises(InvalidTransitionError):
                e.request_correction(s, "q_beeps", 3, code, OP)

    def test_stored_reason_code_validated_on_restore(self):
        e = default_engine()
        r = e.request_correction(beeps_escalated(e), "q_beeps", 3, "accidental_selection", OP)
        d = r.state.to_dict()
        next(ev for ev in d["audit"] if ev["action"] == "correct")["reason_code"] = "typed a sentence"
        with self.assertRaises(StateValidationError):
            e.restore(d)


class DismissalTests(unittest.TestCase):
    def dismissable(self, synthetic=True):
        d = robot_definition()
        d["escalations"][1]["dismissal"] = DISMISSAL_PROTOCOL  # esc_beeps
        if not synthetic:
            d.update(content_class="clinical", is_synthetic=False)
        return d

    def test_dismissal_requires_protocol_defined_policy(self):
        e = default_engine()
        with self.assertRaises(InvalidTransitionError):
            e.dismiss_escalation(beeps_escalated(e), "esc_beeps", "other_unspecified", OP)

    def test_protocol_defined_dismissal_is_audited_and_sticky(self):
        e = engine_for(self.dismissable(), plant_definition())
        s = beeps_escalated(e)
        d = e.dismiss_escalation(s, "esc_beeps", "other_unspecified", OP)
        self.assertFalse(d.escalated)
        ev = [x for x in d.audit if x["action"] == "escalation_dismissed"][0]
        self.assertEqual((ev["policy"], ev["reason_code"], ev["actor"]),
                         (DISMISSAL_PROTOCOL, "other_unspecified", OP.to_dict()))
        self.assertIn("escalation_triggered", [x["action"] for x in d.audit])  # history kept
        self.assertIn(("q_beeps", 16), [(x["question_id"], x["answer"]) for x in d.audit if x["action"] == "answer"])
        e.restore(d.to_dict())  # a dismissed TRUE condition is not a hidden escalation
        d2 = e.reassess(d, {"q_beeps": 18})
        self.assertNotIn("esc_beeps", d2.active_escalations)  # dismissed stays dismissed in this session

    def test_dismissal_policy_rejected_for_non_synthetic_definitions(self):
        with self.assertRaises(PathwayDefinitionError):
            parse_pathway(self.dismissable(synthetic=False))

    def test_dismissal_not_offered_as_an_action(self):
        e = engine_for(self.dismissable(), plant_definition())
        self.assertNotIn("dismiss_escalation", e.evaluate(beeps_escalated(e)).allowed_actions)


class ClearanceDefinitionTests(unittest.TestCase):
    def test_missing_clearance_rejects_definition(self):
        """There is no implicit default: a condition without a clearance rule
        rejects the whole pathway, synthetic or not."""
        for synthetic in (True, False):
            for i in range(2):
                d = robot_definition()
                if not synthetic:
                    d.update(content_class="clinical", is_synthetic=False)
                d["escalations"][i].pop("clearance")
                with self.assertRaises(PathwayDefinitionError, msg=(synthetic, i)):
                    parse_pathway(d)

    def test_every_shipped_condition_declares_clearance(self):
        from tests.helpers import load_json
        data = load_json("synthetic_assessment_pathways.json")
        for pathway in data["pathways"]:
            for esc in pathway["escalations"]:
                self.assertIn(esc.get("clearance"), (CLEARANCE_AUTO, CLEARANCE_NOT_AUTO), esc["id"])

    def test_missing_clearance_rejects_package(self):
        import json
        import tempfile
        from pathlib import Path
        from mena_medical.db.connection import MEMORY, open_database
        from mena_medical.db.fixtures import load_synthetic_fixtures
        from mena_medical.db.migrations import migrate
        from mena_medical.errors import FixtureError
        from tests.helpers import FIXTURES, load_json
        data = load_json("synthetic_assessment_pathways.json")
        data["pathways"][1]["escalations"][-1].pop("clearance")
        conn = open_database(MEMORY)
        migrate(conn)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "pathways.json"
                p.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises((FixtureError, PathwayDefinitionError)):
                    load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json", p,
                                            links_file=FIXTURES / "synthetic_reference_links.json")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM assessment_pathways").fetchone()[0], 0)
        finally:
            conn.close()

    def test_missing_clearance_disables_assessments(self):
        import json
        from mena_medical.services import AppServices
        from tests.helpers import TempAppRoot
        tmp = TempAppRoot()
        try:
            f = tmp.root / "knowledge" / "fixtures" / "synthetic_assessment_pathways.json"
            d = json.loads(f.read_text(encoding="utf-8"))
            d["pathways"][0]["escalations"][0].pop("clearance")
            f.write_text(json.dumps(d), encoding="utf-8")
            svc = AppServices.create(tmp.paths())
            try:
                self.assertFalse(svc.status.reference_ready)
                self.assertIsNone(svc.engine)
            finally:
                svc.close()
        finally:
            tmp.cleanup()

    def test_invalid_policy_values_rejected(self):
        for key, value in (("clearance", "auto"), ("clearance", True), ("clearance", None),
                           ("dismissal", "ui"), ("dismissal", 1), ("bogus", "x")):
            d = robot_definition()
            d["escalations"][0][key] = value
            with self.assertRaises(PathwayDefinitionError, msg=(key, value)):
                parse_pathway(d)


class ActorTests(unittest.TestCase):
    def test_structured_unauthenticated_operator(self):
        self.assertEqual(ACTOR_KINDS, ("unauthenticated_local_operator",))
        self.assertEqual(LOCAL_OPERATOR.to_dict(), {"kind": "unauthenticated_local_operator",
                                                    "label": "local operator (unauthenticated)",
                                                    "verified": False})
        self.assertEqual(Actor.from_value(OP.to_dict()), OP)

    def test_invalid_actors_rejected(self):
        for bad in ("tester", None, {}, {"kind": "clinician", "label": "x", "verified": False},
                    {"kind": "unauthenticated_local_operator", "label": "", "verified": False},
                    {"kind": "unauthenticated_local_operator", "label": "x", "verified": True},
                    {"kind": "unauthenticated_local_operator", "label": "x" * 500, "verified": False},
                    {"kind": "unauthenticated_local_operator", "label": "x", "verified": False, "extra": 1}):
            with self.assertRaises(InvalidTransitionError, msg=repr(bad)):
                Actor.from_value(bad)

    def test_forged_verified_actor_rejected_on_restore(self):
        e = default_engine()
        s = e.acknowledge_escalation(beeps_escalated(e), "esc_beeps", OP)
        d = s.to_dict()
        d["audit"][-1]["actor"]["verified"] = True
        with self.assertRaises(StateValidationError):
            e.restore(d)


class UnknownNeverClearsTests(unittest.TestCase):
    def test_unknown_correction_keeps_not_auto_and_auto(self):
        e = default_engine()
        s = soggy_escalated(e)
        r = e.request_correction(s, "q_soil", UNKNOWN, "accidental_selection", OP)
        self.assertTrue(r.state.escalated)
        self.assertEqual(r.retained, ())  # UNKNOWN is not FALSE, so nothing was even eligible


if __name__ == "__main__":
    unittest.main()
