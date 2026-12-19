$ErrorActionPreference = "Stop"
Push-Location -LiteralPath $PSScriptRoot
try {
    $venv = if ($env:VIRTUAL_ENV) { $env:VIRTUAL_ENV } else { Join-Path $PSScriptRoot ".venv" }
    $python = Join-Path $venv "Scripts\python.exe"
    $builder = Join-Path $venv "Scripts\pyinstaller.exe"
    if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $builder)) {
        throw "Install the wheel requirements in a Python 3.12 virtual environment first."
    }
    & $python -c "import sys, platform, tkinter, customtkinter, yaml; sys.exit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 and platform.machine() == 'AMD64' else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 (AMD64) with Tk is required." }

    $target = Join-Path $PSScriptRoot "dist\csdn-collector"
    $exe = Join-Path $target "csdn-collector.exe"
    if (Get-Process -Name "csdn-collector" -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
        throw "Close the collector before rebuilding."
    }
    function Test-CollectorWindow([string]$File) {
        $info = [System.Diagnostics.ProcessStartInfo]::new($File, "--self-test")
        $info.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
        $process = [System.Diagnostics.Process]::Start($info)
        if (!$process.WaitForExit(45000)) { throw "GUI self-test timed out." }
        if ($process.ExitCode -ne 0) { throw "GUI self-test failed." }
    }

    $stage = Join-Path $PSScriptRoot "build\desktop-stage"
    $backup = Join-Path $PSScriptRoot (".collector-backup-" + [guid]::NewGuid().ToString("N"))
    $root = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\') + '\'
    foreach ($dir in @("$PSScriptRoot\dist", $target, "$target\_internal", "$PSScriptRoot\build", $stage, "$stage\csdn-collector", $backup)) {
        if (![IO.Path]::GetFullPath($dir).StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Path outside project: $dir"
        }
        if ((Test-Path -LiteralPath $dir) -and ((Get-Item -LiteralPath $dir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to replace a linked directory: $dir"
        }
    }
    [IO.Directory]::CreateDirectory($target) | Out-Null
    [IO.Directory]::CreateDirectory($backup) | Out-Null
    $names = @("session.json", "config.yaml", "output", "kb.db", "kb.db-wal", "kb.db-shm", "kb.db-journal")
    Write-Host "Temporary user data backup: $backup"
    try {
        foreach ($name in $names) {
            $source = Join-Path $target $name
            if (Test-Path -LiteralPath $source) {
                $entry = Get-Item -LiteralPath $source -Force
                if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked path: $source" }
                if ($entry.FullName -ne [IO.Path]::GetFullPath($source)) { throw "Unexpected path: $source" }
                Move-Item -LiteralPath $source -Destination (Join-Path $backup $name)
            }
        }

        & $builder --noconfirm --clean --onedir --noconsole --distpath $stage --name csdn-collector --collect-all customtkinter --collect-all curl_cffi --collect-all certifi entry.py
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
        $bundle = Join-Path $stage "csdn-collector"
        & $python -c "from pathlib import Path; import sys; from csdn_collector.config import Settings,save_settings; save_settings(Settings(),Path(sys.argv[1]))" (Join-Path $bundle "config.yaml")
        if ($LASTEXITCODE -ne 0) { throw "Default configuration generation failed." }
        Test-CollectorWindow (Join-Path $bundle "csdn-collector.exe")
        Copy-Item -LiteralPath (Join-Path $bundle "_internal") -Destination $target -Recurse -Force
        Copy-Item -LiteralPath (Join-Path $bundle "csdn-collector.exe") -Destination $exe -Force
    }
    finally {
        $unrestored = @()
        foreach ($name in $names) {
            $saved = Join-Path $backup $name
            $original = Join-Path $target $name
            if (Test-Path -LiteralPath $saved) {
                try {
                    if (Test-Path -LiteralPath $original) { throw "Path is occupied: $original" }
                    Move-Item -LiteralPath $saved -Destination $original
                }
                catch {
                    $unrestored += $name
                    Write-Warning $_.Exception.Message
                }
            }
        }
        if ($unrestored.Count) { throw "User data retained at $backup. Restore: $unrestored" }
        [IO.Directory]::Delete($backup, $false)
        Write-Host "User data restored."
    }
    if (!(Test-Path -LiteralPath (Join-Path $target "config.yaml"))) {
        Copy-Item -LiteralPath (Join-Path $bundle "config.yaml") -Destination $target
    }
    Test-CollectorWindow $exe
    Write-Host "Verified desktop application: $exe"
}
finally {
    Pop-Location
}
