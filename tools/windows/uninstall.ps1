<#
Remove sleight from this Windows account, setting back app volumes first.

  powershell -NoProfile -ExecutionPolicy Bypass -File "%LOCALAPPDATA%\sleight\uninstall.ps1"

The installer copies this file there. The uninstaller closes sleight and
tries to restore app volumes. It keeps the shortcuts and sign-in helper
until recovery finishes, unless invoked with -KeepRecovery. It removes
uv and its Python only if the installer brought them.
#>
param(
    # Started from the Start-menu entry: keep the window open to be read.
    [switch]$FromMenu,
    # Explicit fallback for an app that can no longer be opened.
    [switch]$KeepRecovery
)
$ErrorActionPreference = 'Stop'
$Root = Join-Path $env:LOCALAPPDATA 'sleight'
$Copies = Join-Path $Root 'copies'
$StateFile = Join-Path $Root 'install.json'

# Who to write to, read from the installed copy by the installer's rule.
# A copy that does not say is refused before anything changes.
$installed = Get-ChildItem $Copies -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
$contact = $null
if ($installed) {
    $package = Get-Content (Join-Path $installed.FullName 'src\sleight\__init__.py') -Raw -ErrorAction SilentlyContinue
    if ($package -match '(?m)^CONTACT = "(.*)"\r?$') { $contact = $Matches[1] }
    if (-not $contact) {
        Write-Host ""
        Write-Host "Things I could not find"
        Write-Host ""
        Write-Host "I removed nothing."
        Write-Host "$($installed.FullName) does not say who to write to (CONTACT in src\sleight\__init__.py)."
        Write-Host ""
        Write-Host "sleight-uninstall-source"
        if ($FromMenu) { [void](Read-Host "Press Enter to close") }
        exit 1
    }
}

$mine = @(Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -and $_.ExecutablePath.StartsWith(($Copies + '\'), [StringComparison]::OrdinalIgnoreCase) -and
    $_.CommandLine -and $_.CommandLine -match '-m sleight\.(app|windows_tap|windows_restore)'
})
foreach ($process in $mine) {
    try { [void](Get-Process -Id $process.ProcessId -ErrorAction Stop).CloseMainWindow() } catch { }
}
$deadline = (Get-Date).AddSeconds(10)
while ((Get-Date) -lt $deadline) {
    $left = @($mine | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
    if ($left.Count -eq 0) { break }
    Start-Sleep -Milliseconds 250
}
foreach ($process in $mine) {
    Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
}

# The journal is authoritative. A failed or unavailable interpreter, a
# locked record or a damaged file can all yield an empty list of names.
$journal = Join-Path $Root 'live-volumes.json'
$quiet = @()
if ($installed -and (Test-Path -LiteralPath $journal)) {
    $interpreter = Join-Path $installed.FullName '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $interpreter) {
        try { $quiet = @(& $interpreter -m sleight.windows_restore --quiet) }
        catch { $quiet = @() }
    }
}
if ((Test-Path -LiteralPath $journal) -and -not $KeepRecovery) {
    Write-Host ""
    Write-Host "Things still waiting for sound"
    Write-Host ""
    Write-Host "I kept sleight and its sign-in recovery."
    if ($quiet.Count) {
        Write-Host "I could not set back the volume for $($quiet -join ', ')."
        Write-Host "Play sound in those apps, then choose remove sleight again."
    } else {
        Write-Host "I could not confirm every volume in $journal."
        Write-Host "Run sleight restore volumes from the Start menu before trying again."
    }
    Write-Host ""
    Write-Host "sleight-uninstall-quiet-apps"
    if ($FromMenu) { [void](Read-Host "Press Enter to close") }
    exit 1
}

$programs = [Environment]::GetFolderPath('Programs')
$startup = [Environment]::GetFolderPath('Startup')
$desktop = [Environment]::GetFolderPath('Desktop')
Remove-Item (Join-Path $programs 'sleight.lnk'), (Join-Path $desktop 'sleight.lnk'), `
    (Join-Path $programs 'sleight restore volumes.lnk'), (Join-Path $startup 'sleight restore volumes.lnk'), `
    (Join-Path $programs 'remove sleight.lnk') `
    -Force -ErrorAction SilentlyContinue

$saved = $null
if (Test-Path $StateFile) {
    try { $saved = Get-Content $StateFile -Raw | ConvertFrom-Json } catch { }
}
# Only what the installer could have written counts: a damaged install.json
# leaves uv and its Python where they are.
$ownUv = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
if ($saved -and $saved.uv_ours -eq $true -and "$($saved.uv)" -eq $ownUv -and "$($saved.python)" -match '^\d+\.\d+\.\d+$' -and (Test-Path $ownUv)) {
    # No stderr redirection: under 'Stop', Windows PowerShell 5.1 turns a
    # redirected native error stream into a terminating error.
    # Only the Python the installer brought; one that was here before stays.
    if ($saved.python_ours -eq $true) {
        try { & $saved.uv python uninstall $saved.python } catch { }
    }
    try { & $saved.uv cache clean } catch { }
    $bin = Split-Path $saved.uv
    Remove-Item (Join-Path $bin 'uv.exe'), (Join-Path $bin 'uvx.exe'), (Join-Path $bin 'uvw.exe') -Force -ErrorAction SilentlyContinue
}
# Leave recovery records in place even if a worker wrote one during
# removal. A later installation can still read the original levels.
foreach ($part in 'copies', 'logs', 'install.json', 'uninstall.ps1', 'live-volumes.json.lock') {
    Remove-Item -LiteralPath (Join-Path $Root $part) -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not (Get-ChildItem -LiteralPath $Root -Force)) {
    [System.IO.Directory]::Delete($Root, $false)
}

Write-Host ""
if (Test-Path -LiteralPath $journal) {
    Write-Host "Things kept for another day"
    Write-Host ""
    Write-Host "I removed sleight and kept $journal."
    Write-Host "Some apps may still be quiet."
    Write-Host "To recover their volumes, reinstall sleight and play sound in those apps with sleight open."
    Write-Host ""
    Write-Host "sleight-uninstall-volumes-kept"
} else {
    Write-Host "sleight is removed."
}
if ($FromMenu) {
    Write-Host ""
    [void](Read-Host "Press Enter to close")
}
