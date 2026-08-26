from pathlib import Path


def test_startup_script_opens_cache_busted_url() -> None:
    script = Path("scripts/start_live2d.ps1").read_text(encoding="utf-8")

    assert '$OpenUrl = "{0}?launch={1}" -f $Url, (Get-Date -Format "yyyyMMddHHmmss")' in script
    assert "Start-Process '$OpenUrl'" in script
    assert "Start-Process '$Url'" not in script


def test_startup_script_restricts_host_and_initializes_admin_token() -> None:
    script = Path("scripts/start_live2d.ps1").read_text(encoding="utf-8")

    assert '$AllowedHostAddresses = @("127.0.0.1", "localhost", "::1")' in script
    assert "Remote binding is disabled" in script
    assert "Initialize-AdminToken" in script
    assert "RandomNumberGenerator" in script
    assert "Set-PrivateFileAcl" in script
    assert "icacls" in script
    assert 'Set-PrivateFileAcl -Path $ApiKeyPath' in script
    assert '"admin_token.txt"' in script


def test_startup_script_manages_only_its_own_speech_process() -> None:
    script = Path("scripts/start_live2d.ps1").read_text(encoding="utf-8")

    assert "Test-GPTSoVITSReady" in script
    assert '$status.service -eq "gpt-sovits"' in script
    assert "Using the existing GPT-SoVITS service" in script
    assert "$OwnedSpeechProcess = Start-ManagedGPTSoVITS" in script
    assert "Stop-Process -Id $OwnedSpeechProcess.Id" in script
    assert "Get-NetTCPConnection -LocalPort $uri.Port" not in script


def test_startup_script_degrades_to_text_only_when_speech_fails() -> None:
    script = Path("scripts/start_live2d.ps1").read_text(encoding="utf-8")

    assert 'Write-Warning "Speech startup failed; continuing in text-only mode.' in script
    assert '$env:AIMEMORY_TTS_ENABLED = "false"' in script
    assert 'Invoke-RestMethod -Uri "$BaseUrl/ready"' in script
    assert 'Invoke-WebRequest -Uri "$baseUrl/tts"' in script
    assert "-WindowStyle Hidden" in script
