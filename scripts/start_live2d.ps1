param(
    [int]$Port = 8000,
    [string]$HostAddress = "127.0.0.1",
    [switch]$NoBrowser,
    [switch]$SkipInstall,
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$AdminTokenPath = Join-Path $ProjectRoot "admin_token.txt"
$ApiKeyPath = Join-Path $ProjectRoot "apikey.txt"
$UrlHost = if ($HostAddress -eq "::1") { "[::1]" } else { $HostAddress }
$Url = "http://$UrlHost`:$Port/"
$OpenUrl = "{0}?launch={1}" -f $Url, (Get-Date -Format "yyyyMMddHHmmss")
$VoiceConfigPath = Join-Path $ProjectRoot "voice_config.json"
$OwnedSpeechProcess = $null

Set-Location $ProjectRoot

$AllowedHostAddresses = @("127.0.0.1", "localhost", "::1")
if ($HostAddress -notin $AllowedHostAddresses) {
    throw "For security, HostAddress must be 127.0.0.1, localhost, or ::1. Remote binding is disabled."
}

function Write-Step {
    param([string]$Message)
    Write-Host "[AImemory] $Message" -ForegroundColor Cyan
}

function Test-Import {
    param([string]$PythonExe)
    & $PythonExe -c "import fastapi, fastembed, openai, uvicorn, pydantic" *> $null
    return ($LASTEXITCODE -eq 0)
}

function Stop-ExistingAImemoryServer {
    param(
        [string]$Address,
        [int]$PortNumber
    )

    $listeners = Get-NetTCPConnection -LocalPort $PortNumber -State Listen -ErrorAction SilentlyContinue
    if (-not $listeners) {
        return
    }

    foreach ($listener in $listeners) {
        $processId = [int]$listener.OwningProcess
        if ($processId -le 0) {
            continue
        }

        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction SilentlyContinue
        $commandLine = if ($process) { [string]$process.CommandLine } else { "" }
        $isAImemoryServer = $commandLine -like "*uvicorn*" -and $commandLine -like "*src.api.main:app*"

        if (-not $isAImemoryServer) {
            throw "Port $PortNumber is already used by another process (PID $processId). Close that process or start with -Port <another port>."
        }

        Write-Step "Existing Xiaojing backend found on port $PortNumber (PID $processId). Stopping it first..."
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }

    Start-Sleep -Seconds 1
}

function New-ProjectVenv {
    Write-Step ".venv not found. Creating virtual environment with Python 3.10..."

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        & py -3.10 -m venv .venv
        if ($LASTEXITCODE -eq 0) {
            return
        }
    }

    $python310 = Get-Command python -ErrorAction SilentlyContinue
    if ($python310) {
        $version = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        if ($version -eq "3.10") {
            & python -m venv .venv
            if ($LASTEXITCODE -eq 0) {
                return
            }
        }
    }

    throw "Cannot create .venv. Please install Python 3.10 or make sure py -3.10 is available."
}

function Set-PrivateFileAcl {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        return
    }
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls $Path /inheritance:r /grant:r "${identity}:(F)" *> $null
}

function Initialize-AdminToken {
    if ($env:AIMEMORY_ADMIN_TOKEN) {
        Write-Step "Admin authentication uses AIMEMORY_ADMIN_TOKEN."
        return
    }
    if (-not (Test-Path $AdminTokenPath)) {
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try {
            $rng.GetBytes($bytes)
        } finally {
            $rng.Dispose()
        }
        $token = -join ($bytes | ForEach-Object { $_.ToString("x2") })
        [System.IO.File]::WriteAllText($AdminTokenPath, $token, [System.Text.UTF8Encoding]::new($false))
        Write-Step "Created a local admin token."
    }
    Set-PrivateFileAcl -Path $AdminTokenPath
    Write-Step "Admin token file: $AdminTokenPath"
}

function Get-LocalSpeechConfig {
    if (-not (Test-Path $VoiceConfigPath)) {
        return $null
    }
    try {
        return Get-Content -LiteralPath $VoiceConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        throw "Invalid voice_config.json: $($_.Exception.Message)"
    }
}

function Test-GPTSoVITSReady {
    param([string]$BaseUrl)
    try {
        $status = Invoke-RestMethod -Uri "$BaseUrl/ready" -TimeoutSec 3
        return $status.service -eq "gpt-sovits" -and $status.ready -eq $true
    } catch {
        return $false
    }
}

