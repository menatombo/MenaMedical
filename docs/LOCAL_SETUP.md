# Local development setup (Windows x64)

Everything lives inside the project folder. Nothing is installed globally, no PATH or
registry changes. `.env/`, `tools/`, `models/` (except its documentation files), `runtime/`
and `logs/` are gitignored. Commands below are run from the project root (the folder that
contains `run_mena_medical.py`), shown as `<project root>`.

## Layout

```text
MenaMedical/
  .env/                          # conda prefix env (Python 3.12, Tk, SQLite/FTS5)
  tools/conda-pkgs/              # folder-local conda package cache (safe to delete)
  models/gpt-oss-20b-GGUF/       # clone of the Hugging Face GGUF repo (MXFP4 file pulled)
  models/MODEL_MANIFEST.md       # acquisition record
  models/MODEL_INVENTORY.md      # inspection record
  runtime/llama.cpp/cpu-x64/     # official prebuilt, CPU (default)
  runtime/llama.cpp/cuda-12.4-x64/  # official prebuilt, CUDA 12.4 + cudart (optional)
  runtime/downloads/             # original release zips (verified)
  licenses/                      # llama.cpp, LLVM OpenMP, gpt-oss license + usage policy
  scripts/start-llama-server.ps1
  environment.yml
```

## 1. Conda environment (prefix env in `.env`)

Any existing conda installation works. Use only the conda-forge channel; packages are
copied into the prefix with `--copy` and the package cache is kept inside the project.

```powershell
cd <project root>
$env:CONDA_PKGS_DIRS = "$PWD\tools\conda-pkgs"
conda env create -p .\.env -f environment.yml
# equivalent explicit command:
# conda create -y -p .\.env --override-channels -c conda-forge --copy python=3.12 tk sqlite
.\.env\python.exe -c "import tkinter, sqlite3; print(tkinter.TkVersion, sqlite3.sqlite_version)"
```

No conda? Install Miniforge into `tools\miniforge3` without touching PATH:
`Miniforge3-Windows-x86_64.exe /S /InstallationType=JustMe /AddToPath=0 /RegisterPython=0 /D=<project root>\tools\miniforge3`
(`/D=` needs an absolute path, without quotes, as the last argument.)

Pinned: python 3.12.16 (conda-forge), tk 8.6.13, sqlite/libsqlite 3.54.1, pip 26.2.2.

## 2. Model (repository clone, no Hugging Face cache)

```powershell
cd <project root>\models
$env:GIT_LFS_SKIP_SMUDGE = '1'
git clone https://huggingface.co/ggml-org/gpt-oss-20b-GGUF
Remove-Item Env:GIT_LFS_SKIP_SMUDGE
cd gpt-oss-20b-GGUF
git checkout 41e8a94d15d62070b36cf4553a0250717ecf46b8
git lfs install --local
git lfs pull --include "gpt-oss-20b-MXFP4.gguf"   # if the transfer is interrupted, re-run; it resumes
(Get-FileHash .\gpt-oss-20b-MXFP4.gguf -Algorithm SHA256).Hash
# expect 27CD6C432C7672CB812A92F611CF3BA7BBC35928262BB1E1253FF4EE6AE35901, 12,109,566,624 bytes
```

Plan ~25 GB free: LFS keeps a copy in the clone's LFS object store plus the checked-out file.
The model is optional; the application runs without it.

## 3. llama.cpp (official prebuilt, b12774 = v1.1.0)

Release: https://github.com/ggml-org/llama.cpp/releases/tag/b12774 (published 2026-11-26;
stable `v1.1.0` points to this build), commit `171527522610996f5f0acf12334e185156ca8f44`.

```powershell
cd <project root>\runtime
$base = 'https://github.com/ggml-org/llama.cpp/releases/download/b12774'
curl.exe -L -C - -o downloads\llama-b12774-bin-win-cpu-x64.zip       "$base/llama-b12774-bin-win-cpu-x64.zip"
curl.exe -L -C - -o downloads\llama-b12774-bin-win-cuda-12.4-x64.zip "$base/llama-b12774-bin-win-cuda-12.4-x64.zip"
curl.exe -L -C - -o downloads\cudart-llama-bin-win-cuda-12.4-x64.zip "$base/cudart-llama-bin-win-cuda-12.4-x64.zip"
Get-FileHash downloads\*.zip -Algorithm SHA256
Expand-Archive downloads\llama-b12774-bin-win-cpu-x64.zip       llama.cpp\cpu-x64
Expand-Archive downloads\llama-b12774-bin-win-cuda-12.4-x64.zip llama.cpp\cuda-12.4-x64
Expand-Archive downloads\cudart-llama-bin-win-cuda-12.4-x64.zip llama.cpp\cuda-12.4-x64
```

