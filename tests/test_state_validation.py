"""Saved-state validation: structural (from_dict) and semantic (restore).
Synthetic, nonmedical pathways only."""

import copy
import json
import random
import unittest

from mena_medical.assessment.definition import UNKNOWN
from mena_medical.assessment.engine import AssessmentState
from mena_medical.errors import StateValidationError
from tests.helpers import operator
from tests.test_assessment_engine import PLANT, ROBOT, make_engine

JUNK = [None, True, False, 0, -1, 1.5, "", "x", "unknown", [], [None], {}, {"a": 1}, ["a", "a"], 10 ** 30]


def build_states(engine):
    """A set of valid serialised states covering every event type."""
    out = []
    s = engine.start(*ROBOT)
    out.append(s)
    s = engine.submit(s, "q_power", "on")
    out.append(s)
    s = engine.submit(s, "q_beeps", 3)
    s = engine.submit(s, "q_glitter", UNKNOWN)  # flag: no escalation
    out.append(s)
    s = engine.submit(s, "q_oil", "low")
    out.append(s)  # terminal
    e = engine.submit(engine.submit(engine.start(*ROBOT), "q_power", "on"), "q_beeps", 16)
    out.append(e)  # escalated
    e = engine.acknowledge_escalation(e, "esc_beeps", operator())
    out.append(e)  # acknowledged, still escalated
    e = engine.request_correction(e, "q_beeps", 2, "changed_circumstances", operator()).state
    out.append(e)  # corrected, escalation retained (non-erroneous reason)
    e = engine.resolve_escalation(e, "esc_beeps", "changed_circumstances", operator())
    out.append(e)  # resolved, replayed
    out.append(engine.reassess(e, {"q_power": "flickering"}))
    out.append(engine.reset(e))
    p = engine.submit(engine.submit(engine.start(*PLANT), "q_soil", "dry"), "q_glowing", UNKNOWN)
    out.append(p)  # escalated on unknown
    return [json.loads(json.dumps(x.to_dict())) for x in out]


