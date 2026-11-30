import shutil
import unittest

from mena_medical.services import AppServices
from tests.helpers import TempAppRoot


class ServiceInitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot()

    def tearDown(self):
        self.tmp.cleanup()

    def test_starts_without_model_runtime_or_network(self):
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertTrue(s.status.reference_ready)
            self.assertEqual(s.status.content_class, "synthetic")
            self.assertTrue(s.status.development_build)
            self.assertFalse(s.inference.availability().available)
            self.assertIsNotNone(s.engine)
            st = s.engine.start("synthetic.houseplant_watering", "1.0.0-synthetic")
            self.assertEqual(st.current_node, "q_soil")
            self.assertEqual(len(s.repository.list_topics()), 9)
            self.assertIn("synthetic test content", s.status.summary())
        finally:
            s.close()

    def test_second_start_reuses_database(self):
        s = AppServices.create(self.tmp.paths())
        s.close()
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertEqual(s.status.database_location, "file")
            self.assertTrue(s.status.reference_ready)
        finally:
            s.close()

    def test_corrupted_database_falls_back_to_memory_and_keeps_file(self):
        paths = self.tmp.paths()
        paths.data_dir.mkdir(parents=True)
        paths.database_file.write_bytes(b"garbage, not sqlite" * 100)
        s = AppServices.create(paths)
        try:
            self.assertTrue(s.status.reference_ready)
            self.assertEqual(s.status.database_location, "memory")
            self.assertTrue(any("in-memory" in w for w in s.status.warnings))
            self.assertTrue(paths.database_file.exists())
            self.assertEqual(paths.database_file.read_bytes()[:7], b"garbage")
        finally:
            s.close()

    def test_data_dir_is_a_file_falls_back_to_memory(self):
        blocker = self.tmp.root / "blocked"
        blocker.write_text("not a folder", encoding="utf-8")
        s = AppServices.create(self.tmp.paths(data_dir=blocker / "sub"))
        try:
            self.assertTrue(s.status.reference_ready)
            self.assertEqual(s.status.database_location, "memory")
        finally:
            s.close()

    def test_missing_fixtures_degrade_without_crashing(self):
        shutil.rmtree(self.tmp.root / "knowledge")
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertFalse(s.status.reference_ready)
            self.assertIsNone(s.repository)
            self.assertIsNone(s.engine)
            self.assertIn("unavailable", s.status.summary())
            self.assertFalse(s.inference.availability().available)
        finally:
            s.close()

    def test_corrupted_fixture_degrades(self):
        (self.tmp.root / "knowledge" / "fixtures" / "synthetic_reference_fixtures.json").write_text(
            "{broken", encoding="utf-8")
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertFalse(s.status.reference_ready)
            self.assertIn("FixtureError", s.status.reference_detail)
        finally:
            s.close()

    def test_clinical_request_in_settings_stays_synthetic_with_warning(self):
        (self.tmp.root / "config" / "settings.local.json").write_text(
            '{"content_channel": "clinical", "clinical_release_id": "x", "clinical_content_acknowledged": true}',
            encoding="utf-8")
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertEqual(s.gate.content_class, "synthetic")
            self.assertTrue(s.status.development_build)
            self.assertTrue(any("does not support" in w for w in s.status.warnings))
        finally:
            s.close()

    def test_missing_config_folder_uses_defaults(self):
        shutil.rmtree(self.tmp.root / "config")
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertTrue(s.status.reference_ready)
            self.assertEqual(s.gate.content_class, "synthetic")
        finally:
            s.close()

    def test_settings_data_dir_relative_to_root(self):
        (self.tmp.root / "config" / "settings.local.json").write_text('{"data_dir": "alt data"}', encoding="utf-8")
        s = AppServices.create(self.tmp.paths())
        try:
            self.assertEqual(s.paths.data_dir, (self.tmp.root / "alt data").resolve())
            self.assertTrue(s.paths.database_file.is_file())
        finally:
            s.close()

    def test_forced_fallback_search_mode_reported(self):
        s = AppServices.create(self.tmp.paths(), use_fts=False)
        try:
            self.assertEqual(s.status.search_mode, "basic")
            self.assertTrue(s.repository.search("amber"))
        finally:
            s.close()
