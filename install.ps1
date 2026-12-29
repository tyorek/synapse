# Synapse source installer for Windows (PowerShell 5.1 or later).
# Installs Synapse for the current user into %LOCALAPPDATA%\Synapse, installs the
# Office packages, and adds a Start Menu shortcut. No administrator rights needed.
#
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 -Launch
param([switch]$Launch, [switch]$NoDeps, [string]$Python)
$ErrorActionPreference = 'Stop'

$Src = Split-Path -Parent $MyInvocation.MyCommand.Path
$Dest = Join-Path $env:LOCALAPPDATA 'Synapse'
$App = Join-Path $Dest 'app'

function Find-Python {
  $candidates = @()
  $py = Get-Command py -ErrorAction SilentlyContinue
  if ($py) {
    try {
      $exe = & $py.Source -3 -c "import sys; print(sys.executable)" 2>$null
      if ($LASTEXITCODE -eq 0 -and $exe) { $candidates += ([string]$exe).Trim() }
    } catch {}
  }
  foreach ($name in 'python', 'python3') {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($c -and $c.Source -notmatch 'WindowsApps') { $candidates += $c.Source }
  }
  foreach ($c in $candidates) {
    try {
      $v = & $c -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
      if ($LASTEXITCODE -eq 0 -and $v) {
        $parts = ([string]$v).Trim().Split('.')
        if ([int]$parts[0] -gt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 9)) { return $c }
      }
    } catch {}
  }
  return $null
}

if ($Python) {
  if (-not (Test-Path $Python)) { Write-Error "Python not found at $Python"; exit 1 }
} else {
  $Python = Find-Python
}
if (-not $Python) {
  Write-Error 'Python 3.9 or later was not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), or use the standalone Synapse.exe from the GitHub Releases page, which needs no Python.'
  exit 1
}
Write-Host "Using Python: $Python"

New-Item -ItemType Directory -Path $App -Force | Out-Null
$files = @('local_qwen_agent.py', 'computer_mcp.py', 'synapse_extras.py', 'synapse_providers.py', 'synapse_browser.py', 'stopctl.py', 'qwen_tunnel.py',
           'proc_owner.py', 'speech_worker.py', 'synapse-launch.ps1', 'synapse_tray.ps1', 'config.example.json', 'LICENSE', 'README.md')
foreach ($f in $files) {
  $p = Join-Path $Src $f
  if (Test-Path $p) { Copy-Item -Path $p -Destination $App -Force }
}
foreach ($icon in 'synapse.ico', 'synapse.png') {
  $p = Join-Path $Src $icon
  if (Test-Path $p) { Copy-Item -Path $p -Destination $App -Force }
}
$ext = Join-Path $Src 'browser-extension'
if (Test-Path $ext) { Copy-Item -Path $ext -Destination $App -Recurse -Force }

if (-not $NoDeps) {
  Write-Host 'Installing Office packages (openpyxl, python-docx, python-pptx)...'
  & $Python -m pip install --quiet --disable-pip-version-check --user openpyxl python-docx python-pptx
  if ($LASTEXITCODE -ne 0) { Write-Warning 'Office packages could not be installed; the Office tools will report that they are missing.' }
}

# Launcher: starts the server with pythonw (no console window) and opens the UI.
$PyW = Join-Path (Split-Path -Parent $Python) 'pythonw.exe'
if (-not (Test-Path $PyW)) { $PyW = $Python }
$StartCmd = Join-Path $Dest 'Synapse.cmd'
$cmd = "@echo off`r`nstart `"Synapse`" `"$PyW`" `"$App\local_qwen_agent.py`" %*`r`n"
[IO.File]::WriteAllText($StartCmd, $cmd, (New-Object Text.ASCIIEncoding))

$Programs = [Environment]::GetFolderPath('Programs')
$ws = New-Object -ComObject WScript.Shell
$Lnk = Join-Path $Programs 'Synapse.lnk'
$AgentPath = Join-Path $App 'local_qwen_agent.py'
# Keep an existing Synapse shortcut that starts a different install.
if (Test-Path $Lnk) {
  $old = $ws.CreateShortcut($Lnk)
  if (($old.TargetPath + ' ' + $old.Arguments) -notlike ('*' + $AgentPath + '*')) { $Lnk = Join-Path $Programs 'Synapse (source).lnk' }
}
$sc = $ws.CreateShortcut($Lnk)
$sc.TargetPath = $PyW
$sc.Arguments = '"' + (Join-Path $App 'local_qwen_agent.py') + '"'
$sc.WorkingDirectory = $App
$sc.Description = 'Synapse local desktop AI assistant'
$ico = Join-Path $App 'synapse.ico'
if (Test-Path $ico) { $sc.IconLocation = $ico }
$sc.Save()

Write-Host "Synapse installed to $Dest"
Write-Host "Start Menu shortcut: $Lnk"
Write-Host 'Open Synapse, then click "Model / API" in the top bar to connect a local LLM or a cloud API.'
if ($Launch) { Start-Process -FilePath $PyW -ArgumentList ('"' + (Join-Path $App 'local_qwen_agent.py') + '"') -WorkingDirectory $App }
