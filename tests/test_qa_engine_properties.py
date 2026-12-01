"""QA pass: seeded randomized (property-style) tests of the assessment engine.

Properties checked after every random operation:

* Determinism: the same operation script on two fresh engines yields the same
  states and evaluations (ignoring random session ids and wall-clock times).
* Escalation invariant: an active escalation disappears only through one of the
  three valid clearance paths, each recorded in the same step:
  ``escalation_cleared_by_correction`` (erroneous-input reason code,
  ``auto_on_correction`` policy, condition refers to the corrected question
  and is definitely FALSE), ``escalation_resolved`` (``auto_on_correction``
  and condition FALSE) or ``escalation_dismissed`` (protocol-defined
  dismissal). Acknowledgment, reassessment, unknown answers and failed or
  rejected operations never remove one.
* History: the audit log only grows (earlier events are never rewritten).
* Rejected operations never mutate the input state.
* Every intermediate state survives ``to_dict`` -> JSON -> ``restore``.

Seeds are fixed so failures are reproducible. Synthetic content only."""

import copy
import json
import random
import re
import unittest

from mena_medical.assessment.audit import ERRONEOUS_INPUT_REASONS, REASON_CODES, RESOLUTION_REASONS
from mena_medical.assessment.definition import UNKNOWN, Truth, parse_pathway
from mena_medical.assessment.engine import _EVENT_KEYS, RETRACT, STATUS_COMPLETE, AssessmentEngine, PathwayStatus
from mena_medical.errors import MenaMedicalError
from tests.helpers import operator, plant_definition, robot_definition

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
OP = operator()
SEEDS = range(120)
STEPS = 30
_SID = re.compile(r"^[0-9a-f]{32}$")


def definitions(dismissable=False):
    robot, plant = robot_definition(), plant_definition()
    if dismissable:  # synthetic-only: exercise the protocol-defined dismissal path
        for esc in plant["escalations"]:
            if esc["id"] == "esc_purple":
                esc["dismissal"] = "protocol_defined"
    return [parse_pathway(robot), parse_pathway(plant)]


def make_engine(dismissable=False, status=None):
    ps = {(p.pathway_id, p.version): p for p in definitions(dismissable)}
    return AssessmentEngine(lambda a, b: ps[(a, b)], status), ps


def scrub(obj, ids=None):
    """Replace session ids and timestamps with stable placeholders."""
    ids = {} if ids is None else ids
    if isinstance(obj, dict):
        return {k: ("<at>" if k == "at" else scrub(v, ids)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v, ids) for v in obj]
    if isinstance(obj, str) and _SID.match(obj):
        return ids.setdefault(obj, f"<session{len(ids)}>")
    return obj


def eval_view(engine, state):
    ev = engine.evaluate(state)
    return {"node": ev.current_node, "escalated": ev.escalated, "active": list(state.active_escalations),
            "ack": sorted(ev.acknowledged_escalations), "status": state.status}


def random_answer(rng, node):
    pool = []
    if node.allow_unknown:
        pool.append(UNKNOWN)
    if node.answer_type == "choice":
        pool.extend(node.option_values())
    elif node.answer_type == "boolean":
        pool.extend([True, False])
    elif node.answer_type == "integer":
        pool.extend([node.minimum, node.maximum, rng.randint(node.minimum, node.maximum)])
    if rng.random() < 0.05:
        pool.append(rng.choice(["not-an-option", -999, None, 3.5]))  # invalid on purpose
    return rng.choice(pool)


