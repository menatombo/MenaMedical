"""Clean-checkout-style check: run the test suite from a temporary copy of the
public file set only.

The public set is computed with the same ignore matcher as
``scripts/publication_audit.py`` (root ``.gitignore`` plus the local exclude
file). Only those files are copied to a new temporary folder; nothing private,
no local data, models, runtimes or caches. The suite is then run there with
``python -B run_tests.py`` and the result, including every skipped test and
its reason, is printed. The temporary copy is deleted afterwards unless
``--keep`` is given.

This proves that the public set runs without private files. Tests that need
private material skip themselves with an explicit reason; any other skip or
failure is reported.

Usage:  python -B scripts/public_set_check.py [--root PATH] [--exclude-file PATH] [--keep]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publication_audit import PRIVATE_PATHS_FILE, IgnoreMatcher  # noqa: E402

PRIVATE_DIR = Path(PRIVATE_PATHS_FILE).parent.as_posix() + "/"  # the private notes folder


def public_set(root: Path, exclude_file: Optional[Path]) -> List[str]:
    matcher = IgnoreMatcher(root, exclude_file=exclude_file)
    files = matcher.public_files()
    private_list = root / PRIVATE_PATHS_FILE
    if private_list.is_file():
        private = [ln.strip() for ln in private_list.read_text(encoding="utf-8").splitlines()
                   if ln.strip() and not ln.startswith("#")]
        leaked = [p for p in private if p in files]
        if leaked:
            raise SystemExit(f"Refusing to run: {len(leaked)} private path(s) would be copied. "
                             "Check the ignore rules first (scripts/publication_audit.py).")
    if any(f.startswith(PRIVATE_DIR) for f in files):
        raise SystemExit("Refusing to run: the private notes folder is not excluded by the ignore rules.")
    return files


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--exclude-file", default=None, help="Local exclude file (default: the working copy's own).")
    ap.add_argument("--keep", action="store_true", help="Keep the temporary copy for inspection.")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    files = public_set(root, Path(args.exclude_file) if args.exclude_file else None)
    dest = Path(tempfile.mkdtemp(prefix="mena public set "))
    try:
        for rel in files:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, target)
        env = {k: v for k, v in os.environ.items() if not k.startswith("MENA_MEDICAL_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run([sys.executable, "-B", "run_tests.py"], cwd=str(dest), env=env,
                              capture_output=True, text=True, timeout=1800)
        output = proc.stdout + proc.stderr
        ran = re.findall(r"^Ran (\d+) tests? in", output, re.MULTILINE)
        status = re.findall(r"^(OK.*|FAILED.*)$", output, re.MULTILINE)
        skipped = re.findall(r"^(\S+) \(([\w.]+)\)[^\n]*?\.\.\. skipped '([^']*)'", output, re.MULTILINE)
        private_files_present = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*")
                                       if p.is_file() and p.relative_to(dest).as_posix().startswith(PRIVATE_DIR))
        print(f"Public files copied: {len(files)}")
        print(f"Private files present in the copy: {len(private_files_present)}")
        print(f"Tests run: {ran[-1] if ran else 'unknown'}")
        print(f"Result: {status[-1] if status else 'unknown'} (exit code {proc.returncode})")
        print(f"Skipped: {len(skipped)}")
        for name, cls, reason in skipped:
            print(f"  - {cls}: {reason}")
        if proc.returncode != 0:
            print("\n--- test output (tail) ---")
            print("\n".join(output.splitlines()[-60:]))
        return proc.returncode
    finally:
        if args.keep:
            print(f"Kept: {dest}")
        else:
            shutil.rmtree(dest, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
