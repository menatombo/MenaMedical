"""Shared test helpers. All fixtures used here are synthetic and nonmedical."""

import copy
import json
import shutil
import tempfile
from pathlib import Path

from mena_medical.paths import AppPaths, default_app_root

REAL_ROOT = default_app_root()
FIXTURES = REAL_ROOT / "knowledge" / "fixtures"


class TempAppRoot:
    """A throwaway application root whose path contains spaces, with copies of
    the shipped knowledge fixtures and config."""

    def __init__(self, copy_fixtures=True, copy_config=True):
        self._base = tempfile.mkdtemp(prefix="mena medical test ")
        self.root = Path(self._base) / "Mena Medical App Root"
        self.root.mkdir()
        if copy_fixtures:
            shutil.copytree(REAL_ROOT / "knowledge", self.root / "knowledge")
        if copy_config:
            shutil.copytree(REAL_ROOT / "config", self.root / "config",
                            ignore=shutil.ignore_patterns("*.local.*", "local*"))

    def paths(self, data_dir=None):
        return AppPaths.discover(root=self.root, data_dir=data_dir, env={})

    def cleanup(self):
        shutil.rmtree(self._base, ignore_errors=True)


def load_json(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def robot_definition():
    data = load_json("synthetic_assessment_pathways.json")
    return copy.deepcopy(next(p for p in data["pathways"] if p["pathway_id"] == "synthetic.robot_maintenance"))


def plant_definition():
    data = load_json("synthetic_assessment_pathways.json")
    return copy.deepcopy(next(p for p in data["pathways"] if p["pathway_id"] == "synthetic.houseplant_watering"))