function Start-ManagedGPTSoVITS {
    param([object]$Config)

    if (-not ($Config.enabled -and $Config.auto_start)) {
        return $null
    }
    $baseUrl = ([string]$Config.base_url).TrimEnd("/")
    $uri = [Uri]$baseUrl
    if ($uri.Scheme -ne "http" -or $uri.Host -notin @("127.0.0.1", "localhost", "::1")) {
        throw "Automatic GPT-SoVITS startup requires a loopback HTTP base_url."
    }
    if (Test-GPTSoVITSReady -BaseUrl $baseUrl) {
        Write-Step "Using the existing GPT-SoVITS service at $baseUrl (not owned by this launcher)."
        return $null
    }

    $speechRoot = [System.IO.Path]::GetFullPath([string]$Config.project_path)
    $speechPython = Join-Path $speechRoot "runtime\python.exe"
    $speechApi = Join-Path $speechRoot "api_v2.py"
    $ttsConfigValue = if ($Config.tts_config_path) { [string]$Config.tts_config_path } else { "GPT_SoVITS/configs/tts_infer.yaml" }
    $ttsConfig = if ([System.IO.Path]::IsPathRooted($ttsConfigValue)) {
        [System.IO.Path]::GetFullPath($ttsConfigValue)
    } else {
        [System.IO.Path]::GetFullPath((Join-Path $speechRoot $ttsConfigValue))
    }
    foreach ($requiredPath in @($speechRoot, $speechPython, $speechApi, $ttsConfig)) {
        if (-not (Test-Path -LiteralPath $requiredPath)) {
            throw "GPT-SoVITS startup path does not exist: $requiredPath"
        }
    }

    $logDir = Join-Path $ProjectRoot "logs"
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $stdoutLog = Join-Path $logDir "gptsovits-$stamp.out.log"
    $stderrLog = Join-Path $logDir "gptsovits-$stamp.err.log"
    $speechArgs = @(
        '"{0}"' -f $speechApi,
        "-a", "127.0.0.1",
        "-p", [string]$uri.Port,
        "-c", ('"{0}"' -f $ttsConfig)
    )
    Write-Step "Starting GPT-SoVITS at $baseUrl..."
    $process = Start-Process -FilePath $speechPython -ArgumentList $speechArgs `
        -WorkingDirectory $speechRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog

    $timeoutSeconds = if ($Config.startup_timeout_seconds) { [double]$Config.startup_timeout_seconds } else { 90.0 }
    try {
        $deadline = [DateTime]::UtcNow.AddSeconds($timeoutSeconds)
        while ([DateTime]::UtcNow -lt $deadline) {
            if ($process.HasExited) {
                throw "GPT-SoVITS exited during startup. See $stderrLog"
            }
            if (Test-GPTSoVITSReady -BaseUrl $baseUrl) {
                Write-Step "GPT-SoVITS is ready (PID $($process.Id))."
                if ($Config.prewarm -ne $false -and $Config.ref_audio_path) {
                    Write-Step "Prewarming the speech model..."
                    $payload = @{
                        text = "你好"
                        text_lang = if ($Config.text_lang) { $Config.text_lang } else { "zh" }
                        ref_audio_path = $Config.ref_audio_path
                        prompt_text = if ($Config.prompt_text) { $Config.prompt_text } else { "" }
                        prompt_lang = if ($Config.prompt_lang) { $Config.prompt_lang } else { "zh" }
                        media_type = "raw"
                        streaming_mode = $true
                        parallel_infer = $true
                        split_bucket = $true
                        return_fragment = $true
                        fragment_interval = if ($Config.fragment_interval) { $Config.fragment_interval } else { 0.15 }
                    } | ConvertTo-Json
                    $null = Invoke-WebRequest -Uri "$baseUrl/tts" -Method Post -ContentType "application/json" `
                        -Body $payload -UseBasicParsing `
                        -TimeoutSec ([Math]::Max(30, [int]$timeoutSeconds))
                    Write-Step "Speech prewarm completed."
                }
                return $process
            }
            Start-Sleep -Milliseconds 500
            $process.Refresh()
        }
        throw "GPT-SoVITS did not become ready within $timeoutSeconds seconds. See $stderrLog"
    } catch {
        if (-not $process.HasExited) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
        }
        throw
    }
}

if (-not (Test-Path $VenvPython)) {
    New-ProjectVenv
}

if (-not (Test-Path $VenvPython)) {
    throw "Virtual environment Python not found: $VenvPython"
}

if (-not $SkipInstall) {
    if (-not (Test-Import $VenvPython)) {
        Write-Step "Dependencies are incomplete. Installing project dependencies..."
        & $VenvPython -m pip install -e ".[dev,embeddings]"
        if ($LASTEXITCODE -ne 0) {
            throw "Dependency installation failed. Please check network, proxy, or pip config."
        }
    }
}

Initialize-AdminToken
Set-PrivateFileAcl -Path $ApiKeyPath

try {
    $voiceConfig = Get-LocalSpeechConfig
    if ($voiceConfig) {
        $OwnedSpeechProcess = Start-ManagedGPTSoVITS -Config $voiceConfig
    }
} catch {
    Write-Warning "Speech startup failed; continuing in text-only mode. $($_.Exception.Message)"
    $env:AIMEMORY_TTS_ENABLED = "false"
    if ($OwnedSpeechProcess -and -not $OwnedSpeechProcess.HasExited) {
        Stop-Process -Id $OwnedSpeechProcess.Id -Force -ErrorAction SilentlyContinue
    }
    $OwnedSpeechProcess = $null
}

Stop-ExistingAImemoryServer -Address $HostAddress -PortNumber $Port

Write-Step "Starting Xiaojing Live2D: $Url"
Write-Step "Close this window to stop the backend service."

$env:AIMEMORY_ALLOW_SERVER_SHUTDOWN = "1"
if (-not $env:AIMEMORY_EMBEDDING_ENABLED) {
    $env:AIMEMORY_EMBEDDING_ENABLED = "true"
}
if ($NoReload) {
    $env:AIMEMORY_UVICORN_RELOAD = "0"
} else {
    $env:AIMEMORY_UVICORN_RELOAD = "1"
}

if (-not $NoBrowser) {
    $openCommand = "Start-Sleep -Seconds 3; Start-Process '$OpenUrl'"
    Start-Process powershell -WindowStyle Hidden -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-Command", $openCommand
    )
}

$uvicornArgs = @("-m", "uvicorn", "src.api.main:app", "--host", $HostAddress, "--port", $Port)
if (-not $NoReload) {
    $uvicornArgs += "--reload"
}

try {
    & $VenvPython @uvicornArgs
} finally {
    if ($OwnedSpeechProcess -and -not $OwnedSpeechProcess.HasExited) {
        Write-Step "Stopping the GPT-SoVITS process started by this launcher (PID $($OwnedSpeechProcess.Id))..."
        Stop-Process -Id $OwnedSpeechProcess.Id -Force -ErrorAction SilentlyContinue
    }
}
