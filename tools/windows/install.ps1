<#
Install sleight on Windows for someone who has never set up audio routing.

  powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Source FOLDER [-Archive FILE]

FOLDER is an unpacked copy of this repository. ARCHIVE, when given, is the
file it came from; a short hash of it identifies the build in the live report.
The one-paste line in README.md downloads the archive into a folder of its
own, compares it with its published SHA-256, runs this and removes the folder.

Nothing here needs an administrator, a driver or a certificate. uv brings its
own Python, so the PC's Python is never used. A missing uv comes from its
GitHub release, checked against tools\uv-release.txt before it runs. Each run builds a new copy beside
the old one and points the shortcuts at it only once it works. A sleight that
is running is closed first, so live puts every volume back before anything is
replaced. No Windows machine has run this yet.

For rehearsals and tests only, SLEIGHT_INSTALL_REHEARSAL=1 skips the warning
window.
#>
param(
    [Parameter(Mandatory = $true)][string]$Source,
    [string]$Archive = ""
)
$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 downloads far slower while it draws progress.
$ProgressPreference = 'SilentlyContinue'
$PythonVersion = '3.12.14'
$Root = Join-Path $env:LOCALAPPDATA 'sleight'
$Copies = Join-Path $Root 'copies'
$Dest = Join-Path $Copies ((Get-Date -Format 'yyyyMMdd-HHmmss') + "-$PID")
$StateFile = Join-Path $Root 'install.json'

function Refuse([string]$Heading, [string]$Left, [string]$Cause, [string]$Code) {
    Write-Host ""
    Write-Host $Heading
    Write-Host ""
    Write-Host $Left
    Write-Host $Cause
    Write-Host ""
    Write-Host $Code
    exit 1
}

function Uv-Pin([string]$Name) {
    # The version, or one archive's SHA-256, from tools\uv-release.txt.
    $pins = Join-Path $Source 'tools\uv-release.txt'
    if (-not (Test-Path $pins)) { return $null }
    foreach ($line in Get-Content $pins) {
        if ($Name -eq 'version' -and $line -match '^version ([0-9.]+)$') { return $Matches[1] }
        if ($line -match '^([0-9a-f]{64})  (\S+)$' -and $Matches[2] -eq $Name) { return $Matches[1] }
    }
    return $null
}

function Smart-App-Control {
    # 0 off, 1 on, 2 evaluating (Microsoft Learn, "Test your app with Smart App Control").
    try {
        return (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction Stop).VerifiedAndReputablePolicyState
    } catch {
        return $null
    }
}

function Get-Contact {
    # Who to write to, defined once as CONTACT in src\sleight\__init__.py, read
    # by the same one-line rule as tools/mac/install.sh. No second default.
    $package = Get-Content (Join-Path $Source 'src\sleight\__init__.py') -Raw
    if ($package -match '(?m)^CONTACT = "(.*)"\r?$') { return $Matches[1] }
    return $null
}

function Ask-Install([string]$Text) {
    if ($env:SLEIGHT_INSTALL_REHEARSAL -eq '1') { return $true }
    try {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        $form = New-Object System.Windows.Forms.Form
        $form.Text = 'sleight'
        $form.StartPosition = 'CenterScreen'
        $form.TopMost = $true
        $form.FormBorderStyle = 'FixedDialog'
        $form.MaximizeBox = $false
        $form.MinimizeBox = $false
        $form.ClientSize = New-Object System.Drawing.Size(580, 560)
        $box = New-Object System.Windows.Forms.TextBox
        $box.Multiline = $true
        $box.ReadOnly = $true
        $box.ScrollBars = 'Vertical'
        $box.TabStop = $false
        $box.Text = $Text -replace "`r?`n", "`r`n"
        $box.SetBounds(12, 12, 556, 490)
        $yes = New-Object System.Windows.Forms.Button
        $yes.Text = 'install'
        $yes.DialogResult = [System.Windows.Forms.DialogResult]::OK
        $yes.SetBounds(392, 516, 84, 30)
        $no = New-Object System.Windows.Forms.Button
        $no.Text = 'stop'
        $no.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
        $no.SetBounds(484, 516, 84, 30)
        $form.Controls.AddRange(@($box, $yes, $no))
        # Enter and Esc both stop; installing takes choosing install.
        $form.AcceptButton = $no
        $form.CancelButton = $no
        $form.ActiveControl = $no
        return ($form.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK)
    } catch {
        # No desktop to show it on: the same text, and a typed yes.
        Write-Host ""
        Write-Host $Text
        Write-Host ""
        return ((Read-Host "Type yes to install, or press Enter to stop") -eq 'yes')
    }
}

