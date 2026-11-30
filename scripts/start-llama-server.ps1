<#
.SYNOPSIS
  Start the local llama.cpp server for Mena Medical (localhost only).
.DESCRIPTION
  All paths resolve from the application root (parent of this script's folder).
  CPU-only by default. Use -Backend cuda and -GpuLayers N to opt in to GPU offload.
  Never downloads anything; fails if the model or runtime is missing.
#>
[CmdletBinding()]
param(
  [ValidateSet('cpu','cuda')] [string]$Backend = 'cpu',
  [int]$Port = 8080,
  [int]$Context = 4096,
  [int]$Threads = 0,
  [int]$GpuLayers = 0,
  [string]$ModelFile = 'models\gpt-oss-20b-GGUF\gpt-oss-20b-MXFP4.gguf'
)
$ErrorActionPreference = 'Stop'
$AppRoot = Split-Path -Parent $PSScriptRoot

$binDir = switch ($Backend) {
  'cpu'  { Join-Path $AppRoot 'runtime\llama.cpp\cpu-x64' }
  'cuda' { Join-Path $AppRoot 'runtime\llama.cpp\cuda-12.4-x64' }
}
$server = Join-Path $binDir 'llama-server.exe'
$model  = if ([IO.Path]::IsPathRooted($ModelFile)) { $ModelFile } else { Join-Path $AppRoot $ModelFile }

if (-not (Test-Path -LiteralPath $server)) { throw "llama-server not found: $server (see docs\LOCAL_SETUP.md)" }
if (-not (Test-Path -LiteralPath $model))  { throw "Model not found: $model (see docs\LOCAL_SETUP.md)" }
if ((Get-Item -LiteralPath $model).Length -lt 1MB) { throw "Model file looks like a Git LFS pointer, not real weights: $model" }

if ($Threads -le 0) { $Threads = [Math]::Max(1, [int](Get-CimInstance Win32_Processor | Measure-Object NumberOfCores -Sum).Sum) }
if ($Backend -eq 'cpu') { $GpuLayers = 0 }

$argList = @(
  '--model', $model,
  '--host', '127.0.0.1',
  '--port', "$Port",
  '--ctx-size', "$Context",
  '--threads', "$Threads",
  '--n-gpu-layers', "$GpuLayers",
  '--jinja',
  '--offline'
)
Write-Host "Mena Medical llama-server: $Backend on http://127.0.0.1:$Port (threads=$Threads, ctx=$Context, ngl=$GpuLayers)"
& $server @argList
exit $LASTEXITCODE
