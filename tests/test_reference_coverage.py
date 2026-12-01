"""Reference coverage is validated when a knowledge package loads, and loading
fails closed. Missing references at runtime never remove an escalation.
Fictional reference entries only."""

import copy
import json
import unittest
from pathlib import Path

from mena_medical.assessment.engine import AssessmentEngine
from mena_medical.config import ContentGate
from mena_medical.content.repository import REF_MISSING, ContentRepository
from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import (COVERAGE_EXCEPTION_REASONS, load_synthetic_fixtures, validate_link_fixtures,
                                      validate_pathway_fixtures)
from mena_medical.db.migrations import migrate
from mena_medical.errors import FixtureError
from mena_medical.services import AppServices
from tests.helpers import FIXTURES, TempAppRoot, load_json, simulate_missing_reference

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")


def without_link(d, finding_id):
    d["links"] = [ln for ln in d["links"] if ln["finding_id"] != finding_id]


class CoverageValidationTests(unittest.TestCase):
    def setUp(self):
        self.links = load_json("synthetic_reference_links.json")
        self.pathways = validate_pathway_fixtures(load_json("synthetic_assessment_pathways.json"))

    def check(self, mutate, ok=False):
        d = copy.deepcopy(self.links)
        mutate(d)
        if ok:
            validate_link_fixtures(d, self.pathways)
        else:
            with self.assertRaises(FixtureError):
                validate_link_fixtures(d, self.pathways)

    def test_shipped_package_covers_every_endpoint_and_escalation(self):
        validate_link_fixtures(self.links, self.pathways)
        covered = {(ln["finding_kind"], ln["finding_id"]) for ln in self.links["links"]}
        for p, _ in self.pathways:
            for node in p.nodes.values():
                if node.is_terminal:
                    self.assertIn(("terminal", node.node_id), covered)
            for e in p.escalations:
                self.assertIn(("escalation", e.escalation_id), covered)
        self.assertEqual(self.links["coverage_exceptions"], [])

    def test_missing_coverage_fails_closed(self):
        self.check(lambda d: without_link(d, "esc_soggy"))  # escalation
        self.check(lambda d: without_link(d, "c_purple"))   # critical end point
        self.check(lambda d: without_link(d, "t_wait"))     # substantive end point

    def test_unknown_and_incompatible_references_fail_closed(self):
        self.check(lambda d: d["links"][0].update(reference_id="synthetic.protocol.does_not_exist"))
        self.check(lambda d: d["links"][0].update(protocol_version="2.0.0-synthetic"))
        self.check(lambda d: d["links"][0].update(reference_id="Not An Id"))
        self.check(lambda d: d["protocol_references"][0].update(reference_id="../escape"))
        self.check(lambda d: d["protocol_references"][0].update(protocol_version="1 0"))

    def test_administrative_exception_is_explicit_and_limited(self):
        def exempt(reason, finding="t_wait", kind="terminal", drop=True):
            def m(d):
                if drop:
                    without_link(d, finding)
                d["coverage_exceptions"].append({"pathway_id": PLANT[0], "version": PLANT[1],
                                                 "finding_kind": kind, "finding_id": finding, "reason": reason})
            return m
        for reason in COVERAGE_EXCEPTION_REASONS:
            self.check(exempt(reason), ok=True)
        self.assertEqual(set(COVERAGE_EXCEPTION_REASONS), {"cancellation", "withdrawal", "technical_failure"})
        self.check(exempt("not needed"))                          # not an administrative reason
        self.check(exempt("cancellation", "esc_soggy", "escalation"))  # escalations never exempt
        self.check(exempt("cancellation", "c_purple"))            # critical end points never exempt
        self.check(exempt("cancellation", drop=False))           # exempt and linked is ambiguous
        self.check(exempt("cancellation", "q_soil"))              # not an end point
        self.check(lambda d: d.pop("coverage_exceptions"))        # field is required (may be empty)

    def test_load_fails_closed_and_stores_nothing(self):
        import tempfile
        conn = open_database(MEMORY)
        migrate(conn)
        with tempfile.TemporaryDirectory() as tmp:
            d = copy.deepcopy(self.links)
            without_link(d, "esc_beeps")
            p = Path(tmp) / "links.json"
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(FixtureError):
                load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json",
                                        FIXTURES / "synthetic_assessment_pathways.json", links_file=p)
            with self.assertRaises(FixtureError):  # given but missing
                load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json",
                                        FIXTURES / "synthetic_assessment_pathways.json",
                                        links_file=Path(tmp) / "absent.json")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM assessment_pathways").fetchone()[0], 0)
        conn.close()


class ServicesFailClosedTests(unittest.TestCase):
    def test_invalid_link_package_disables_assessments(self):
        tmp = TempAppRoot()
        try:
            f = tmp.root / "knowledge" / "fixtures" / "synthetic_reference_links.json"
            d = json.loads(f.read_text(encoding="utf-8"))
            without_link(d, "esc_glitter")
            f.write_text(json.dumps(d), encoding="utf-8")
            svc = AppServices.create(tmp.paths())
            try:
                self.assertFalse(svc.status.reference_ready)
                self.assertIsNone(svc.engine)
                self.assertIn("could not be loaded", svc.status.reference_detail)
            finally:
                svc.close()
        finally:
            tmp.cleanup()


class RuntimeMissingReferenceTests(unittest.TestCase):
    def setUp(self):
        self.conn = open_database(MEMORY)
        migrate(self.conn)
        load_synthetic_fixtures(self.conn, FIXTURES / "synthetic_reference_fixtures.json",
                                FIXTURES / "synthetic_assessment_pathways.json",
                                links_file=FIXTURES / "synthetic_reference_links.json")
        self.repo = ContentRepository(self.conn, ContentGate.synthetic())
        self.e = AssessmentEngine(self.repo.load_pathway_for_engine, self.repo.pathway_status)

    def tearDown(self):
        self.conn.close()

    def test_missing_reference_never_removes_escalation(self):
        for rid in ("synthetic.protocol.robot_beeps", "synthetic.protocol.robot_escalation"):
            simulate_missing_reference(self.conn, rid)
        s = self.e.start(*ROBOT)
        s = self.e.submit(s, "q_power", "on")
        s = self.e.submit(s, "q_beeps", 16)
        ev = self.e.evaluate(s)
        self.assertTrue(ev.escalated)
        self.assertIn(("escalation", "esc_beeps"), ev.findings)
        links = self.repo.resolve_finding_references(*ROBOT, "escalation", "esc_beeps")
        self.assertEqual([ln.status for ln in links], [REF_MISSING])
        self.assertTrue(self.e.evaluate(self.e.reassess(s, {"q_power": "flickering"})).escalated)

    def test_all_references_gone_escalation_still_triggers(self):
        self.conn.execute("DELETE FROM protocol_references")
        self.conn.execute("DELETE FROM assessment_reference_links")
        s = self.e.start(*PLANT)
        s = self.e.submit(s, "q_soil", "soggy")
        self.assertEqual(s.active_escalations, ["esc_soggy"])
        self.assertTrue(self.e.evaluate(s).escalated)
        self.assertEqual(self.repo.resolve_finding_references(*PLANT, "escalation", "esc_soggy"), [])


if __name__ == "__main__":
    unittest.main()
