"""FTS5 and the fallback must return identical results for the same query.
Synthetic, nonmedical content only."""

import unittest

from mena_medical.config import ContentGate
from mena_medical.content.repository import SEARCH_MODE_FALLBACK, SEARCH_MODE_FTS5, ContentRepository
from mena_medical.content.search import build_haystack, token_prefix_match, tokenize
from tests.test_repository_search import loaded_db

# Extra synthetic rows exercising punctuation, underscores, digits and non-ASCII.
EXTRA = [
    ("synthetic.parity.01", "[SYNTHETIC] Parity row one",
     "SYNTHETIC TEST FIXTURE \u2014 NOT MEDICAL GUIDANCE. snake_case_word dash-joined 50%off x2y3 caf\u00e9 na\u00efve"),
    ("synthetic.parity.02", "[SYNTHETIC] Parity row two",
     "SYNTHETIC TEST FIXTURE \u2014 NOT MEDICAL GUIDANCE. \u0394\u03ad\u03bb\u03c4\u03b1 \u043b\u0430\u043c\u043f\u0430 "
     "Stra\u00dfe \u00c9COLE emoji\U0001F600word under__score"),
    ("synthetic.parity.03", "[SYNTHETIC] Parity row three",
     "SYNTHETIC TEST FIXTURE \u2014 NOT MEDICAL GUIDANCE. amberish lanternfish marble-lantern MARBLED"),
]

QUERIES = [
    "amber", "AMBER-LANTERN", "lantern", "lant", "ante", "mber", "marb", "marble lantern", "marble-lantern",
    "synthetic", "fixture guidance", "not medical", "snake", "case", "snake_case", "_case", "word", "dash", "joined",
    "50", "50%", "off", "x2", "y3", "caf\u00e9", "cafe", "caf", "na\u00efve", "naive", "\u03b4\u03ad\u03bb",
    "\u0394\u0388\u039b\u03a4\u0391", "\u043b\u0430\u043c", "stra\u00dfe", "strasse", "\u00e9cole", "ecole",
    "emoji", "\U0001F600", "under", "score", "fracture", "broken", "burn", "zzz", "", "   ", "\"", "*", "OR",
    "amber OR cobalt", "NEAR(amber cobalt)", "amber*", "-amber", "lantern lantern", "row one", "parity",
    "parity three", "marbled", "amberish", "lanternf", "nickel-lantern opal-lantern",
]


def add_extra(conn):
    release = conn.execute("SELECT release_id FROM content_releases WHERE content_class='synthetic'").fetchone()[0]
    source = conn.execute("SELECT source_id FROM sources WHERE content_class='synthetic'").fetchone()[0]
    for i, (rid, title, body) in enumerate(EXTRA):
        conn.execute(
            "INSERT INTO reference_records(record_id, topic_id, release_id, content_class, is_synthetic, title,"
            " body, source_id, current_revision, review_status, is_withdrawn, language, sort_order, created_at,"
            " updated_at) VALUES (?, 'burns', ?, 'synthetic', 1, ?, ?, ?, 1, 'draft', 0, 'en', ?, 'now', 'now')",
            (rid, release, title, body, source, 100 + i))


class ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = loaded_db()
        add_extra(cls.conn)
        gate = ContentGate.synthetic()
        cls.fts = ContentRepository(cls.conn, gate)
        cls.fallback = ContentRepository(cls.conn, gate, use_fts=False)
        cls.fts.rebuild_search_index()
        cls.fallback.rebuild_search_index()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_modes(self):
        self.assertEqual(self.fallback.search_mode, SEARCH_MODE_FALLBACK)
        if not self.fts.fts_available:
            self.skipTest("SQLite build lacks FTS5; parity is checked against the Python reference only")
        self.assertEqual(self.fts.search_mode, SEARCH_MODE_FTS5)

    def reference(self, query):
        """Pure-Python statement of the matching rule, used as the oracle."""
        tokens = tokenize(query)
        if not tokens:
            return []
        rows = self.conn.execute(
            "SELECT r.record_id, r.title, r.body, t.title AS tt, t.aliases FROM reference_records r"
            " JOIN topics t ON t.topic_id = r.topic_id WHERE r.content_class = 'synthetic' AND r.is_withdrawn = 0"
            " ORDER BY t.sort_order, r.sort_order, r.record_id").fetchall()
        out = []
        for r in rows:
            hay = build_haystack(r["tt"], r["aliases"], r["title"], r["body"]).split()
            if all(any(tok.startswith(q) for tok in hay) for q in tokens):
                out.append(r["record_id"])
        return out

    def test_same_results_for_every_query(self):
        for q in QUERIES:
            with self.subTest(query=q):
                fb = [(r.kind, r.topic_id, r.record_id) for r in self.fallback.search(q, limit=100)]
                self.assertEqual([r for k, _, r in fb if k == "record"], self.reference(q)[:100 - sum(
                    1 for k, _, _ in fb if k == "topic")])
                if self.fts.fts_available:
                    ft = [(r.kind, r.topic_id, r.record_id) for r in self.fts.search(q, limit=100)]
                    self.assertEqual(ft, fb)

    def test_prefix_not_substring(self):
        for repo in (self.fallback, self.fts):
            ids = {r.record_id for r in repo.search("ante", limit=100)}
            self.assertNotIn("synthetic.parity.03", ids)
            ids = {r.record_id for r in repo.search("lantern", limit=100)}
            self.assertIn("synthetic.parity.03", ids)  # "lanternfish" and "marble-lantern"

    def test_diacritics_are_significant_in_both(self):
        for repo in (self.fallback, self.fts):
            self.assertIn("synthetic.parity.01", {r.record_id for r in repo.search("caf\u00e9", limit=100)})
            self.assertNotIn("synthetic.parity.01", {r.record_id for r in repo.search("cafe", limit=100)})

    def test_topic_matching_is_token_prefix(self):
        self.assertTrue(token_prefix_match(["frac"], "Broken bones fracture"))
        self.assertFalse(token_prefix_match(["ractu"], "Broken bones fracture"))
        self.assertEqual(
            [r.topic_id for r in self.fallback.search("frac") if r.kind == "topic"],
            [r.topic_id for r in self.fts.search("frac") if r.kind == "topic"])

    def test_limit_applies_identically(self):
        for n in (1, 3, 7):
            self.assertEqual([r.record_id for r in self.fallback.search("synthetic", limit=n)],
                             [r.record_id for r in self.fts.search("synthetic", limit=n)])


if __name__ == "__main__":
    unittest.main()
