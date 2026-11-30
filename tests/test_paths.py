import os
import tempfile
import unittest
from pathlib import Path

from mena_medical.paths import DATA_DIR_ENV, AppPaths, default_app_root
from mena_medical.services import AppServices
from tests.helpers import TempAppRoot


class PortablePathTests(unittest.TestCase):
    def test_default_root_is_package_parent_not_cwd(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as elsewhere:
            os.chdir(elsewhere)
            try:
                paths = AppPaths.discover(env={})
            finally:
                os.chdir(old)
        self.assertEqual(paths.root, default_app_root())
        self.assertTrue((paths.root / "mena_medical" / "__init__.py").is_file())
        self.assertEqual(paths.data_dir, paths.root / "data")
        self.assertEqual(paths.data_dir_source, "default")

    def test_resources_are_under_root(self):
        paths = AppPaths.discover(env={})
        for p in (paths.knowledge_dir, paths.fixtures_dir, paths.config_dir, paths.models_dir,
                  paths.runtime_dir, paths.database_file, paths.default_model_file):
            self.assertTrue(str(p).startswith(str(paths.root)), p)

    def test_relative_data_dir_resolves_against_root_not_cwd(self):
        tmp = TempAppRoot()
        old = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            paths = tmp.paths(data_dir="my data")
            self.assertEqual(paths.data_dir, (tmp.root / "my data").resolve())
            self.assertEqual(paths.data_dir_source, "explicit")
        finally:
            os.chdir(old)
            tmp.cleanup()

    def test_env_override(self):
        with tempfile.TemporaryDirectory(prefix="env data ") as d:
            paths = AppPaths.discover(env={DATA_DIR_ENV: d})
            self.assertEqual(paths.data_dir, Path(d).resolve())
            self.assertEqual(paths.data_dir_source, "env")

    def test_full_startup_in_root_with_spaces_from_other_cwd(self):
        tmp = TempAppRoot()
        old = os.getcwd()
        try:
            self.assertIn(" ", str(tmp.root))
            os.chdir(tempfile.gettempdir())
            services = AppServices.create(tmp.paths())
            try:
                self.assertTrue(services.status.reference_ready, services.status.reference_detail)
                self.assertEqual(services.status.database_location, "file")
                self.assertTrue(services.paths.database_file.is_file())
                self.assertTrue(str(services.paths.database_file).startswith(str(tmp.root)))
            finally:
                services.close()
        finally:
            os.chdir(old)
            tmp.cleanup()
