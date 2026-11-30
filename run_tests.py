"""Run the Mena Medical automated test suite (standard-library unittest).

Usage (from any working directory):
    <python> C:\\path\\to\\MenaMedical\\run_tests.py
"""

import sys
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(APP_ROOT / "tests"), top_level_dir=str(APP_ROOT))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
