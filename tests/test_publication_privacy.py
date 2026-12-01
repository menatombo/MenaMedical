"""Publication privacy: the local ignore matcher used by
scripts/publication_audit.py, and the real repository's exclusion of private
originals. No Git commands are run; the exclude file is only read."""

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import REAL_ROOT

_spec = importlib.util.spec_from_file_location("publication_audit", REAL_ROOT / "scripts" / "publication_audit.py")
audit = importlib.util.module_from_spec(_spec)
sys.modules["publication_audit"] = audit
_spec.loader.exec_module(audit)

_PRIVATE_PATHS = REAL_ROOT / "docs" / "private" / "private_paths.txt"
PRIVATE_PATHS = ([l.strip() for l in _PRIVATE_PATHS.read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.startswith("#")] if _PRIVATE_PATHS.exists() else [])


class MatcherSemanticsTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="mm audit "))
        self.exclude = self.dir.parent / (self.dir.name + "-exclude")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.exclude.exists():
            self.exclude.unlink()

    def matcher(self, gitignore, exclude=""):
        (self.dir / ".gitignore").write_text(gitignore, encoding="utf-8")
        self.exclude.write_text(exclude, encoding="utf-8")
        return audit.IgnoreMatcher(self.dir, exclude_file=self.exclude)

    def test_rules(self):
        m = self.matcher("build/\n*.log\n!keep.log\n/rootonly.txt\ndocs/private/\nmodels/*\n!models/README.md\n"
                         "a/**/z.txt\n# comment\n\\#literal\n", "secret.md\nnotes/\n")
        cases = {
            ("build", True): True, ("build/x.py", False): True, ("src/build", True): True,
            ("app.log", False): True, ("keep.log", False): False, ("deep/keep.log", False): False,
            ("rootonly.txt", False): True, ("sub/rootonly.txt", False): False,
            ("docs/private/a.md", False): True, ("docs/public.md", False): False,
            ("models/w.gguf", False): True, ("models/README.md", False): False,
            ("a/z.txt", False): True, ("a/b/c/z.txt", False): True, ("#literal", False): True,
            ("secret.md", False): True, ("x/secret.md", False): True, ("notes/n.md", False): True,
            (".git/config", False): True, ("README.md", False): False,
        }
        for (path, is_dir), expected in cases.items():
            self.assertEqual(m.ignored(path, is_dir), expected, path)

    def test_gitignore_negation_beats_exclude_file(self):
        m = self.matcher("!secret.md\n", "secret.md\n")
        self.assertFalse(m.ignored("secret.md"))

    def test_excluded_parent_cannot_be_reincluded(self):
        m = self.matcher("private/\n!private/ok.md\n")
        self.assertTrue(m.ignored("private/ok.md"))

    def test_public_listing_and_manifest(self):
        (self.dir / "keep.md").write_text("hello", encoding="utf-8")
        (self.dir / "build").mkdir()
        (self.dir / "build" / "x.bin").write_bytes(b"\0")
        (self.dir / "secret.md").write_text("hidden", encoding="utf-8")
        m = self.matcher("build/\n", "secret.md\n")
        self.assertEqual(m.public_files(), [".gitignore", "keep.md"])

    def test_audit_flags_markers(self):
        (self.dir / "bad.md").write_text("path C:\\Users\\someone\\x and key ghp_" + "a" * 30 + "\n",
                                         encoding="utf-8")
        f = audit.audit_file(self.dir, "bad.md", [], [])
        self.assertTrue(any(x.startswith("absolute-path") for x in f))
        self.assertTrue(any(x.startswith("credential") for x in f))


class RealRepositoryTests(unittest.TestCase):
    def test_private_names_not_in_public_gitignore(self):
        gi = REAL_ROOT / ".gitignore"
        if not gi.exists() or not PRIVATE_PATHS:
            self.skipTest("no .gitignore or no private path list in this distribution")
        lines = [l.strip() for l in gi.read_text(encoding="utf-8").splitlines()]
        for p in PRIVATE_PATHS:
            self.assertNotIn(p, lines)

    def test_private_originals_excluded_by_combined_rules(self):
        exclude = REAL_ROOT / ".git" / "info" / "exclude"
        if not exclude.exists() or not PRIVATE_PATHS:
            self.skipTest("no local exclude file or private path list (not a working copy)")
        m = audit.IgnoreMatcher(REAL_ROOT)
        for p in PRIVATE_PATHS + audit.REQUIRED_EXCLUDED:
            self.assertTrue(m.ignored(p), p)
        only_gitignore = audit.IgnoreMatcher(REAL_ROOT, exclude_file=REAL_ROOT / "__no_such_exclude_file__")
        for p in PRIVATE_PATHS:
            self.assertFalse(only_gitignore.ignored(p), f"{p} should be excluded locally, not publicly")
        public = set(m.public_files())
        for p in PRIVATE_PATHS:
            self.assertNotIn(p, public)
        self.assertFalse(any(x.startswith("docs/private/") for x in public))

    def test_public_tree_audit_is_clean(self):
        if not (REAL_ROOT / ".gitignore").exists():
            self.skipTest("no .gitignore in this distribution")
        if PRIVATE_PATHS and not (REAL_ROOT / ".git" / "info" / "exclude").exists():
            self.skipTest("private path list present but no local exclude file (not a working copy)")
        result = audit.run(REAL_ROOT)
        bad = {r["path"]: r["findings"] for r in result["rows"] if r["findings"]}
        self.assertEqual(bad, {})
        self.assertEqual(result["leaked"], [])
        self.assertTrue(all(result["exclusion"].values()), result["exclusion"])


if __name__ == "__main__":
    unittest.main()
