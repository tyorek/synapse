# Synapse launcher (laptop, all users).
# Program files: C:\ProgramData\Synapse (read/execute for users).
# Per-user data:  %LOCALAPPDATA%\LocalQwenAgent (chats, config, logs).
# Each account gets its own agent port: labadmin keeps 8770; every other
# account gets a port recorded in its own config.json (range 8771-8869).
# The shared Qwen relay on 127.0.0.1:18080 runs as labadmin (scheduled task
# "Synapse relay"); only labadmin's launcher starts or stops it directly.
#   synapse-launch.ps1            start own agent if needed, tray helper, open window
#   synapse-launch.ps1 -TrayOnly  start own agent if needed and the tray helper
#   synapse-launch.ps1 -Stop      stop own agent (and the relay if labadmin)
#   synapse-launch.ps1 -Check     show own port and test the path to Qwen
param([switch]$Stop, [switch]$Check, [switch]$TrayOnly)
$ErrorActionPreference = 'SilentlyContinue'
$Root = 'C:\ProgramData\Synapse'
$App = Join-Path $Root 'app'
$PyW = Join-Path $Root 'python\pythonw.exe'
$Py = Join-Path $Root 'python\python.exe'
$Agent = Join-Path $App 'local_qwen_agent.py'
$Tunnel = Join-Path $App 'qwen_tunnel.py'
$Tray = Join-Path $App 'synapse_tray.ps1'
$Data = Join-Path $env:LOCALAPPDATA 'LocalQwenAgent'
$Conf = Join-Path $Data 'config.json'
$LogF = Join-Path $Data 'launch.log'
$Me = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$MeSid = $Me.User.Value
$RelayOwner = 'HOMELAB\labadmin'   # the account that runs the shared relay; set this to your own
$IsRelayOwner = ($Me.Name -ieq $RelayOwner)

function Log($m) { try { Add-Content -Path $LogF -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) } catch {} }
function Say($m) { if ($Stop -or $Check) { Write-Output $m } ; Log $m }

New-Item -ItemType Directory -Path $Data -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $Data 'chats') -Force | Out-Null
# Data folder lives under this account's own %LOCALAPPDATA%, which other standard accounts cannot read.
# (Do not rewrite its ACLs here: icacls /inheritance:r /T strips file ACEs and locks the files.)

function Read-Conf {
  if (Test-Path $Conf) { try { return (Get-Content -Raw -Path $Conf | ConvertFrom-Json) } catch { return $null } }
  return $null
}
function Write-Conf($obj) {
  $json = $obj | ConvertTo-Json -Depth 6
  [IO.File]::WriteAllText($Conf, $json + "`r`n", (New-Object Text.UTF8Encoding($false)))
}
function ListenerPid([int]$port) {
  $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -eq '127.0.0.1' -or $_.LocalAddress -eq '0.0.0.0' -or $_.LocalAddress -eq '::' }
  if ($c) { return [int](@($c)[0].OwningProcess) }
  return 0
}
function ProcSid([int]$procId) {
  $out = & $Py (Join-Path $App 'proc_owner.py') $procId 2>$null
  if ($out) { return ([string]$out).Trim() }
  return $null
}
function PortState([int]$port) {
  # 'free', 'mine', or 'other'
  $p = ListenerPid $port
  if ($p -eq 0) { return 'free' }
  $sid = ProcSid $p
  if ($sid -eq $MeSid) { return 'mine' }
  return 'other'
}
function Healthy([int]$port) {
  try { $r = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 2; return [bool]$r.ok } catch { return $false }
}
function ReservedPorts {
  # Ports already assigned to other accounts (registry holds port numbers only).
  $res = @{}
  $dir = Join-Path $Root 'ports'
  Get-ChildItem -Path $dir -Filter *.port -ErrorAction SilentlyContinue | ForEach-Object {
    $sid = $_.BaseName
    $v = (Get-Content -Raw $_.FullName).Trim()
    if ($sid -ne $MeSid -and $v -match '^\d+$') { $res[[int]$v] = $sid }
  }
  return $res
}
function Register-Port([int]$port) {
  $f = Join-Path (Join-Path $Root 'ports') ($MeSid + '.port')
  try {
    if (-not (Test-Path $f) -or ((Get-Content -Raw $f).Trim() -ne [string]$port)) { [IO.File]::WriteAllText($f, [string]$port) }
  } catch { Log "could not register port: $($_.Exception.Message)" }
}
function Pick-Port {
  $cfg = Read-Conf
  if ($IsRelayOwner) {
    $p = 8770
    if ($cfg -and $cfg.port) { $p = [int]$cfg.port }
    return $p
  }
  $reserved = ReservedPorts
  $candidates = @()
  if ($cfg -and $cfg.port -and [int]$cfg.port -ne 8770) { $candidates += [int]$cfg.port }
  $reg = Join-Path (Join-Path $Root 'ports') ($MeSid + '.port')
  if (Test-Path $reg) { $v = (Get-Content -Raw $reg).Trim(); if ($v -match '^\d+$') { $candidates += [int]$v } }
  # Stable preference from the account SID, then linear probe.
  $rid = [int]($MeSid.Split('-')[-1])
  $start = 8771 + ($rid % 99)
  for ($i = 0; $i -lt 99; $i++) { $candidates += 8771 + (($start - 8771 + $i) % 99) }
  foreach ($c in $candidates) {
    if ($c -eq 8770 -or $c -eq 18080) { continue }
    if ($reserved.ContainsKey($c)) { continue }
    if ((PortState $c) -eq 'other') { continue }
    return $c
  }
  return 0
}