| Asset | Bytes | SHA256 (matches GitHub digest) |
|---|---|---|
| llama-b12774-bin-win-cpu-x64.zip | 25,288,075 | 44b70b20f3374eec3d16a002beceefef33cc3565678caeb3eea5f6cacba61836 |
| llama-b12774-bin-win-cuda-12.4-x64.zip | 357,985,904 | 7c2f8e99f7ffe244e5cba92e6c2b65f1d04fbabe8d4eb304d3fa200778ccf8f3 |
| cudart-llama-bin-win-cuda-12.4-x64.zip | 391,443,627 | 8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6 |

`llama-server.exe --version` (both builds): `version: 1.1.0-dev (build 12774, commit 171527522)`,
`built with Clang 22.1.8 for Windows x86_64`.

The CPU build picks the best CPU backend at runtime. Choose the CUDA build that matches the
CUDA version your NVIDIA driver reports (12.4 works with newer drivers). The cudart/cuBLAS
DLLs are NVIDIA redistributables under NVIDIA's license; review before shipping them.

## 4. Start the server (optional; not used by the prototype yet)

```powershell
.\scripts\start-llama-server.ps1                          # CPU, 127.0.0.1:8080, ctx 4096
.\scripts\start-llama-server.ps1 -Backend cuda -GpuLayers 99 -Port 8081
```

Always binds 127.0.0.1, passes `--offline`, resolves paths from the app root, refuses LFS pointer files.

## 5. Indicative inference check

A one-off check on a single development desktop (2026-11-30): `POST /v1/chat/completions`,
`Say hello`, `max_tokens=16`, `-c 2048`, listening on 127.0.0.1 only. Values are indicative,
from a warm OS file cache, and are not hardware requirements; a measured hardware matrix is
planned (ROADMAP phase 6).

| Backend | Load to /health ok | Request wall time | Prompt (69 tok) | Generation (16 tok) |
|---|---|---|---|---|
| CPU, 16 threads, `--device none -ngl 0` | 7.1 s | 1.77 s | 76.0 tok/s | 17.5 tok/s |
| CUDA, 16 GB consumer GPU, `-ngl 99` | 6.1 s | 0.31 s | 375.4 tok/s | 131.6 tok/s |

All 16 tokens went to the Harmony reasoning channel (`reasoning_content`), so `content` was
empty; real requests need a larger `max_tokens`.

## 6. Development prototype: run, test, data paths

Standard library only (Tkinter + sqlite3); nothing extra is installed into `.env`. Both entry
scripts resolve everything from their own folder, so they work from any working directory and
from paths with spaces. From the project root:

```powershell
.\.env\python.exe run_mena_medical.py               # launch the GUI
.\.env\python.exe run_mena_medical.py --status      # print startup status only (no window)
.\.env\python.exe run_mena_medical.py --smoke-test  # off-screen GUI smoke test (PASS/FAIL)
.\.env\python.exe run_tests.py                      # automated tests (unittest)
.\.env\python.exe -B scripts\public_set_check.py    # run the tests from a temp copy of the public files only
.\.env\python.exe -B scripts\publication_audit.py   # audit the public file set (add --write to regenerate the manifest)
```

`-B` stops Python from writing `__pycache__` bytecode. `--status` and `--smoke-test` are
non-interactive: they never show the session-saving consent prompt and never save sessions.
The QA pass and its results are summarised in `docs\QA_REPORT.md`.