def random_op(rng, engine, pathway, state):
    """Return (description, callable) for one random operation."""
    answered = sorted(state.answers)
    active = list(state.active_escalations)
    choices = []
    node = pathway.nodes.get(state.current_node)
    if state.status != STATUS_COMPLETE and node is not None and not node.is_terminal:
        choices += ["submit"] * 5
    if answered:
        choices += ["reassess", "correct", "correct", "retract"]
    if active:
        choices += ["ack", "resolve", "dismiss"]
    choices += ["bad_submit", "bad_ack", "reset"]
    kind = rng.choice(choices)
    if kind == "submit":
        ans = random_answer(rng, node)
        return kind, lambda: engine.submit(state, state.current_node, ans)
    if kind in ("reassess", "correct", "retract"):
        qid = rng.choice(answered)
        ans = RETRACT if kind == "retract" else random_answer(rng, pathway.nodes[qid])
        if kind == "reassess":
            return kind, lambda: engine.reassess(state, {qid: ans})
        code = rng.choice(REASON_CODES + ("free text is not a code",))
        return kind, lambda: engine.request_correction(state, qid, ans, code, OP)
    if kind == "ack":
        eid = rng.choice(active)
        return kind, lambda: engine.acknowledge_escalation(state, eid, OP)
    if kind == "resolve":
        eid = rng.choice(active)
        code = rng.choice(RESOLUTION_REASONS + ERRONEOUS_INPUT_REASONS)
        return kind, lambda: engine.resolve_escalation(state, eid, code, OP)
    if kind == "dismiss":
        eid = rng.choice(active)
        return kind, lambda: engine.dismiss_escalation(state, eid, rng.choice(REASON_CODES), OP)
    if kind == "bad_submit":
        return kind, lambda: engine.submit(state, "q_not_a_question", True)
    if kind == "bad_ack":
        return kind, lambda: engine.acknowledge_escalation(state, "esc_not_active", OP)
    return kind, lambda: engine.reset(state)


def run_script(seed, dismissable=False):
    """Run one seeded random script; return the trace and check invariants."""
    rng = random.Random(seed)
    engine, ps = make_engine(dismissable)
    key = rng.choice([ROBOT, PLANT])
    state = engine.start(*key)
    trace = [(scrub(state.to_dict()), eval_view(engine, state))]
    checks = []
    for _ in range(STEPS):
        pathway = ps[(state.pathway_id, state.version)]
        before = copy.deepcopy(state.to_dict())
        kind, op = random_op(rng, engine, pathway, state)
        try:
            out = op()
        except MenaMedicalError as exc:
            checks.append(("rejected", kind, before == state.to_dict(), type(exc).__name__))
            trace.append(("rejected", kind, type(exc).__name__))
            continue
        new = out.state if hasattr(out, "outcome") else out
        checks.append(("ok", kind, state, new, pathway))
        state = new
        trace.append((kind, scrub(state.to_dict()), eval_view(engine, state)))
    return trace, checks, engine


class DeterminismTests(unittest.TestCase):
    def test_same_script_same_result(self):
        for seed in SEEDS:
            for dismissable in (False, True):
                a, _, _ = run_script(seed, dismissable)
                b, _, _ = run_script(seed, dismissable)
                self.assertEqual(json.dumps(a, sort_keys=True, default=str),
                                 json.dumps(b, sort_keys=True, default=str), f"seed {seed}")

    def test_evaluate_is_pure(self):
        for seed in range(30):
            _, checks, engine = run_script(seed)
            for c in checks:
                if c[0] == "ok":
                    new = c[3]
                    before = new.to_dict()
                    self.assertEqual(eval_view(engine, new), eval_view(engine, new))
                    self.assertEqual(before, new.to_dict())


