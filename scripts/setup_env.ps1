#Requires -Version 5.1
<#
Creates a Python 3.11 virtual environment for Bruce and installs the project
in editable mode with dev dependencies. Run from anywhere; paths are resolved
relative to this script.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPath = Join-Path $RepoRoot ".venv"

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "The 'py' launcher was not found. Install Python 3.11 first (winget install Python.Python.3.11)."
}

$pyVersions = & py -0
if (-not ($pyVersions -match "3\.11")) {
    throw "Python 3.11 not found via the 'py' launcher. Install it: winget install Python.Python.3.11"
}

Write-Host "Creating virtual environment at $VenvPath (Python 3.11)..." -ForegroundColor Cyan
& py -3.11 -m venv $VenvPath

$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

Write-Host "Upgrading pip..." -ForegroundColor Cyan
& $VenvPython -m pip install --upgrade pip

Write-Host "Installing Bruce (editable) with dev dependencies..." -ForegroundColor Cyan
& $VenvPython -m pip install -e "$RepoRoot[dev]"

Write-Host ""
Write-Host "Done. Activate with:" -ForegroundColor Green
Write-Host "  $VenvPath\Scripts\Activate.ps1"
Write-Host ""
Write-Host "Then pull local models once:" -ForegroundColor Green
Write-Host "  ollama pull qwen2.5:7b"
Write-Host "  ollama pull nomic-embed-text"
Write-Host ""
Write-Host "Then run the server:" -ForegroundColor Green
Write-Host "  uvicorn bruce.main:app --reload --port 8420"
