"""Compact regression guards for the seven code-review findings and for
publication hygiene of the public documentation. Synthetic data only."""

import copy
import re
import unittest

from mena_medical.assessment.definition import UNKNOWN, Truth, parse_pathway
from mena_medical.assessment.engine import AssessmentEngine
from mena_medical.config import ContentGate
from mena_medical.content.repository import ContentRepository
from mena_medical.db.content_admin import withdraw_pathway
from mena_medical.db.migrations import split_statements
from mena_medical.errors import PathwayDefinitionError, PathwayNotCurrentError, StateValidationError
from tests.helpers import REAL_ROOT, robot_definition
from tests.test_repository_search import loaded_db

ROBOT = ("synthetic.robot_maintenance", "1.0.0-synthetic")

PUBLIC_DOCS = ["docs/ARCHITECTURE.md", "docs/ROADMAP.md", "docs/CLINICAL_CONTENT_GOVERNANCE.md",
               "docs/SECURITY_AND_FAILURE_MODES.md", "docs/LOCAL_SETUP.md", "models/MODEL_INVENTORY.md",
               "models/MODEL_MANIFEST.md"]
PRIVATE_DOC_NAMES = ["BUILD_CHECKPOINT", "MANUAL_SMOKE_TEST", "IMPLEMENTATION_ROADMAP", "IMPLEMENTATION_LOG",
                     "ENGINEERING_HANDOFF", "docs/private", ".private."]
# Owner-designated private documents are named only in the ignored file
# docs/private/private_paths.txt (and excluded via the local exclude file), so
# this public test does not reveal their names.
_PRIVATE_PATHS = REAL_ROOT / "docs" / "private" / "private_paths.txt"
PRIVATE_PATHS = ([l.strip() for l in _PRIVATE_PATHS.read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.startswith("#")] if _PRIVATE_PATHS.exists() else [])
PRIVATE_DOC_NAMES += PRIVATE_PATHS
# Generic markers of private material. Project-specific markers (names,
# machine names, hardware, tooling) can be listed one regular expression per
# line in the gitignored file docs/private/private_markers.txt; they are added
# when that file exists, so the published test itself reveals nothing.
PRIVATE_MARKERS = [r"[A-Za-z]:\\Users\\", r"/workspace/", r"/home/[a-z]", r"DESKTOP-[A-Z0-9]{5,}",
                   r"\bsubagent", r"\bassignment\b", r"\bproject manager\b", r"\bCTO\b",
                   r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.(com|org|net)\b"]
_EXTRA = REAL_ROOT / "docs" / "private" / "private_markers.txt"
if _EXTRA.exists():
    PRIVATE_MARKERS += [l.strip() for l in _EXTRA.read_text(encoding="utf-8").splitlines()
                        if l.strip() and not l.startswith("#")]


class FindingRegressions(unittest.TestCase):
    def setUp(self):
        self.conn = loaded_db()
        self.repo = ContentRepository(self.conn, ContentGate.synthetic())
        self.engine = AssessmentEngine(self.repo.load_pathway_for_engine, self.repo.pathway_status)

    def tearDown(self):
        self.conn.close()

    def test_1_negation_of_unknown_is_unknown(self):
        p = parse_pathway(robot_definition())
        eq = p.escalations[0].when
        from mena_medical.assessment.definition import Predicate
        neg = Predicate("not", children=(eq,))
        self.assertIs(neg.evaluate3({"q_glitter": UNKNOWN}), Truth.UNKNOWN)
        self.assertIs(neg.evaluate3({}), Truth.UNKNOWN)

    def test_2_tampered_state_rejected(self):
        s = self.engine.submit(self.engine.submit(self.engine.start(*ROBOT), "q_power", "on"), "q_beeps", 16)
        d = s.to_dict()
        d["active_escalations"] = []
        with self.assertRaises(StateValidationError):
            self.engine.restore(d)

    def test_3_withdrawn_content_blocks_progression(self):
        s = self.engine.submit(self.engine.start(*ROBOT), "q_power", "on")
        withdraw_pathway(self.conn, *ROBOT, "regression", "tester")
        with self.assertRaises(PathwayNotCurrentError):
            self.engine.submit(s, "q_beeps", 1)

    def test_4_unhashable_ids_raise_definition_error(self):
        d = robot_definition()
        d["start"] = ["q_power"]
        with self.assertRaises(PathwayDefinitionError):
            parse_pathway(d)

    def test_5_trigger_and_literal_semicolons(self):
        sql = ("CREATE TABLE t(x);\nCREATE TRIGGER g AFTER INSERT ON t BEGIN SELECT 'a;b'; SELECT 1; END;\n"
               "INSERT INTO t VALUES ('c;d');")
        self.assertEqual(len(split_statements(sql)), 3)

    def test_6_search_modes_agree(self):
        fallback = ContentRepository(self.conn, ContentGate.synthetic(), use_fts=False)
        self.repo.rebuild_search_index()
        for q in ("lant", "ante", "amber lantern", "frac"):
            self.assertEqual([r.record_id for r in self.repo.search(q)], [r.record_id for r in fallback.search(q)])


class PublicationHygiene(unittest.TestCase):
    """The documents allowed for publication must not contain private
    material or link to private documents (finding 7 follow-up)."""

    def test_public_docs_exist_and_are_clean(self):
        checked = 0
        for rel in PUBLIC_DOCS:
            path = REAL_ROOT / rel
            if not path.exists():
                continue  # e.g. a distribution without docs
            checked += 1
            text = path.read_text(encoding="utf-8-sig")
            for pattern in PRIVATE_MARKERS:
                self.assertIsNone(re.search(pattern, text, re.IGNORECASE), f"{rel}: {pattern}")
            for name in PRIVATE_DOC_NAMES:
                self.assertNotIn(name, text, f"{rel} mentions private document {name}")
        if checked == 0:
            self.skipTest("public docs not present")

    def test_gitignore_keeps_private_material_out(self):
        path = REAL_ROOT / ".gitignore"
        if not path.exists():
            self.skipTest(".gitignore not present")
        lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines()]
        for required in ("docs/BUILD_CHECKPOINT.md", "docs/IMPLEMENTATION_ROADMAP.md", "docs/MANUAL_SMOKE_TEST.md",
                         "docs/IMPLEMENTATION_LOG.md", "docs/ENGINEERING_HANDOFF.md", "docs/private/",
                         "data/", "models/*"):
            self.assertIn(required, lines)
        for private in PRIVATE_PATHS:  # must be excluded locally, not named in the public ignore file
            self.assertNotIn(private, lines)
        for public in PUBLIC_DOCS + [".gitignore"]:
            self.assertNotIn(public, lines, f"{public} must not be ignored")
        for marker in PRIVATE_MARKERS[:4]:
            self.assertIsNone(re.search(marker, "\n".join(lines), re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()
