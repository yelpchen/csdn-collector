$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $venv = if ($env:VIRTUAL_ENV) { $env:VIRTUAL_ENV } else { Join-Path $PSScriptRoot ".venv" }
    $python = Join-Path $venv "Scripts\python.exe"
    $builder = Join-Path $venv "Scripts\pyinstaller.exe"
    if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $builder)) {
        throw "Install the wheel requirements in a Python 3.12 virtual environment first."
    }
    & $python -c "import sys, platform, tkinter, customtkinter; sys.exit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 and platform.machine() == 'AMD64' else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 (AMD64) with Tk is required." }

    $target = Join-Path $PSScriptRoot "dist\csdn-collector"
    $exe = Join-Path $target "csdn-collector.exe"
    if (Get-Process -Name "csdn-collector" -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
        throw "Close the collector before rebuilding."
    }
    # Keep user data outside the directory replaced by PyInstaller.
    $stage = Join-Path $PSScriptRoot "build\desktop-stage"
    & $builder --noconfirm --clean --onedir --noconsole --distpath $stage --name csdn-collector --collect-all customtkinter --collect-all curl_cffi --collect-all certifi entry.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

    function Test-CollectorWindow([string]$File) {
        $info = [System.Diagnostics.ProcessStartInfo]::new($File, "--self-test")
        $info.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
        $process = [System.Diagnostics.Process]::Start($info)
        if (!$process.WaitForExit(45000)) { throw "GUI self-test timed out." }
        if ($process.ExitCode -ne 0) { throw "GUI self-test failed." }
    }
    $bundle = Join-Path $stage "csdn-collector"
    Test-CollectorWindow (Join-Path $bundle "csdn-collector.exe")
    [System.IO.Directory]::CreateDirectory($target) | Out-Null
    Copy-Item -LiteralPath (Join-Path $bundle "_internal") -Destination $target -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $bundle "csdn-collector.exe") -Destination $exe -Force
    Test-CollectorWindow $exe
    Write-Host "Verified desktop application: $exe"
}
finally {
    Pop-Location
}