class EscalationInvariantTests(unittest.TestCase):
    def assert_step(self, kind, prev, new, pathway, where):
        by_id = {e.escalation_id: e for e in pathway.escalations}
        if new.session_id != prev.session_id:  # reset: new session, previous escalations recorded
            self.assertEqual(kind, "reset", where)
            carried = [ev for ev in new.audit if ev["action"] == "reset_from"]
            self.assertEqual(carried[0]["previous_active_escalations"], list(prev.active_escalations), where)
            return
        self.assertEqual(new.audit[:len(prev.audit)], prev.audit, f"{where}: history rewritten")
        added = new.audit[len(prev.audit):]
        removed = set(prev.active_escalations) - set(new.active_escalations)
        clearing = {ev["escalation_id"]: ev for ev in added if ev["action"] in (
            "escalation_cleared_by_correction", "escalation_resolved", "escalation_dismissed")}
        self.assertEqual(set(clearing), removed, f"{where}: removal without a recorded clearance path")
        for eid in removed:
            esc, ev = by_id[eid], clearing[eid]
            truth = esc.when.evaluate3(new.answers)
            if ev["action"] == "escalation_cleared_by_correction":
                self.assertIn(kind, ("correct", "retract"), where)
                corr = next(x for x in added if x["action"] == "correct")
                self.assertIn(corr["reason_code"], ERRONEOUS_INPUT_REASONS, where)
                self.assertTrue(esc.auto_clearable, where)
                self.assertIs(truth, Truth.FALSE, where)
                self.assertTrue(set(corr["changes"]) & set(esc.when.questions()), where)
            elif ev["action"] == "escalation_resolved":
                self.assertEqual(kind, "resolve", where)
                self.assertTrue(esc.auto_clearable, where)
                self.assertIs(truth, Truth.FALSE, where)
            else:
                self.assertEqual(kind, "dismiss", where)
                self.assertEqual(esc.dismissal, "protocol_defined", where)
        if kind in ("ack", "reassess", "submit"):
            self.assertFalse(removed, f"{where}: {kind} removed an escalation")
        if kind == "ack":
            self.assertEqual(new.active_escalations, prev.active_escalations, where)
            self.assertEqual(new.answers, prev.answers, where)
        # Unknown / missing never reassures: anything not definitely FALSE that was active stays active.
        for eid in prev.active_escalations:
            if by_id[eid].when.evaluate3(new.answers) is not Truth.FALSE and kind != "dismiss":
                self.assertIn(eid, new.active_escalations, where)
        for eid in prev.active_escalations:
            if not by_id[eid].auto_clearable and by_id[eid].dismissal != "protocol_defined":
                self.assertIn(eid, new.active_escalations, f"{where}: not_auto_clearable removed")

    def test_invariant_over_random_scripts(self):
        seen_kinds, removals = set(), 0
        for seed in SEEDS:
            for dismissable in (False, True):
                _, checks, _ = run_script(seed, dismissable)
                for i, c in enumerate(checks):
                    where = f"seed {seed} dismissable={dismissable} step {i}"
                    if c[0] == "rejected":
                        self.assertTrue(c[2], f"{where}: rejected {c[1]} mutated its input")
                        continue
                    _, kind, prev, new, pathway = c
                    seen_kinds.add(kind)
                    if new.session_id == prev.session_id:
                        removals += len(set(prev.active_escalations) - set(new.active_escalations))
                    self.assert_step(kind, prev, new, pathway, where)
        # The random scripts must actually reach every operation and some clearances.
        self.assertTrue({"submit", "reassess", "correct", "retract", "ack", "resolve", "dismiss",
                         "reset"} <= seen_kinds, seen_kinds)
        self.assertGreater(removals, 0)

    def test_every_state_restores(self):
        for seed in range(60):
            _, checks, engine = run_script(seed, dismissable=bool(seed % 2))
            for c in checks:
                if c[0] != "ok":
                    continue
                new = c[3]
                data = json.loads(json.dumps(new.to_dict()))
                restored = engine.restore(data)
                self.assertEqual(restored.to_dict(), new.to_dict())
                self.assertEqual(eval_view(engine, restored), eval_view(engine, new))


class FoundByQaRegressionTests(unittest.TestCase):
    def test_answer_after_retraction_reuses_recorded_answers(self):
        """Found by the randomized pass: after a retraction moved the position
        back, answering again used to advance one step only, producing a state
        that restore() rejected. The position must be the replay of all answers."""
        engine, ps = make_engine()
        s = engine.start(*ROBOT)
        s = engine.submit(s, "q_power", "on")
        s = engine.submit(s, "q_beeps", 0)
        while s.status != STATUS_COMPLETE:
            node = ps[ROBOT].nodes[s.current_node]
            s = engine.submit(s, s.current_node, UNKNOWN if node.allow_unknown else random_answer(
                random.Random(1), node))
        r = engine.request_correction(s, "q_power", RETRACT, "incorrect_information", OP).state
        self.assertEqual(r.current_node, "q_power")
        again = engine.submit(r, "q_power", "on")
        restored = engine.restore(json.loads(json.dumps(again.to_dict())))
        self.assertEqual(restored.to_dict(), again.to_dict())
        self.assertEqual((again.current_node, again.path), engine._replay(ps[ROBOT], again.answers))


