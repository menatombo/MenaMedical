"""Pathway cache invalidation, withdrawal and release replacement.
Synthetic, nonmedical content only."""

import copy
import json
import unittest

from mena_medical.assessment.definition import parse_pathway
from mena_medical.assessment.engine import (CONTENT_ACTIVE, CONTENT_MISSING, CONTENT_SUPERSEDED, CONTENT_WITHDRAWN,
                                            AssessmentEngine, PathwayStatus)
from mena_medical.config import ContentGate
from mena_medical.content.repository import ContentRepository
from mena_medical.db.content_admin import withdraw_pathway
from mena_medical.db.fixtures import _insert_pathway
from mena_medical.errors import (InvalidTransitionError, KnowledgeStoreError, PathwayNotCurrentError,
                                 PathwayUnavailableError)
from tests.helpers import operator, robot_definition
from tests.test_repository_search import loaded_db

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
NEW_VERSION = "1.1.0-synthetic"


def setup():
    conn = loaded_db()
    repo = ContentRepository(conn, ContentGate.synthetic())
    engine = AssessmentEngine(repo.load_pathway_for_engine, repo.pathway_status)
    return conn, repo, engine


def publish_replacement(conn):
    """Add a newer synthetic release containing robot v1.1.0."""
    conn.execute("INSERT INTO content_releases(release_id, content_class, is_synthetic, label, content_version,"
                 " status, created_at, notes) VALUES ('synthetic-dev-0002', 'synthetic', 1, 'test', '2', 'draft',"
                 " '9999-01-01T00:00:00+00:00', 'test replacement')")
    d = robot_definition()
    d["version"] = NEW_VERSION
    _insert_pathway(conn, parse_pathway(d), d, "synthetic-dev-0002", "9999-01-01T00:00:00+00:00")


def escalated_session(engine):
    s = engine.start(*ROBOT)
    s = engine.submit(s, "q_power", "on")
    return engine.submit(s, "q_beeps", 16)


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.repo, self.e = setup()

    def tearDown(self):
        self.conn.close()

    def test_active(self):
        self.assertEqual(self.repo.pathway_status(*ROBOT).state, CONTENT_ACTIVE)

    def test_missing(self):
        self.assertEqual(self.repo.pathway_status("synthetic.nope", "1").state, CONTENT_MISSING)
        self.assertEqual(self.repo.pathway_status(["x"], None).state, CONTENT_MISSING)

    def test_withdrawn(self):
        withdraw_pathway(self.conn, *ROBOT, "test withdrawal", "tester")
        st = self.repo.pathway_status(*ROBOT)
        self.assertEqual(st.state, CONTENT_WITHDRAWN)
        self.assertIsNone(st.current_version)
        with self.assertRaises(PathwayUnavailableError):
            self.repo.get_pathway(*ROBOT)  # not offered for new sessions
        self.repo.load_pathway_for_engine(*ROBOT)  # still loadable for safe display
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pathway_withdrawals").fetchone()[0], 1)

    def test_withdrawal_is_one_way(self):
        withdraw_pathway(self.conn, *ROBOT, "test withdrawal", "tester")
        with self.assertRaises(KnowledgeStoreError):
            withdraw_pathway(self.conn, *ROBOT, "again", "tester")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            self.conn.execute("UPDATE assessment_pathways SET is_withdrawn = 0, review_status = 'draft'"
                              " WHERE pathway_id = ? AND version = ?", ROBOT)
        self.assertIn("publish a new version", str(ctx.exception))

    def test_withdraw_requires_reason_and_actor(self):
        for args in (("", "tester"), ("reason", ""), (None, "tester")):
            with self.assertRaises(KnowledgeStoreError):
                withdraw_pathway(self.conn, *ROBOT, *args)

    def test_superseded(self):
        publish_replacement(self.conn)
        st = self.repo.pathway_status(*ROBOT)
        self.assertEqual(st.state, CONTENT_SUPERSEDED)
        self.assertEqual(st.current_version, NEW_VERSION)
        self.assertEqual(self.repo.pathway_status(ROBOT[0], NEW_VERSION).state, CONTENT_ACTIVE)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.repo, self.e = setup()

    def tearDown(self):
        self.conn.close()

    def test_invalidate_api(self):
        self.e.start(*ROBOT)
        self.e.start("synthetic.houseplant_watering", "1.0.0-synthetic")
        self.assertEqual(len(self.e.cached_keys()), 2)
        self.assertEqual(self.e.invalidate(*ROBOT), 1)
        self.assertEqual(self.e.cached_keys(), (("synthetic.houseplant_watering", "1.0.0-synthetic"),))
        self.assertEqual(self.e.invalidate(), 1)
        self.assertEqual(self.e.cached_keys(), ())

    def test_cache_does_not_hide_withdrawal(self):
        s = self.e.submit(self.e.start(*ROBOT), "q_power", "on")
        self.assertIn(ROBOT, self.e.cached_keys())
        withdraw_pathway(self.conn, *ROBOT, "test withdrawal", "tester")  # no explicit invalidate
        with self.assertRaises(PathwayNotCurrentError) as ctx:
            self.e.submit(s, "q_beeps", 2)
        self.assertEqual(ctx.exception.status.state, CONTENT_WITHDRAWN)
        with self.assertRaises(PathwayNotCurrentError):
            self.e.start(*ROBOT)

    def test_status_provider_failure_is_not_active(self):
        def broken(pid, ver):
            raise RuntimeError("pretend failure")
        e = AssessmentEngine(self.repo.load_pathway_for_engine, broken)
        with self.assertRaises(PathwayNotCurrentError):
            e.start(*ROBOT)
        e2 = AssessmentEngine(self.repo.load_pathway_for_engine, lambda p, v: "active")
        with self.assertRaises(PathwayNotCurrentError):
            e2.start(*ROBOT)


class ActiveSessionTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.repo, self.e = setup()

    def tearDown(self):
        self.conn.close()

    def test_withdrawn_session_blocked_escalation_preserved(self):
        s = escalated_session(self.e)
        saved = json.loads(json.dumps(s.to_dict()))
        withdraw_pathway(self.conn, *ROBOT, "test withdrawal", "tester")
        restored = self.e.restore(saved)  # still restorable for safe display
        ev = self.e.evaluate(restored)
        self.assertEqual(ev.content_status, CONTENT_WITHDRAWN)
        self.assertTrue(ev.escalated)
        self.assertEqual(len(ev.escalation_reasons), 1)
        self.assertEqual(ev.allowed_actions, ("end_session",))
        self.assertEqual(ev.options, ())
        self.assertIn("withdrawn", ev.content_notice)
        for op in (lambda: self.e.submit(restored, "c_sandbox", True),
                   lambda: self.e.reassess(restored, {"q_power": "off"}),
                   lambda: self.e.resolve_escalation(restored, "esc_beeps", "changed_circumstances", operator()),
                   lambda: self.e.dismiss_escalation(restored, "esc_beeps", "other_unspecified", operator()),
                   lambda: self.e.reset(restored)):
            with self.assertRaises(PathwayNotCurrentError):
                op()
        with self.assertRaises(PathwayNotCurrentError):
            self.e.restart_on_current(restored)
        blocked = self.e.request_correction(restored, "q_beeps", 2, "accidental_selection", operator())
        self.assertEqual(blocked.outcome, "blocked")
        self.assertEqual(blocked.state.active_escalations, ["esc_beeps"])

    def test_superseded_session_requires_restart_on_current_release(self):
        s = escalated_session(self.e)
        publish_replacement(self.conn)
        ev = self.e.evaluate(s)
        self.assertEqual(ev.content_status, CONTENT_SUPERSEDED)
        self.assertEqual(ev.allowed_actions, ("restart_on_current_release",))
        self.assertTrue(ev.escalated)
        with self.assertRaises(PathwayNotCurrentError):
            self.e.submit(s, "c_sandbox", True)
        new = self.e.restart_on_current(s)
        self.assertEqual(new.version, NEW_VERSION)
        self.assertNotEqual(new.session_id, s.session_id)
        event = new.audit[-1]
        self.assertEqual(event["action"], "restarted_from")
        self.assertEqual(event["previous_active_escalations"], ["esc_beeps"])
        self.assertEqual(len(event["previous_escalation_reasons"]), 1)
        ev2 = self.e.evaluate(new)
        self.assertEqual(ev2.content_status, CONTENT_ACTIVE)
        self.assertEqual(ev2.prior_session_escalations, ("esc_beeps",))
        self.e.restore(new.to_dict())

    def test_restart_refused_while_current(self):
        with self.assertRaises(InvalidTransitionError):
            self.e.restart_on_current(self.e.start(*ROBOT))

    def test_removed_pathway_session_rejected_on_restore(self):
        saved = escalated_session(self.e).to_dict()
        bad = copy.deepcopy(saved)
        bad["version"] = "0.0.1-gone"
        from mena_medical.errors import StateValidationError
        with self.assertRaises(StateValidationError):
            self.e.restore(bad)

    def test_custom_status_provider_contract(self):
        status = {"value": PathwayStatus(CONTENT_ACTIVE)}
        e = AssessmentEngine(self.repo.load_pathway_for_engine, lambda p, v: status["value"])
        s = e.start(*ROBOT)
        status["value"] = PathwayStatus(CONTENT_WITHDRAWN, None, "pretend withdrawal")
        self.assertEqual(e.evaluate(s).content_notice, "pretend withdrawal")
        self.assertEqual(e.cached_keys(), ())  # non-current content is never left in the cache


if __name__ == "__main__":
    unittest.main()
