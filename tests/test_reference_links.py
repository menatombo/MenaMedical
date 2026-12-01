"""Offline reference navigation for assessment findings. Fictional reference
entries only."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from mena_medical.config import ContentGate
from mena_medical.content.repository import (REF_AVAILABLE, REF_INCOMPATIBLE, REF_MISSING, REF_UNLINKED,
                                             REF_WITHDRAWN, ContentRepository)
from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import load_synthetic_fixtures, validate_link_fixtures, validate_pathway_fixtures
from mena_medical.db.migrations import latest_version, migrate
from mena_medical.errors import FixtureError
from tests.helpers import FIXTURES, load_json, simulate_missing_reference

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")
PLANT = ("synthetic.houseplant_watering", "1.0.0-synthetic")
LINKS = FIXTURES / "synthetic_reference_links.json"


def linked_db():
    conn = open_database(MEMORY)
    migrate(conn)
    load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json",
                            FIXTURES / "synthetic_assessment_pathways.json", links_file=LINKS)
    return conn


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.conn = linked_db()
        self.repo = ContentRepository(self.conn, ContentGate.synthetic())

    def tearDown(self):
        self.conn.close()

    def test_schema_has_link_tables(self):
        self.assertGreaterEqual(latest_version(), 4)
        names = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"protocol_references", "assessment_reference_links"} <= names)

    def test_terminal_link_by_stable_id_with_versions(self):
        links = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end", ("synthetic.protocol.robot_end",))
        self.assertEqual(len(links), 1)
        ln = links[0]
        self.assertEqual(ln.status, REF_AVAILABLE)
        self.assertEqual(ln.reference_id, "synthetic.protocol.robot_end")
        self.assertEqual(ln.expected_protocol_version, "1.0.0-synthetic")
        self.assertEqual(ln.release_id, "synthetic-dev-0001")
        self.assertEqual(ln.source_id, "synthetic-fixture-source")
        self.assertEqual(ln.source_revision, "synthetic-fixture-r1")
        self.assertTrue(ln.source_title)
        self.assertTrue(ln.body.startswith("SYNTHETIC TEST FIXTURE"))
        self.assertTrue(ln.is_synthetic)

    def test_escalation_links_ordered(self):
        links = self.repo.resolve_finding_references(*ROBOT, "escalation", "esc_glitter")
        self.assertEqual([ln.reference_id for ln in links],
                         ["synthetic.protocol.robot_glitter", "synthetic.protocol.robot_escalation"])

    def test_display_strings_are_not_identifiers(self):
        self.conn.execute("UPDATE protocol_references SET title = '[SYNTHETIC] renamed' "
                          "WHERE reference_id = 'synthetic.protocol.robot_end'")
        ln = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end")[0]
        self.assertEqual(ln.status, REF_AVAILABLE)
        self.assertEqual(ln.title, "[SYNTHETIC] renamed")

    def test_missing_reference_is_explicit(self):
        # Adjusted (round 2): the shipped package is complete; drift after a
        # validated load is simulated instead.
        simulate_missing_reference(self.conn, "synthetic.protocol.plant_unsure")
        ln = self.repo.resolve_finding_references(*PLANT, "terminal", "t_unsure")[0]
        self.assertEqual(ln.status, REF_MISSING)
        self.assertEqual((ln.title, ln.body), ("", ""))
        self.assertIn("not found", ln.message)

    def test_incompatible_protocol_version(self):
        self.conn.execute("UPDATE protocol_references SET protocol_version = '2.0.0-synthetic' "
                          "WHERE reference_id = 'synthetic.protocol.robot_end'")
        ln = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end")[0]
        self.assertEqual(ln.status, REF_INCOMPATIBLE)
        self.assertEqual(ln.found_protocol_versions, ("2.0.0-synthetic",))
        self.assertEqual(ln.body, "")
        self.assertIn("1.0.0-synthetic", ln.message)

    def test_incompatible_release(self):
        self.conn.execute("INSERT INTO content_releases VALUES ('synthetic-dev-0009', 'synthetic', 1, 'x', '9',"
                          " 'draft', 'now', NULL)")
        self.conn.execute("UPDATE protocol_references SET release_id = 'synthetic-dev-0009' "
                          "WHERE reference_id = 'synthetic.protocol.robot_end'")
        ln = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end")[0]
        self.assertEqual(ln.status, REF_INCOMPATIBLE)
        self.assertEqual(ln.body, "")

    def test_withdrawn_reference_hides_text(self):
        self.conn.execute("UPDATE protocol_references SET is_withdrawn = 1, review_status = 'withdrawn' "
                          "WHERE reference_id = 'synthetic.protocol.robot_end'")
        ln = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end")[0]
        self.assertEqual(ln.status, REF_WITHDRAWN)
        self.assertEqual(ln.body, "")
        with self.assertRaises(Exception):
            self.conn.execute("UPDATE protocol_references SET is_withdrawn = 0, review_status = 'draft' "
                              "WHERE reference_id = 'synthetic.protocol.robot_end'")

    def test_unlinked_declared_id(self):
        self.conn.execute("DELETE FROM assessment_reference_links WHERE finding_id = 't_end'")
        links = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end", ("synthetic.protocol.robot_end",))
        self.assertEqual([ln.status for ln in links], [REF_UNLINKED])

    def test_clinical_gate_never_sees_synthetic_references(self):
        repo = ContentRepository(self.conn, ContentGate("clinical", "rel-x", None))
        ln = repo.resolve_finding_references(*ROBOT, "terminal", "t_end")
        self.assertTrue(all(x.status != REF_AVAILABLE for x in ln))

    def test_works_offline_without_network(self):
        import socket
        real = socket.socket
        socket.socket = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network used"))
        try:
            ln = self.repo.resolve_finding_references(*ROBOT, "terminal", "t_end")
        finally:
            socket.socket = real
        self.assertEqual(ln[0].status, REF_AVAILABLE)


class FixtureValidationTests(unittest.TestCase):
    def setUp(self):
        self.links = load_json("synthetic_reference_links.json")
        self.pathways = validate_pathway_fixtures(load_json("synthetic_assessment_pathways.json"))

    def bad(self, mutate):
        d = copy.deepcopy(self.links)
        mutate(d)
        with self.assertRaises(FixtureError):
            validate_link_fixtures(d, self.pathways)

    def test_shipped_fixture_is_valid_and_synthetic(self):
        validate_link_fixtures(self.links, self.pathways)
        for r in self.links["protocol_references"]:
            self.assertTrue(r["title"].startswith("[SYNTHETIC]"))

    def test_rejections(self):
        self.bad(lambda d: d.update(content_class="clinical"))
        self.bad(lambda d: d["links"][0].update(pathway_id="synthetic.nope"))
        self.bad(lambda d: d["links"][0].update(finding_id="q_power"))
        self.bad(lambda d: d["links"][0].update(finding_kind="question"))
        self.bad(lambda d: d["links"].append(copy.deepcopy(d["links"][0])))
        self.bad(lambda d: d["protocol_references"][0].update(title="No prefix"))
        self.bad(lambda d: d["protocol_references"][0].update(body="Real-looking text"))
        self.bad(lambda d: d["links"].__setitem__(slice(0, 1), []))  # t_off protocol id without link
        self.bad(lambda d: d["protocol_references"][0].update(extra=1))

    def test_reload_replaces_links(self):
        conn = linked_db()
        with tempfile.TemporaryDirectory() as tmp:
            d = copy.deepcopy(self.links)
            d["protocol_references"][0]["title"] = "[SYNTHETIC] changed title"
            p = Path(tmp) / "links.json"
            p.write_text(json.dumps(d), encoding="utf-8")
            self.assertTrue(load_synthetic_fixtures(conn, FIXTURES / "synthetic_reference_fixtures.json",
                                                    FIXTURES / "synthetic_assessment_pathways.json", links_file=p))
        n = conn.execute("SELECT COUNT(*) FROM protocol_references").fetchone()[0]
        self.assertEqual(n, len(self.links["protocol_references"]))
        conn.close()


if __name__ == "__main__":
    unittest.main()