$port = Pick-Port
if ($port -eq 0) { Say 'Synapse: no free port for this account.'; exit 1 }

# Make sure this account has its own config with its own port and the shared relay endpoint.
if (-not $IsRelayOwner) {
  $cfg = Read-Conf
  $defaultEp = @([pscustomobject]@{ name = 'SSH relay to the model server'; url = 'http://127.0.0.1:18080'; timeout = 20 })
  if (-not $cfg) {
    $cfg = [pscustomobject]@{ port = $port; endpoints = $defaultEp; model = 'qwen4-35b-a3b'; auto_approve = $true; context_limit = 262144 }
    Write-Conf $cfg
    Log "created config for $($Me.Name) on port $port"
  } elseif ((-not $cfg.port) -or [int]$cfg.port -ne $port -or -not $cfg.endpoints -or @($cfg.endpoints).Count -eq 0) {
    $cfg | Add-Member -NotePropertyName port -NotePropertyValue $port -Force
    if (-not $cfg.endpoints -or @($cfg.endpoints).Count -eq 0) { $cfg | Add-Member -NotePropertyName endpoints -NotePropertyValue $defaultEp -Force }
    Write-Conf $cfg
    Log "updated config for $($Me.Name) to port $port"
  }
  Register-Port $port
}

if ($Check) {
  Say ("user {0}  agent port {1}  port state {2}" -f $Me.Name, $port, (PortState $port))
  & $Py $Tunnel --check
  & $Py $Agent --check --port $port
  exit 0
}

if ($Stop) {
  if ((PortState $port) -eq 'mine') { & $Py $Agent --stop --port $port } else { Say 'Synapse is not running for this account.' }
  if ($IsRelayOwner) {
    Get-NetTCPConnection -LocalPort 18080 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
      if ((ProcSid $_.OwningProcess) -eq $MeSid) { Stop-Process -Id $_.OwningProcess -Force }
    }
    Say 'Relay stopped.'
  }
  exit 0
}

# Shared relay: only labadmin can run it (it uses that account's SSH key).
if ((ListenerPid 18080) -eq 0) {
  if ($IsRelayOwner) {
    Start-Process -FilePath $PyW -ArgumentList ('"' + $Tunnel + '"') -WindowStyle Hidden
    Log 'started shared relay'
  } else {
    Log 'relay on 18080 not running (runs as labadmin while that account is logged on)'
  }
}

# Own agent.
if (-not (((PortState $port) -eq 'mine') -and (Healthy $port))) {
  if ((PortState $port) -eq 'other') { Log "port $port taken by another account; not starting"; exit 1 }
  Start-Process -FilePath $PyW -ArgumentList ('"' + $Agent + '" --serve --no-browser --port ' + $port) -WindowStyle Hidden
  $n = 0
  while (-not (Healthy $port) -and $n -lt 40) { Start-Sleep -Milliseconds 500; $n++ }
  Log "started agent on port $port (healthy=$(Healthy $port))"
}

# Tray helper (single instance per session via its own mutex).
Start-Process -FilePath 'powershell.exe' -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $Tray + '" -Port ' + $port) -WindowStyle Hidden

if ($TrayOnly) { exit 0 }

$url = "http://127.0.0.1:$port/"
$pf86 = ${env:ProgramFiles(x86)}
$browsers = @(
  "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
  "$pf86\BraveSoftware\Brave-Browser\Application\brave.exe",
  "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe",
  "$pf86\Microsoft\Edge\Application\msedge.exe",
  "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
)
foreach ($b in $browsers) {
  if ($b -and (Test-Path $b)) { Start-Process -FilePath $b -ArgumentList "--app=$url"; exit 0 }
}
Start-Process $url
exit 0
