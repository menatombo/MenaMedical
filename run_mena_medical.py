"""Launch the Mena Medical development prototype.

Usage (from any working directory):
    <python> C:\\path\\to\\MenaMedical\\run_mena_medical.py [--smoke-test | --status] [--data-dir DIR]

Resources are resolved from this file's folder, not the current directory.
"""

import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from mena_medical.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