Writable data: the app creates `data\mena_medical_dev.sqlite3` (gitignored) and rebuilds it
from `knowledge\fixtures\` when the fixtures change. Override the location, in order of
precedence, with `--data-dir DIR`, the `MENA_MEDICAL_DATA_DIR` environment variable
(process-level only; nothing is set system-wide), or `"data_dir"` in
`config\settings.local.json` (relative paths resolve against the app root). If the folder is
not writable or the file is damaged, the app uses a temporary in-memory copy and says so in
the status line; it never deletes a damaged file.

Settings: `config\settings.json` (tracked defaults) and optional `config\settings.local.json`
(gitignored). Unknown keys, wrong types and malformed files fall back to synthetic
development mode.

Session persistence is **off by default**: assessment sessions live only in memory and end
when the app closes. To allow saving fictional test sessions, add
`"session_persistence_enabled": true` (and optionally `"session_retention_days": 1-30`;
approved default 7, maximum 30; values outside that range are rejected and 7 is used) to
`config\settings.local.json`. The app then shows a consent prompt each time it starts.
"Decline — keep sessions in memory only" is focused by default, and Escape or closing the
prompt also declines; Tab then Enter (or Space) on "Allow saving for this run" turns saving on
for that run only. There is no way to turn saving on later in the same run. Saved sessions go to
`data\sessions.sqlite3` (gitignored, separate from the knowledge database), are not
encrypted in this prototype, are deleted automatically after the retention period, and can be
deleted from "Saved test sessions…". Deletion is logical; it does not guarantee physical
erasure. `--status` shows whether persistence is allowed. Details:
`docs\SESSION_PERSISTENCE.md`.

Running Python creates `__pycache__\` folders (gitignored).

System prerequisites not yet bundled: a Python 3.12 interpreter with Tk 8.6 and SQLite (FTS5
optional). A packaged build (PyInstaller one-directory) is planned in `ROADMAP.md` phase 2;
no installer exists yet.

## 7. Manual GUI check

Automated coverage (`tests/test_gui_smoke.py`, `tests/test_ui_assessment.py`) builds the
window off-screen and drives it. This manual check covers what automation cannot judge
(readability, focus visibility, layout on real displays). Optionally disconnect networking
first to confirm offline behaviour, then run `.\.env\python.exe run_mena_medical.py`.

1. **Launch**: the window opens directly on the home screen (no login, no loading screen, no
   model prompt) within a few seconds.
2. **Warning**: a dark red banner reads "DEVELOPMENT BUILD — FICTIONAL TEST CONTENT ONLY. NOT
   MEDICAL GUIDANCE. DO NOT USE IN AN EMERGENCY." plus the line about contacting local
   emergency services. It is readable without relying on colour.
3. **Status**: the bottom status reads "Reference: ready (synthetic test content, …)"; a
   separate line reads "Optional AI assistant: unavailable — …".
4. **Topic grid**: nine tiles (Bleeding, Burns, Broken bones, Sprains, Choking, CPR,
   Poisoning, Allergic reactions, Head injuries) reflow between 1 and 5 columns when the
   window is resized.
5. **Keyboard**: Tab moves focus visibly; Enter or Space on a tile opens its view; Esc returns
   home; Ctrl+F focuses search; Ctrl+= / Ctrl+- / Ctrl+0 change text size.
6. **Topic view**: a yellow strip reads "SYNTHETIC TEST CONTENT — NOT MEDICAL GUIDANCE — DO NOT
   FOLLOW"; entries start with "SYNTHETIC TEST FIXTURE — NOT MEDICAL GUIDANCE". No instructions
   of any kind appear.
7. **Search**: `fracture` lists "Topic: Broken bones" and its placeholder entries; `zzzz`
   shows "No matches".
8. **Synthetic test assessment**: press Ctrl+T (or the "Synthetic test assessment" button)
   and choose the pretend robot check. Each question shows numbered options and "Not sure /
   unknown"; pick with the number keys or arrow keys and press Enter. Choose "On", then enter
   16 beeps: a red "TEST ESCALATION ACTIVE" banner appears and stays on later screens, including
   after "Reassess a changed answer…". The end screen says "End of this pathway" and never
   "safe" or "all clear". Ctrl+R resets the session; Esc returns home. The development banner,
   the synthetic-content strip and the "fictional test pathway" notice are visible on every
   assessment screen.
   While escalated, "Acknowledge escalation (it stays active)" records an acknowledgment; the
   banner stays and says it is still active. "Correct a recorded answer…" asks for one of six
   listed reasons (radio buttons, no free text) and notes that actions are recorded as an
   unauthenticated local operator. There is no button that clears or dismisses an escalation.
9. **Consent prompt** (only with `"session_persistence_enabled": true` in
   `config\settings.local.json`): at launch a dialog shows the development banner, the
   synthetic-content strip, and explains storage, retention (7 days), deletion and that the
   file is not encrypted. "Decline" has the focus; Escape, closing the dialog, or Enter
   declines and nothing is written. Relaunch, press Tab then Enter: saving is on for that run,
   and the status line says so.
10. **Long screens**: with the text size increased (Ctrl+=) or the window made small, the
   content area scrolls; tabbing to a control below the visible area scrolls it into view.
11. **Close** the window; no error dialog or console traceback appears.
