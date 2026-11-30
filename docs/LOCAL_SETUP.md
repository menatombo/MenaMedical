# Local development setup (Windows x64)

Everything lives inside the project folder. Nothing is installed globally, no PATH or
registry changes. `.env/`, `tools/`, `models/`, `runtime/` and `logs/` are gitignored.

## Layout

```text
MenaMedical/
  .env/                          # conda prefix env (Python 3.12, Tk, SQLite/FTS5)
  tools/conda-pkgs/              # folder-local conda package cache (safe to delete)
  models/gpt-oss-20b-GGUF/       # git clone of the HF GGUF repo (MXFP4 file pulled)
  models/MODEL_MANIFEST.md
  runtime/llama.cpp/cpu-x64/     # official prebuilt, CPU (default)
  runtime/llama.cpp/cuda-12.4-x64/  # official prebuilt, CUDA 12.4 + cudart (optional)
  runtime/downloads/             # original release zips (verified)
  licenses/                      # llama.cpp, LLVM OpenMP, gpt-oss license + usage policy
  scripts/start-llama-server.ps1
  environment.yml
```

## 1. Conda environment (prefix env in `.env`)

Any conda works (this machine used the existing `%USERPROFILE%\anaconda3` conda 26.5.3, but only
the conda-forge channel; packages are copied into the prefix with `--copy`, cache kept in-folder).

```powershell
cd C:\Users\Imago\Desktop\MenaMedical
$env:CONDA_PKGS_DIRS = "$PWD\tools\conda-pkgs"
conda env create -p .\.env -f environment.yml
# or exactly what was run:
# conda create -y -p .\.env --override-channels -c conda-forge --copy python=3.12 tk sqlite
.\.env\python.exe -c "import tkinter, sqlite3; print(tkinter.TkVersion, sqlite3.sqlite_version)"
```

No conda? Install Miniforge into `tools\miniforge3` without touching PATH:
`Miniforge3-Windows-x86_64.exe /S /InstallationType=JustMe /AddToPath=0 /RegisterPython=0 /D=C:\Users\Imago\Desktop\MenaMedical\tools\miniforge3`

Pinned: python 3.12.16 (conda-forge), tk 8.6.13, sqlite/libsqlite 3.54.1, pip 26.2.2.

## 2. Model (git clone, no HF cache)

```powershell
cd C:\Users\Imago\Desktop\MenaMedical\models
$env:GIT_LFS_SKIP_SMUDGE = '1'
git clone https://huggingface.co/ggml-org/gpt-oss-20b-GGUF
Remove-Item Env:GIT_LFS_SKIP_SMUDGE
cd gpt-oss-20b-GGUF
git checkout 41e8a94d15d62070b36cf4553a0250717ecf46b8
git lfs install --local
git lfs pull --include "gpt-oss-20b-MXFP4.gguf"   # retry if the firewall drops it; it resumes
(Get-FileHash .\gpt-oss-20b-MXFP4.gguf -Algorithm SHA256).Hash
# expect 27CD6C432C7672CB812A92F611CF3BA7BBC35928262BB1E1253FF4EE6AE35901, 12,109,566,624 bytes
```

Plan ~25 GB free: LFS keeps a copy in `.git\lfs\objects` plus the checked-out file.

## 3. llama.cpp (official prebuilt, b12774 = v1.1.0)

Release: https://github.com/ggml-org/llama.cpp/releases/tag/b12774 (published 2026-11-26 04:13 ET;
stable `v1.1.0` points to this nightly build), commit `171527522610996f5f0acf12334e185156ca8f44`.

```powershell
cd C:\Users\Imago\Desktop\MenaMedical\runtime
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

The CPU build picks the best CPU backend at runtime (includes `ggml-cpu-alderlake.dll`). CUDA 12.4 was
chosen over 13.5 because the installed driver reports CUDA 13.3. The cudart/cuBLAS DLLs are NVIDIA
redistributables under NVIDIA's license; review before shipping them.

## 4. Start the server

```powershell
.\scripts\start-llama-server.ps1                          # CPU, 127.0.0.1:8080, ctx 4096
.\scripts\start-llama-server.ps1 -Backend cuda -GpuLayers 99 -Port 8081
```

Always binds 127.0.0.1, passes `--offline`, resolves paths from the app root, refuses LFS pointer files.

## 5. Smoke tests actually run (2026-11-30, DESKTOP-THE8MKC)

Hardware: Intel i9-12900KS (16 cores / 24 threads, AVX2), 128 GB RAM, RTX 4070 Ti SUPER 16 GB +
RTX 3060 12 GB, NVIDIA driver 610.88.

Request: `POST /v1/chat/completions`, `Say hello`, `max_tokens=16`, `-c 2048`, listening on 127.0.0.1 only.

| Backend | Load to /health ok | Request wall time | Prompt (69 tok) | Generation (16 tok) |
|---|---|---|---|---|
| CPU, 16 threads, `--device none -ngl 0` | 7.1 s | 1.77 s | 76.0 tok/s | 17.5 tok/s |
| CUDA0 (4070 Ti SUPER), `-ngl 99` | 6.1 s | 0.31 s | 375.4 tok/s | 131.6 tok/s |

All 16 tokens went to the Harmony reasoning channel (`reasoning_content`), so `content` was empty;
real requests need a larger `max_tokens`. `scripts\start-llama-server.ps1` was also launched (CPU)
and reached /health ok on 127.0.0.1:61199. Servers were stopped with Stop-Process afterwards.
Times are from a warm OS file cache, so a cold first load will be slower.

## 6. Development prototype: run, test, data paths (added 2026-11-30)

Standard library only (Tkinter + sqlite3); nothing extra was installed into
`.env`. Both entry scripts resolve everything from their own folder, so they
work from any working directory and from paths with spaces.

```powershell
# Launch the GUI
C:\Users\Imago\Desktop\MenaMedical\.env\python.exe C:\Users\Imago\Desktop\MenaMedical\run_mena_medical.py
# Print startup status only (no window)
C:\Users\Imago\Desktop\MenaMedical\.env\python.exe C:\Users\Imago\Desktop\MenaMedical\run_mena_medical.py --status
# Off-screen GUI smoke test (prints PASS/FAIL)
C:\Users\Imago\Desktop\MenaMedical\.env\python.exe C:\Users\Imago\Desktop\MenaMedical\run_mena_medical.py --smoke-test
# Automated tests (unittest)
C:\Users\Imago\Desktop\MenaMedical\.env\python.exe C:\Users\Imago\Desktop\MenaMedical\run_tests.py
```

Writable data: the app creates `data\mena_medical_dev.sqlite3` (gitignored)
and rebuilds it from `knowledge\fixtures\` when the fixtures change. Override
the location, in order of precedence, with `--data-dir DIR`, the
`MENA_MEDICAL_DATA_DIR` environment variable (process-level only; nothing is
set system-wide), or `"data_dir"` in `config\settings.local.json` (relative
paths resolve against the app root). If the folder is not writable or the file
is damaged, the app uses a temporary in-memory copy and says so in the status
line; it never deletes a damaged file.

Settings: `config\settings.json` (tracked defaults) and optional
`config\settings.local.json` (gitignored). Unknown keys, wrong types and
malformed files fall back to synthetic development mode.

Running Python creates `__pycache__\` folders (gitignored). The manual GUI
check is in `docs\MANUAL_SMOKE_TEST.md`.

System prerequisites not yet bundled: a Python 3.12 interpreter with Tk 8.6
and SQLite (FTS5 optional). A packaged build (PyInstaller one-directory) is
planned in `docs\ROADMAP.md` phase 2; no installer exists yet.