def mutate_everywhere(obj, path=()):
    """Yield (path, mutated_copy_factory) for every leaf/container position."""
    yield path
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from mutate_everywhere(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from mutate_everywhere(v, path + (i,))


def set_at(obj, path, value):
    target = obj
    for p in path[:-1]:
        target = target[p]
    target[path[-1]] = value


class StructuralTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()
        self.states = build_states(self.e)

    def test_valid_states_round_trip(self):
        for d in self.states:
            restored = self.e.restore(copy.deepcopy(d))
            self.assertEqual(restored.to_dict(), d)

    def test_non_objects_rejected(self):
        for bad in (None, [], "state", 1, b"x"):
            with self.assertRaises(StateValidationError):
                AssessmentState.from_dict(bad)

    def test_exact_key_set(self):
        d = self.states[1]
        for k in d:
            bad = copy.deepcopy(d)
            del bad[k]
            with self.assertRaises(StateValidationError):
                AssessmentState.from_dict(bad)
        bad = copy.deepcopy(d)
        bad["bogus"] = True
        with self.assertRaises(StateValidationError):
            AssessmentState.from_dict(bad)

    def test_format_version(self):
        # Adjusted (round 2): the state format is now 2, so 1 is rejected too.
        for v in (0, 1, 3, "2", 2.0, True, None):
            bad = copy.deepcopy(self.states[1])
            bad["state_format"] = v
            with self.assertRaises(StateValidationError, msg=repr(v)):
                AssessmentState.from_dict(bad)

    def test_bad_session_and_event_fields(self):
        d = self.states[2]
        for mutate in (
            lambda s: s.__setitem__("session_id", "../../etc"),
            lambda s: s["audit"].__setitem__(0, {**s["audit"][0], "action": "start", "seq": 2}),
            lambda s: s["audit"][1].__setitem__("extra", 1),
            lambda s: s["audit"][1].pop("answer"),
            lambda s: s["audit"].__setitem__(1, {**s["audit"][1], "action": "rm -rf"}),
            lambda s: s.__setitem__("audit", []),
            lambda s: s["audit"].reverse(),
            lambda s: s["answers"].__setitem__("q_beeps", 3.0),
            lambda s: s["answers"].__setitem__("q_beeps", None),
            lambda s: s.__setitem__("path", ["q_power", "q_power"]),
        ):
            bad = copy.deepcopy(d)
            mutate(bad)
            with self.assertRaises(StateValidationError):
                self.e.restore(bad)

    def test_fuzzed_values_never_crash_and_never_partially_trust(self):
        """Replace every position in every valid state with junk values. The
        result must either be rejected with StateValidationError or be a state
        that passes full validation (e.g. junk replacing an equal value)."""
        rng = random.Random(20261130)
        checked = 0
        for d in self.states:
            for path in list(mutate_everywhere(d)):
                if not path:
                    continue
                for junk in rng.sample(JUNK, 6):
                    bad = copy.deepcopy(d)
                    set_at(bad, path, copy.deepcopy(junk))
                    checked += 1
                    try:
                        restored = self.e.restore(bad)
                    except StateValidationError:
                        continue
                    # Accepted: it must be fully self-consistent (re-validates).
                    self.e.restore(restored.to_dict())
                    self.e.evaluate(restored)
        self.assertGreater(checked, 1000)

    def test_random_garbage_documents(self):
        rng = random.Random(7)

        def junk(depth=0):
            choice = rng.randrange(6 if depth < 3 else 4)
            return [lambda: None, lambda: rng.randint(-5, 5), lambda: rng.choice(["a", "start", "q_power", ""]),
                    lambda: rng.random(), lambda: [junk(depth + 1) for _ in range(rng.randrange(3))],
                    lambda: {rng.choice(["action", "seq", "at", "x"]): junk(depth + 1) for _ in range(2)}][choice]()
        keys = list(self.states[0])
        for _ in range(500):
            doc = {k: junk() for k in keys if rng.random() > 0.1}
            with self.assertRaises(StateValidationError):
                self.e.restore(doc)


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()
        self.states = build_states(self.e)

    def reject(self, d, msg=None):
        with self.assertRaises(StateValidationError, msg=msg):
            self.e.restore(d)

    def test_unknown_pathway_or_version(self):
        for key, val in (("pathway_id", "synthetic.nope"), ("version", "9.9.9")):
            bad = copy.deepcopy(self.states[1])
            bad[key] = val
            self.reject(bad)

    def test_unknown_node_and_unreachable_node(self):
        bad = copy.deepcopy(self.states[1])
        bad["current_node"] = "q_nope"
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["current_node"] = "q_oil"  # exists, but not reachable from recorded answers
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["current_node"] = "c_end"  # critical without an escalation
        bad["status"] = "complete"
        self.reject(bad)

    def test_status_must_match_node(self):
        bad = copy.deepcopy(self.states[3])
        bad["status"] = "in_progress"
        self.reject(bad)

    def test_answers_must_be_valid_and_match_log(self):
        bad = copy.deepcopy(self.states[1])
        bad["answers"]["q_power"] = "sideways"
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["answers"]["q_power"] = "off"  # valid option, but the log says "on"
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["answers"]["t_end"] = "on"
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["answers"]["q_beeps"] = 99  # out of range
        self.reject(bad)

    def test_path_consistent_with_history(self):
        bad = copy.deepcopy(self.states[2])
        bad["path"] = list(reversed(bad["path"]))
        self.reject(bad)

    def test_escalation_flags_consistent_with_log(self):
        esc = copy.deepcopy(self.states[4])
        self.assertEqual(esc["active_escalations"], ["esc_beeps"])
        bad = copy.deepcopy(esc)
        bad["active_escalations"] = []  # silently dropping a flag
        self.reject(bad)
        bad = copy.deepcopy(esc)
        bad["active_escalations"] = ["esc_glitter"]
        self.reject(bad)
        bad = copy.deepcopy(esc)
        bad["active_escalations"] = ["esc_nope"]
        self.reject(bad)
        bad = copy.deepcopy(self.states[1])
        bad["cleared_escalations"] = ["esc_beeps"]  # cleared without a log entry
        self.reject(bad)

    def test_hidden_escalation_detected(self):
        # Remove the escalation entirely (flags and log) but keep the answer:
        # the condition still holds, so the state is rejected.
        esc = copy.deepcopy(self.states[4])
        esc["active_escalations"] = []
        esc["audit"] = [ev for ev in esc["audit"] if ev["action"] != "escalation_triggered"]
        for i, ev in enumerate(esc["audit"]):
            ev["seq"] = i + 1
        esc["current_node"] = "q_glitter"
        esc["status"] = "in_progress"
        self.reject(esc)
        # Same for an on_unknown="escalate" rule.
        p = copy.deepcopy(self.states[-1])
        p["active_escalations"] = []
        p["audit"] = [ev for ev in p["audit"] if ev["action"] != "escalation_triggered"]
        for i, ev in enumerate(p["audit"]):
            ev["seq"] = i + 1
        p["current_node"], p["status"] = "t_water", "complete"
        self.reject(p)

    def test_escalated_state_must_be_at_critical_node(self):
        bad = copy.deepcopy(self.states[4])
        bad["current_node"] = "q_oil"
        self.reject(bad)


if __name__ == "__main__":
    unittest.main()
