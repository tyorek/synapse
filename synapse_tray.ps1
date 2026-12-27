# Synapse tray helper (Windows laptop, all-users install).
# Puts a Synapse icon in the notification area. When the Synapse window
# (Edge/Brave --app window titled "Synapse") is minimized, it is hidden so it
# leaves the taskbar; clicking the tray icon (or Show) brings it back.
# Quit in the tray menu closes the Synapse window only; the background agent
# and relay keep running so reopening is fast.
# Show/launch goes through synapse-launch.ps1, which opens this account's own
# agent port, so one account never opens another account's Synapse.
param([int]$Port = 0)
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class NLWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  public static List<IntPtr> Find() {
    var res = new List<IntPtr>();
    EnumWindows(delegate(IntPtr h, IntPtr l) {
      if (GetWindow(h, 4) != IntPtr.Zero) return true; // GW_OWNER: skip owned windows
      var c = new StringBuilder(256); GetClassName(h, c, 256);
      if (c.ToString() != "Chrome_WidgetWin_1") return true;
      var t = new StringBuilder(256); GetWindowText(h, t, 256);
      if (t.ToString() != "Synapse") return true;
      uint pid; GetWindowThreadProcessId(h, out pid);
      try {
        var p = System.Diagnostics.Process.GetProcessById((int)pid).ProcessName.ToLower();
        if (p == "msedge" || p == "brave" || p == "chrome") res.Add(h);
      } catch {}
      return true;
    }, IntPtr.Zero);
    return res;
  }
}
"@
$App = 'C:\ProgramData\Synapse\app'
$Launcher = Join-Path $App 'synapse-launch.ps1'
$D = Join-Path $env:LOCALAPPDATA 'LocalQwenAgent'
New-Item -ItemType Directory -Path $D -Force | Out-Null
$Log = Join-Path $D 'tray.log'
function Log($m) { try { Add-Content -Path $Log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) } catch {} }

$mutex = New-Object System.Threading.Mutex($false, 'Local\SynapseTray')
if (-not $mutex.WaitOne(0)) { exit 0 }

$hidden = New-Object System.Collections.ArrayList

function Start-Launcher {
  Start-Process -FilePath 'powershell.exe' -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $Launcher + '"') -WindowStyle Hidden
}

function Show-Synapse {
  foreach ($h in @($hidden)) {
    if ([NLWin]::IsWindow($h)) {
      [void][NLWin]::ShowWindow($h, 5)   # SW_SHOW
      [void][NLWin]::ShowWindow($h, 9)   # SW_RESTORE
      [void][NLWin]::SetForegroundWindow($h)
    }
  }
  $hidden.Clear()
  $vis = @([NLWin]::Find() | Where-Object { [NLWin]::IsWindowVisible($_) })
  if ($vis.Count -eq 0) {
    Log 'no window; launching Synapse'
    Start-Launcher
  } else {
    foreach ($h in $vis) {
      if ([NLWin]::IsIconic($h)) { [void][NLWin]::ShowWindow($h, 9) }
      [void][NLWin]::SetForegroundWindow($h)
    }
  }
}

function Close-Synapse {
  foreach ($h in @($hidden) + @([NLWin]::Find())) {
    if ([NLWin]::IsWindow($h)) { [void][NLWin]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }  # WM_CLOSE
  }
  $hidden.Clear()
  Log 'quit from tray: closed Synapse window'
}

$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = New-Object System.Drawing.Icon((Join-Path $App 'synapse.ico'))
$ni.Text = 'Synapse'
$menu = New-Object System.Windows.Forms.ContextMenuStrip
[void]$menu.Items.Add('Show Synapse', $null, [System.EventHandler]{ Show-Synapse })
[void]$menu.Items.Add('-')
[void]$menu.Items.Add('Quit (close window)', $null, [System.EventHandler]{ Close-Synapse })
$ni.ContextMenuStrip = $menu
$ni.add_MouseClick({ param($s, $e) if ($e.Button -eq [System.Windows.Forms.MouseButtons]::Left) { Show-Synapse } })
$ni.Visible = $true

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 300
$timer.add_Tick({
  foreach ($h in @($hidden)) { if (-not [NLWin]::IsWindow($h)) { [void]$hidden.Remove($h) } }
  foreach ($h in [NLWin]::Find()) {
    if ([NLWin]::IsWindowVisible($h) -and [NLWin]::IsIconic($h)) {
      [void][NLWin]::ShowWindow($h, 0)   # SW_HIDE: leaves the taskbar, stays in the tray
      if (-not $hidden.Contains($h)) { [void]$hidden.Add($h) }
      Log ("minimized -> hidden to tray hwnd=" + $h)
    }
  }
})
$timer.Start()
Log ("tray started pid " + $PID + " port " + $Port)
[System.Windows.Forms.Application]::Run()
$ni.Visible = $false