class EveryEventTypeRoundTripTests(unittest.TestCase):
    """Hand-built states that together contain every audit event type. Each
    must round-trip through JSON + restore and through the session store."""

    def build_pairs(self):
        from tests.test_truth_logic import EQ_X, pathway_with
        pairs = []
        engine, ps = make_engine(dismissable=True)
        s = engine.start(*ROBOT)                                   # start
        s = engine.submit(s, "q_power", "on")                      # answer
        s = engine.submit(s, "q_beeps", 16)                        # escalation_triggered
        s = engine.acknowledge_escalation(s, "esc_beeps", OP)      # escalation_acknowledged
        corrected = engine.request_correction(s, "q_beeps", 3, "accidental_selection", OP)
        pairs.append((engine, corrected.state))                    # correct, cleared_by_correction, reevaluated
        s2 = engine.reassess(s, {"q_beeps": 2})                    # reassess
        s2 = engine.resolve_escalation(s2, "esc_beeps", "newly_available_information", OP)  # resolved
        pairs.append((engine, s2))
        p = engine.start(*PLANT)
        p = engine.submit(p, "q_soil", "dry")
        while p.status != STATUS_COMPLETE and not p.escalated:
            node = ps[PLANT].nodes[p.current_node]
            p = engine.submit(p, p.current_node, UNKNOWN if node.allow_unknown else random_answer(
                random.Random(0), node))
        if "esc_purple" in p.active_escalations:
            pairs.append((engine, engine.dismiss_escalation(p, "esc_purple", "other_unspecified", OP)))  # dismissed
        pairs.append((engine, engine.reset(s)))                    # reset_from
        # transition_unresolved: an UNKNOWN answer leaves a guarded transition unresolved
        tp = pathway_with(EQ_X)
        te = AssessmentEngine(lambda a, b: tp)
        t = te.start(tp.pathway_id, tp.version)
        for q, v in (("q_a", UNKNOWN), ("q_n", 1), ("q_b", False)):
            t = te.submit(t, q, v)
        pairs.append((te, t))
        # correction_failed: re-evaluation blocked by withdrawn content
        status = {"v": PathwayStatus("active")}
        robot_v2 = robot_definition()
        robot_v2["version"] = "1.0.1-synthetic"
        ps2 = dict(ps)
        ps2[(ROBOT[0], "1.0.1-synthetic")] = parse_pathway(robot_v2)
        e2 = AssessmentEngine(lambda a, b: ps2[(a, b)],
                              lambda a, b: status["v"] if b == ROBOT[1] else PathwayStatus("active"))
        w = e2.submit(e2.submit(e2.start(*ROBOT), "q_power", "on"), "q_beeps", 16)
        status["v"] = PathwayStatus("withdrawn")
        pairs.append((e2, e2.request_correction(w, "q_beeps", 3, "accidental_selection", OP).state))
        # restarted_from: superseded content with a current replacement
        status["v"] = PathwayStatus("superseded", "1.0.1-synthetic")
        pairs.append((e2, e2.restart_on_current(w)))
        return pairs

    def test_every_event_type_covered(self):
        seen = {ev["action"] for _, st in self.build_pairs() for ev in st.audit}
        self.assertEqual(set(_EVENT_KEYS) - seen, set())

    def test_round_trip_json_and_restore(self):
        for eng, st in self.build_pairs():
            restored = eng.restore(json.loads(json.dumps(st.to_dict())))
            self.assertEqual(restored.to_dict(), st.to_dict())
            self.assertEqual(eval_view(eng, restored), eval_view(eng, st))

    def test_round_trip_through_session_store(self):
        import tempfile
        from pathlib import Path
        from mena_medical.sessions import LOAD_OK, SessionStore
        with tempfile.TemporaryDirectory() as tmp:
            for i, (eng, st) in enumerate(self.build_pairs()):
                path = Path(tmp) / f"s{i}.sqlite3"
                store = SessionStore.open(path, eng, lambda a, b: "synthetic-definition-hash", create=True)
                try:
                    store.save(st)
                    res = store.load(st.session_id)
                    self.assertEqual(res.status, LOAD_OK, [e["action"] for e in st.audit])
                    self.assertEqual(res.state.to_dict(), st.to_dict())
                    self.assertEqual(res.events, st.audit)
                    self.assertEqual(res.summary.escalated, bool(st.active_escalations))
                finally:
                    store.close()


if __name__ == "__main__":
    unittest.main()
