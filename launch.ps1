param([ValidateSet('Launch', 'Stop', 'SelfTest', 'Ensure')][string]$Mode = 'Launch')
$ErrorActionPreference = 'Stop'
try {
    Set-Location -LiteralPath $PSScriptRoot
    $candidates = New-Object System.Collections.Generic.List[string]
    $localRuntime = Join-Path $PSScriptRoot 'runtime\python.exe'
    if (Test-Path -LiteralPath $localRuntime) { $candidates.Add($localRuntime) }
    # Re-discover the bundled interpreter after Codex app updates.
    Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue | Sort-Object Version -Descending | ForEach-Object {
        $path = Join-Path $_.InstallLocation 'dependencies\python\python.exe'
        if (Test-Path -LiteralPath $path) { $candidates.Add($path) }
    }
    foreach ($hive in @('HKCU:', 'HKLM:')) {
        $key = "$hive\Software\Python\PythonCore"
        if (Test-Path -LiteralPath $key) {
            Get-ChildItem -LiteralPath $key -ErrorAction SilentlyContinue | ForEach-Object {
                $install = Join-Path $_.PSPath 'InstallPath'
                if (Test-Path -LiteralPath $install) {
                    $path = Join-Path (Get-Item -LiteralPath $install).GetValue('') 'python.exe'
                    if (Test-Path -LiteralPath $path) { $candidates.Add($path) }
                }
            }
        }
    }
    Get-Command python.exe, python3.exe -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_.Source -and $_.Source -notlike '*\Microsoft\WindowsApps\*') { $candidates.Add($_.Source) }
    }
    $python = $null
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        & $candidate -c "import sys, http.server, hmac, hashlib; sys.exit(0 if sys.version_info >= (3,10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $python = $candidate; break }
    }
    if (-not $python) { throw 'No Python 3.10+ found. Reinstall/repair Codex runtime or install Python from python.org. No pip packages are required.' }
    if ($Mode -eq 'SelfTest') {
        & $python -m unittest discover -s (Join-Path $PSScriptRoot 'tests') -v
    } elseif ($Mode -eq 'Stop') {
        & $python (Join-Path $PSScriptRoot 'helper.py') --stop
    } elseif ($Mode -eq 'Ensure') {
        & $python (Join-Path $PSScriptRoot 'helper.py') --ensure
    } else {
        & $python (Join-Path $PSScriptRoot 'helper.py') --launch
    }
    exit $LASTEXITCODE
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