function Stop-Sleight {
    # Close the window as a person would, so live stops and puts every volume
    # back; then end what is left and set back anything a killed worker held.
    $mine = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith(($Copies + '\'), [StringComparison]::OrdinalIgnoreCase) -and
        $_.CommandLine -and $_.CommandLine -match '-m sleight\.(app|windows_tap|windows_restore)'
    })
    foreach ($process in $mine) {
        try { [void](Get-Process -Id $process.ProcessId -ErrorAction Stop).CloseMainWindow() } catch { }
    }
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $running = @($mine | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
        if ($running.Count -eq 0) { break }
        Start-Sleep -Milliseconds 250
    }
    foreach ($process in $mine) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
    }
    $previous = Get-ChildItem $Copies -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
    if ($previous) {
        $interpreter = Join-Path $previous.FullName '.venv\Scripts\python.exe'
        if (Test-Path $interpreter) { & $interpreter -m sleight.windows_restore --quiet | Out-Null }
    }
}

function Shortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$Description) {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($Path)
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    $link.WorkingDirectory = $env:USERPROFILE
    $link.Description = $Description
    $link.Save()
}

if ([Environment]::OSVersion.Platform -ne 'Win32NT') {
    Refuse "Things left as they were" "I installed nothing." `
        "This installer is for Windows. On Linux run uv run sleight from the source folder." "sleight-install-not-windows"
}
if (-not (Test-Path (Join-Path $Source 'pyproject.toml')) -or -not (Test-Path (Join-Path $Source 'src\sleight\app.py'))) {
    Refuse "Things I could not find" "I installed nothing." "$Source does not hold sleight's source." "sleight-install-source"
}

$contact = Get-Contact
if (-not $contact) {
    Refuse "Things I could not find" "I installed nothing." `
        "$Source does not say who to write to (CONTACT in src\sleight\__init__.py)." "sleight-install-source"
}
$UvVersion = Uv-Pin 'version'
if (-not $UvVersion) {
    Refuse "Things I could not find" "I installed nothing." `
        "$Source does not say which uv to bring (tools\uv-release.txt)." "sleight-install-source"
}
$warning = (Get-Content (Join-Path $Source 'tools\windows\warning.txt') -Raw).Replace('{contact}', $contact).Trim()
if (-not (Ask-Install $warning)) {
    Write-Host ""
    Write-Host "I installed nothing."
    exit 0
}

$smart = Smart-App-Control
if ($smart -eq 1) {
    Write-Host ""
    Write-Host "Things Smart App Control blocks"
    Write-Host ""
    Write-Host "I have installed nothing yet."
    Write-Host "Smart App Control is on. Windows will block the Python that sleight brings, so sleight would not start."
    Write-Host ""
    $answer = Read-Host "Type yes to install anyway, or press Enter to stop"
    Write-Host ""
    Write-Host "sleight-install-smart-app-control"
    if ($answer -ne 'yes') {
        Write-Host ""
        Write-Host "I installed nothing."
        exit 0
    }
}

Stop-Sleight

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
$local = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
if (-not $uv -and (Test-Path $local)) { $uv = $local }
$ours = $false
$pythonOurs = $false
if (Test-Path $StateFile) {
    try {
        $before = Get-Content $StateFile -Raw | ConvertFrom-Json
        $ours = ($before.uv_ours -eq $true)
        $pythonOurs = ($before.python_ours -eq $true)
    } catch { }
}
if (-not $uv) {
    # uv's own release archive for this PC, compared with its pinned SHA-256
    # before anything in it runs, then put where Astral's installer puts it.
    # PATH and the rest of the PC are left alone.
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    $uvTarget = @{ 'AMD64' = 'x86_64-pc-windows-msvc'; 'ARM64' = 'aarch64-pc-windows-msvc'; 'x86' = 'i686-pc-windows-msvc' }[$arch]
    $zip = "uv-$uvTarget.zip"
    $expected = if ($uvTarget) { Uv-Pin $zip } else { $null }
    $work = Join-Path $env:TEMP ('sleight-uv-' + [guid]::NewGuid().ToString('N'))
    $fetched = $false
    $matching = $false
    New-Item -ItemType Directory $work | Out-Null
    try {
        try {
            Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/$UvVersion/$zip" -OutFile (Join-Path $work $zip) -UseBasicParsing
            $fetched = $true
        } catch { }
        if ($fetched -and $expected) {
            $matching = ((Get-FileHash (Join-Path $work $zip) -Algorithm SHA256).Hash -eq $expected)
        }
        if ($matching) {
            Expand-Archive (Join-Path $work $zip) -DestinationPath (Join-Path $work 'uv')
            $bin = Split-Path $local
            New-Item -ItemType Directory -Force $bin | Out-Null
            foreach ($tool in 'uv.exe', 'uvx.exe', 'uvw.exe') {
                Copy-Item (Join-Path $work "uv\$tool") (Join-Path $bin $tool) -Force
            }
        }
    } finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }
    if (-not $fetched) {
        Refuse "Things that did not answer" "I installed nothing." `
            "uv $UvVersion did not download from github.com. Check the connection and paste the install line again." `
            "sleight-install-uv-download"
    }
    if (-not $matching) {
        Refuse "Things left as they were" "I installed nothing." `
            "The uv download from github.com does not match the checksum sleight carries for uv $UvVersion. Paste the install line again. If this message returns, send it to $contact." `
            "sleight-install-uv-checksum"
    }
    $uv = $local
    $ours = $true
}
if (-not (Test-Path $uv)) {
    Refuse "Things I could not find" "I installed nothing." "uv did not arrive in $env:USERPROFILE\.local\bin." "sleight-install-uv"
}

# The pinned Python is sleight's to remove only if it was not here before.
$env:UV_PYTHON_PREFERENCE = 'only-managed'
& $uv python find --managed-python $PythonVersion | Out-Null
if ($LASTEXITCODE -ne 0) { $pythonOurs = $true }

New-Item -ItemType Directory -Force $Copies | Out-Null
try {
    Copy-Item -Recurse $Source $Dest
    Remove-Item -Recurse -Force (Join-Path $Dest '.venv'), (Join-Path $Dest '.git') -ErrorAction SilentlyContinue
    if ($Archive -and (Test-Path $Archive)) {
        $hash = (Get-FileHash $Archive -Algorithm SHA256).Hash.Substring(0, 12).ToLower()
        Set-Content -Path (Join-Path $Dest 'src\sleight\BUILD') -Value "archive $hash" -Encoding ascii
    }
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    & $uv python install $PythonVersion
    if ($LASTEXITCODE -ne 0) { throw "uv python install" }
    # The checks' tools (ruff, hypothesis, pip-audit) are for the source, not for a friend.
    & $uv sync --locked --no-dev --project $Dest --python $PythonVersion
    if ($LASTEXITCODE -ne 0) { throw "uv sync" }
    $interpreter = Join-Path $Dest '.venv\Scripts\python.exe'
    $live = & $interpreter -c "import sleight.app, sleight.windows_restore; from sleight import windows_tap as t; import sys; print('yes' if t.available() else sys.getwindowsversion().build)"
    if ($LASTEXITCODE -ne 0) { throw "smoke" }
} catch {
    Remove-Item -Recurse -Force $Dest -ErrorAction SilentlyContinue
    Refuse "Things left as they were" "I kept the sleight you had, if there was one." `
        "The new copy did not install or start ($($_.Exception.Message)). Run the line again. If this message returns, send it to $contact." `
        "sleight-install-broken"
}

$windowless = Join-Path $Dest '.venv\Scripts\pythonw.exe'
$programs = [Environment]::GetFolderPath('Programs')
$startup = [Environment]::GetFolderPath('Startup')
$desktop = [Environment]::GetFolderPath('Desktop')
Shortcut (Join-Path $programs 'sleight.lnk') $windowless '-m sleight.app' 'sleight'
Shortcut (Join-Path $desktop 'sleight.lnk') $windowless '-m sleight.app' 'sleight'
Shortcut (Join-Path $programs 'sleight restore volumes.lnk') $windowless '-m sleight.windows_restore' 'Set back app volumes sleight turned down'
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
Shortcut (Join-Path $programs 'remove sleight.lnk') $powershell "-NoProfile -ExecutionPolicy Bypass -File `"$Root\uninstall.ps1`" -FromMenu" 'Remove sleight, setting app volumes back first'
# At every sign-in: puts back what a power cut, a crash or a sign-out left turned down.
Shortcut (Join-Path $startup 'sleight restore volumes.lnk') $windowless '-m sleight.windows_restore --sign-in' 'Set back app volumes sleight turned down'
Copy-Item (Join-Path $Source 'tools\windows\uninstall.ps1') (Join-Path $Root 'uninstall.ps1') -Force
@{ uv = $uv; uv_ours = $ours; python = $PythonVersion; python_ours = $pythonOurs; copy = $Dest } | ConvertTo-Json | Set-Content $StateFile -Encoding utf8
Get-ChildItem $Copies -Directory | Where-Object { $_.FullName -ne $Dest } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "sleight is installed. Start it from the Start menu or the desktop."
if ($live -eq 'yes') {
    Write-Host "Live system sound is available. Choose live in sleight's source menu."
} else {
    Write-Host "Live system sound needs Windows 10 2004 or later; this PC runs build $live. Files play, and live input in setup takes a capture device."
}
if ($smart -eq 2) {
    Write-Host "Smart App Control is evaluating this PC. If Windows turns it on, it will block sleight's Python."
}
Write-Host "To remove it, choose remove sleight in the Start menu."
