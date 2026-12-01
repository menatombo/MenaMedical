"""Local publication audit (no Git commands, no network, standard library only).

What it does:
1. Builds an ignore matcher from the repository's ``.gitignore`` and its
   local exclude file (``.git/info/exclude``), following Git's documented
   pattern rules: last match wins, ``!`` re-includes, trailing ``/`` matches
   directories only, patterns containing ``/`` are anchored, ``**`` spans
   directories, a file under an excluded directory can never be re-included,
   and ``.gitignore`` takes precedence over the local exclude file.
   The ``.git`` directory is only *read*; nothing in it is modified.
2. Lists the files the matcher would allow (the intended public set).
3. Scans each public file for identifying information, credentials, internal
   instructions, absolute paths, embedded metadata and references to private
   documents. Project-specific markers and private file names are read from
   optional private files under ``docs/private/`` so that this script itself
   names nothing private.
4. Verifies that required private paths are excluded.
5. Writes a Markdown manifest (sizes, SHA-256, audit result) when ``--write``
   is given.

An ignore matcher is not proof of publication safety: tracked files, staged
content and history must be inspected separately by the publisher.

Usage:  python scripts/publication_audit.py [--root DIR] [--write docs/PUBLICATION_MANIFEST.md]
Exit code 0 = no findings and every required private path excluded.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

PRIVATE_MARKER_FILE = "docs/private/private_markers.txt"     # one regex per line
PRIVATE_PATHS_FILE = "docs/private/private_paths.txt"        # one repo-relative path per line
MANIFEST_DEFAULT = "docs/PUBLICATION_MANIFEST.md"

# Private material that must always stay excluded (generic names only; any
# project-specific private paths are listed in PRIVATE_PATHS_FILE).
REQUIRED_EXCLUDED = [
    "docs/BUILD_CHECKPOINT.md", "docs/IMPLEMENTATION_LOG.md", "docs/ENGINEERING_HANDOFF.md",
    "docs/IMPLEMENTATION_ROADMAP.md", "docs/MANUAL_SMOKE_TEST.md", "docs/private/README.private.md",
    "docs/private/private_markers.txt", "docs/private/private_paths.txt", ".env/python.exe", "models/x.gguf",
    "runtime/llama-server.exe", "data/mena_medical_dev.sqlite3", "logs/app.log", "tools/x.exe",
]

# Files that define the generic scan patterns themselves; they are still
# checked for identity, credentials and private file names.
PATTERN_DEFINITION_FILES = {"scripts/publication_audit.py", "tests/test_review_regressions.py",
                            "tests/test_publication_privacy.py"}

GENERIC = {
    "identity": [r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.(com|org|net|io|edu)\b", r"DESKTOP-[A-Z0-9]{5,}",
                 r"\bLAPTOP-[A-Z0-9]{5,}"],
    "credential": [r"AKIA[0-9A-Z]{16}", r"\bgh[pousr]_[A-Za-z0-9]{20,}", r"\bgithub_pat_[A-Za-z0-9_]{20,}",
                   r"\bsk-[A-Za-z0-9]{20,}", r"\bhf_[A-Za-z0-9]{20,}", r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
                   r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*"
                   r"['\"][^'\"\s]{6,}['\"]"],
    "internal-instruction": [r"\bsubagent", r"\bsystem prompt\b", r"\byou are an? (ai|assistant|agent)\b",
                             r"\bassignment\b", r"\bproject manager\b", r"\bCTO\b", r"\bdo not tell the user\b"],
    "absolute-path": [r"\b[A-Za-z]:\\\\?Users\\\\?", r"/workspace/", r"/home/[a-z]", r"/Users/[A-Za-z]",
                      r"\b[A-Za-z]:/Users/"],
    "private-reference": [r"BUILD_CHECKPOINT", r"IMPLEMENTATION_LOG", r"ENGINEERING_HANDOFF", r"IMPLEMENTATION_ROADMAP",
                          r"MANUAL_SMOKE_TEST", r"docs/private", r"\.private\.(md|txt)"],
}
METADATA_KEYS = re.compile(r'(?i)"(author|creator|producer|last_modified_by|generator|machine|hostname|username)"\s*:')
TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".yml", ".yaml", ".sql", ".ps1", ".toml", ".cfg", ".ini", ""}


# ---------------------------------------------------------------------------
# Ignore matcher
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Rule:
    regex: "re.Pattern[str]"
    negate: bool
    dir_only: bool
    source: str
    line: int
    text: str


def _glob_to_regex(pat: str) -> str:
    i, out = 0, []
    while i < len(pat):
        c = pat[i]
        if c == "*":
            if pat.startswith("**", i):
                before_ok = i == 0 or pat[i - 1] == "/"
                after = pat[i + 2:i + 3]
                if before_ok and after in ("/", ""):
                    if after == "/":
                        out.append("(?:.*/)?")
                        i += 3
                    else:
                        out.append(".*")
                        i += 2
                    continue
            out.append("[^/]*")
            i += 1
            while i < len(pat) and pat[i] == "*":
                i += 1
            continue
        if c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pat.find("]", i + 2 if pat[i + 1:i + 2] in ("!", "^") else i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = pat[i + 1:j]
                if body[:1] in ("!", "^"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j
        elif c == "\\" and i + 1 < len(pat):
            i += 1
            out.append(re.escape(pat[i]))
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def parse_rules(text: str, source: str) -> List[Rule]:
    rules = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip("\r")
        stripped = re.sub(r"(?<!\\)\s+$", "", line)
        if not stripped or stripped.startswith("#"):
            continue
        negate = stripped.startswith("!")
        pat = stripped[1:] if negate else stripped
        if pat.startswith("\\#") or pat.startswith("\\!"):
            pat = pat[1:]
        dir_only = pat.endswith("/")
        pat = pat.rstrip("/")
        if not pat:
            continue
        anchored = "/" in pat
        pat = pat.lstrip("/")
        body = _glob_to_regex(pat)
        regex = re.compile(("^" if anchored else "^(?:.*/)?") + body + "$")
        rules.append(Rule(regex, negate, dir_only, source, n, stripped))
    return rules


class IgnoreMatcher:
    """Root .gitignore (higher precedence) + local exclude file (lower)."""

    def __init__(self, root: Path, exclude_file: Optional[Path] = None, use_gitignore: bool = True):
        self.root = Path(root)
        gi = self.root / ".gitignore" if use_gitignore else self.root / "__no_such_gitignore__"
        ex = Path(exclude_file) if exclude_file is not None else self.root / ".git" / "info" / "exclude"
        self.levels: List[List[Rule]] = [
            parse_rules(gi.read_text(encoding="utf-8-sig"), ".gitignore") if gi.is_file() else [],
            parse_rules(ex.read_text(encoding="utf-8-sig"), ".git/info/exclude") if ex.is_file() else [],
        ]

    def _decide(self, rel: str, is_dir: bool) -> Optional[Rule]:
        for rules in self.levels:
            hit = None
            for r in rules:
                if r.dir_only and not is_dir:
                    continue
                if r.regex.match(rel):
                    hit = r
            if hit is not None:
                return hit
        return None

    def explain(self, rel: str, is_dir: bool = False) -> Tuple[bool, Optional[Rule]]:
        """(ignored, deciding rule). Parent directories are checked first."""
        parts = rel.strip("/").split("/")
        for k in range(1, len(parts)):
            parent = "/".join(parts[:k])
            if parent == ".git":
                return True, None
            r = self._decide(parent, True)
            if r is not None and not r.negate:
                return True, r
        if parts[0] == ".git":
            return True, None
        r = self._decide("/".join(parts), is_dir)
        return (r is not None and not r.negate), r

    def ignored(self, rel: str, is_dir: bool = False) -> bool:
        return self.explain(rel, is_dir)[0]

    def public_files(self) -> List[str]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            base = Path(dirpath).relative_to(self.root).as_posix()
            base = "" if base == "." else base + "/"
            dirnames[:] = sorted(d for d in dirnames if not self.ignored(base + d, True))
            for f in sorted(filenames):
                if not self.ignored(base + f, False):
                    out.append(base + f)
        return sorted(out)


# ---------------------------------------------------------------------------
# Content audit
# ---------------------------------------------------------------------------
def _read_list(root: Path, rel: str) -> List[str]:
    p = root / rel
    if not p.is_file():
        return []
    return [l.strip() for l in p.read_text(encoding="utf-8-sig").splitlines() if l.strip() and not l.startswith("#")]


def audit_file(root: Path, rel: str, private_markers: Sequence[str], private_names: Sequence[str]) -> List[str]:
    data = (root / rel).read_bytes()
    findings: List[str] = []
    suffix = Path(rel).suffix.lower()
    if suffix not in TEXT_SUFFIXES and rel not in ("LICENSE",):
        findings.append("metadata: non-text file type needs manual review")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return findings + ["metadata: not UTF-8 text (binary or embedded metadata needs manual review)"]
    if text.startswith("\ufeff"):
        findings.append("metadata: UTF-8 byte-order mark")
    lines = text.splitlines()

    def scan(category: str, patterns: Sequence[str], flags=re.IGNORECASE):
        for pat in patterns:
            rx = re.compile(pat, flags)
            hits = [str(i) for i, l in enumerate(lines, 1) if rx.search(l)]
            if hits:
                findings.append(f"{category}: line(s) {', '.join(hits[:8])}")

    scan("identity", list(private_markers))
    scan("credential", GENERIC["credential"], 0)
    scan("private-reference", [re.escape(n) for n in private_names] and
         ["|".join(re.escape(n) for n in private_names)])
    if rel not in PATTERN_DEFINITION_FILES:
        scan("identity", GENERIC["identity"])
        scan("absolute-path", GENERIC["absolute-path"])
        # The ignore file and the generated manifest must name the generic private paths they
        # exclude or verify (these generic names are already public in .gitignore).
        if rel not in (".gitignore", MANIFEST_DEFAULT):
            scan("internal-instruction", GENERIC["internal-instruction"])
            scan("private-reference", GENERIC["private-reference"])
        hits = [str(i) for i, l in enumerate(lines, 1) if METADATA_KEYS.search(l)]
        if hits:
            findings.append(f"metadata: identity-like keys on line(s) {', '.join(hits[:8])}")
    return list(dict.fromkeys(findings))


def run(root: Path) -> Dict[str, object]:
    root = Path(root).resolve()
    matcher = IgnoreMatcher(root)
    private_markers = _read_list(root, PRIVATE_MARKER_FILE)
    private_paths = _read_list(root, PRIVATE_PATHS_FILE)
    private_names = sorted({Path(p).stem for p in private_paths} | set(private_paths))
    files = matcher.public_files()
    rows = []
    for rel in files:
        data = (root / rel).read_bytes()
        rows.append({"path": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                     "findings": audit_file(root, rel, private_markers, private_names)})
    required = REQUIRED_EXCLUDED + private_paths
    exclusion = {p: matcher.ignored(p) for p in required}
    present_private = [p for p in private_paths if (root / p).exists()]
    leaked = [r["path"] for r in rows if r["path"] in private_paths]
    return {"rows": rows, "exclusion": exclusion, "private_paths_count": len(private_paths),
            "private_present": len(present_private), "leaked": leaked,
            "private_markers_loaded": len(private_markers)}


def write_manifest(result: Dict[str, object], path: Path, manifest_rel: str) -> None:
    rows = [r for r in result["rows"] if r["path"] != manifest_rel]
    clean = sum(1 for r in rows if not r["findings"])
    excl = result["exclusion"]
    lines = [
        "# Publication manifest",
        "",
        "Status: **for review before publication**. Generated locally by `scripts/publication_audit.py`",
        "(standard library only, no Git commands, no network). Synthetic and fictional content only;",
        "this is a development prototype and is not medical guidance.",
        "",
        "An ignore matcher alone does not establish publication safety. Before publishing, the publisher",
        "must independently inspect tracked files, staged content and the full repository history.",
        "Ignore rules do not untrack files that were committed earlier.",
        "",
        "## Summary",
        "",
        f"- Intended public files: {len(rows)} (this manifest itself is excluded from the table because its",
        "  own hash cannot be listed inside it).",
        f"- Files with no audit findings: {clean} of {len(rows)}.",
        f"- Required private paths checked: {len(excl)}; excluded by the combined ignore rules:"
        f" {sum(1 for v in excl.values() if v)} of {len(excl)}.",
        f"- Project-specific private paths (listed only in a private file): {result['private_paths_count']}"
        f" checked, {result['private_present']} present locally, {len(result['leaked'])} in the public set.",
        f"- Project-specific identity markers loaded from a private file: {result['private_markers_loaded']}.",
        "",
        "Checks per file: identifying information (names, user names, machine names, e-mail addresses),",
        "credentials and keys, internal instructions or agent prompts, absolute local paths, embedded",
        "metadata (non-text files, byte-order marks, identity-like keys), and references to private documents.",
        "Hashes are of the working-tree bytes; line-ending conversion at commit time would change them.",
        "",
        "## Public files",
        "",
        "| File | Bytes | SHA-256 | Audit |",
        "|---|---:|---|---|",
    ]
    for r in rows:
        audit = "clean" if not r["findings"] else "; ".join(r["findings"])
        lines.append(f"| `{r['path']}` | {r['size']} | `{r['sha256']}` | {audit} |")
    lines += [
        "",
        "## Excluded categories (contents not listed)",
        "",
        "- Local environments and toolchains (conda environment, tools).",
        "- Model weights, model clones, compiled runtime binaries and download temporaries.",
        "- Writable runtime data (SQLite development database and sidecars), logs and caches.",
        "- Local configuration overrides, secrets, keys and certificates.",
        "- Internal engineering material: build checkpoints, implementation logs and roadmaps, handoffs,",
        "  manual smoke-test notes, private documentation copies, operating instructions, prompts,",
        "  transcripts and private notes.",
        "- Owner-designated private documents, excluded through the local (untracked) exclude file",
        "  rather than the public ignore file, so their names are not published.",
        "",
        "## Required private paths",
        "",
        "| Path | Excluded |",
        "|---|---|",
    ]
    for p, v in excl.items():
        if p in REQUIRED_EXCLUDED:
            lines.append(f"| `{p}` | {'yes' if v else '**NO**'} |")
    lines.append(f"| project-specific private paths ({result['private_paths_count']}) | "
                 f"{'yes' if all(excl[p] for p in excl if p not in REQUIRED_EXCLUDED) else '**NO**'} |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--write", nargs="?", const=MANIFEST_DEFAULT, default=None)
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    result = run(root)
    rows = result["rows"]
    if args.write:
        write_manifest(result, root / args.write, args.write.replace("\\", "/"))
        result = run(root)  # re-run so the summary reflects the written manifest
        rows = result["rows"]
    bad = [r for r in rows if r["findings"]]
    not_excluded = [p for p, v in result["exclusion"].items() if not v]
    print(f"public files: {len(rows)}; with findings: {len(bad)}")
    for r in bad:
        print(f"  {r['path']}: {'; '.join(r['findings'])}")
    print(f"required private paths excluded: {sum(result['exclusion'].values())}/{len(result['exclusion'])}")
    for p in not_excluded:
        print(f"  NOT EXCLUDED: {p}")
    print(f"private paths in public set: {len(result['leaked'])}")
    return 0 if not bad and not not_excluded and not result["leaked"] else 1


if __name__ == "__main__":
    sys.exit(main())
