param(
    [int]$CoverageThreshold = 82,
    [ValidateSet("full", "all")]
    [string]$Tier = "full"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

Set-Location $ProjectRoot

function Invoke-Check {
    param(
        [string]$Name,
        [string[]]$Arguments
    )

    Write-Host "[AImemory check] $Name" -ForegroundColor Cyan
    & $PythonExe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Name failed with exit code $LASTEXITCODE"
    }
}

Invoke-Check "Ruff" @("-m", "ruff", "check", "src", "tests", "scripts")
Invoke-Check "Tests and coverage" @(
    "-m", "pytest", "-q",
    "--cov=src",
    "--cov-report=term-missing",
    "--cov-fail-under=$CoverageThreshold"
)
Invoke-Check "Python compilation" @("-m", "compileall", "-q", "src", "tests", "scripts")
Invoke-Check "Dependency consistency" @("-m", "pip", "check")

if ($Tier -eq "all") {
    $NpmCmd = (Get-Command npm.cmd -ErrorAction Stop).Source
    $TaskNpmCache = Join-Path ([System.IO.Path]::GetTempPath()) "aimemory-npm-cache"
    New-Item -ItemType Directory -Force -Path $TaskNpmCache | Out-Null
    $env:npm_config_cache = $TaskNpmCache
    if (-not (Test-Path (Join-Path $ProjectRoot "node_modules\.bin\playwright.cmd"))) {
        Write-Host "[AImemory check] Install browser-test dependencies" -ForegroundColor Cyan
        & $NpmCmd ci --ignore-scripts
        if ($LASTEXITCODE -ne 0) {
            throw "Browser-test dependency installation failed with exit code $LASTEXITCODE"
        }
    }
    Write-Host "[AImemory check] Browser E2E" -ForegroundColor Cyan
    & $NpmCmd run test:e2e
    if ($LASTEXITCODE -ne 0) {
        throw "Browser E2E failed with exit code $LASTEXITCODE"
    }
}

Write-Host "[AImemory check] Tier '$Tier' passed." -ForegroundColor Green
