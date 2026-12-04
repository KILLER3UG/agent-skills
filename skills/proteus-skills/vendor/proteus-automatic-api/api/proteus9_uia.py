"""Clean Windows UI Automation (UIA) bridge for Proteus 9 Professional (Qt5).

Uses built-in Windows .NET UIAutomationClient via PowerShell with zero third-party
dependencies and zero process-memory reading or binary reverse-engineering.
"""
import json
from pathlib import Path
import subprocess


def default_pds_executable():
    """Locate Proteus 9 or Proteus 8 PDS.exe automatically."""
    import os
    local = os.environ.get("LOCALAPPDATA")
    candidates = []
    if local:
        candidates.append(Path(local) / "Programs" / "Labcenter Electronics" / "Proteus 9 Professional" / "Bin" / "PDS.exe")
    candidates.extend([
        Path(r"C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional\BIN\PDS.EXE"),
        Path(r"C:\Program Files\Labcenter Electronics\Proteus 8 Professional\BIN\PDS.EXE"),
        Path(r"D:\Proteus\BIN\PDS.EXE"),
    ])
    for path in candidates:
        if path.is_file():
            return path
    return candidates[-1]


def is_proteus9_executable(executable):
    exe = Path(executable).resolve()
    return (exe.parent / "Qt5Widgets.dll").is_file()


_PS_HELPER = r"""
param([int]$TargetPid, [string]$Action, [string]$Arg1 = "")
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ProcessIdProperty, $TargetPid
)
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $cond)
$main = $null
$fallbackMain = $null
$dialogs = @()
foreach ($w in $wins) {
    $cls = $w.Current.ClassName
    $nm = $w.Current.Name
    if ($cls -eq "Appln::FrameWindow" -and $nm -match "Proteus") {
        $main = $w
    } elseif ($nm -match "Proteus" -and -not $fallbackMain) {
        $fallbackMain = $w
    } elseif ($nm) {
        $dialogs += @{ name = $nm; cls = $cls }
    }
}
if (-not $main) { $main = $fallbackMain }
if (-not $main) {
    @{ ok = $false; ready = $false; dialogs = $dialogs } | ConvertTo-Json -Compress
    exit 0
}
function Find-ByTypeAndName($parent, $ctype, $name) {
    $c = New-Object System.Windows.Automation.AndCondition(
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $ctype)),
        (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $name))
    )
    return $parent.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
function Get-StatusInfo($win) {
    $sbCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::StatusBar
    )
    $sb = $win.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $sbCond)
    $statusText = if ($sb) { $sb.Current.Name } else { "" }
    $btns = @{}
    foreach ($bname in @("Run", "Pause", "Stop", "Advance")) {
        $b = Find-ByTypeAndName $win ([System.Windows.Automation.ControlType]::Button) $bname
        if ($b) { $btns[$bname] = [bool]$b.Current.IsEnabled }
    }
    $msgLabel = ""
    $allBtns = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Button
    )))
    foreach ($mb in $allBtns) {
        if ($mb.Current.Name -match "Message") { $msgLabel = $mb.Current.Name; break }
    }
    return @{ ok = $true; ready = $true; title = $win.Current.Name; status_text = $statusText; message_label = $msgLabel; buttons = $btns; dialogs = $dialogs }
}
if ($Action -eq "status") {
    (Get-StatusInfo $main) | ConvertTo-Json -Compress
} elseif ($Action -eq "click_button") {
    $btn = Find-ByTypeAndName $main ([System.Windows.Automation.ControlType]::Button) $Arg1
    if (-not $btn) {
        @{ ok = $false; error = "Button not found: $Arg1" } | ConvertTo-Json -Compress
        exit 0
    }
    if (-not $btn.Current.IsEnabled) {
        @{ ok = $false; error = "Button disabled: $Arg1" } | ConvertTo-Json -Compress
        exit 0
    }
    $btn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    Start-Sleep -Milliseconds 150
    (Get-StatusInfo $main) | ConvertTo-Json -Compress
} elseif ($Action -eq "screenshot") {
    Add-Type -AssemblyName System.Drawing
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class WinCapture {
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
}
"@
    $parts = $Arg1 -split "\|", 2
    $outPath = $parts[0]
    $doZoom = ($parts.Length -gt 1 -and $parts[1] -eq "1")
    $hwnd = [IntPtr]$main.Current.NativeWindowHandle
    if ([WinCapture]::IsIconic($hwnd)) {
        [WinCapture]::ShowWindow($hwnd, 9) | Out-Null
        Start-Sleep -Milliseconds 300
    }
    if ($doZoom) {
        $zBtn = Find-ByTypeAndName $main ([System.Windows.Automation.ControlType]::Button) "Zoom To View Entire Sheet"
        if ($zBtn -and $zBtn.Current.IsEnabled) {
            try { $zBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() } catch {}
            Start-Sleep -Milliseconds 350
        }
    }
    $rect = New-Object WinCapture+RECT
    if (-not [WinCapture]::GetWindowRect($hwnd, [ref]$rect)) {
        @{ ok = $false; error = "GetWindowRect failed" } | ConvertTo-Json -Compress
        exit 0
    }
    $w = [Math]::Max(1, $rect.Right - $rect.Left)
    $h = [Math]::Max(1, $rect.Bottom - $rect.Top)
    $bmp = New-Object System.Drawing.Bitmap($w, $h)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $hdc = $g.GetHdc()
    $pwOk = [WinCapture]::PrintWindow($hwnd, $hdc, 2)
    $g.ReleaseHdc($hdc)
    $method = "PrintWindow"
    # Verify not solid black; fall back to CopyFromScreen if needed
    $nonBlack = $false
    for ($sx = [int]($w * 0.25); $sx -lt [int]($w * 0.75); $sx += [Math]::Max(1, [int]($w / 10))) {
        for ($sy = [int]($h * 0.25); $sy -lt [int]($h * 0.75); $sy += [Math]::Max(1, [int]($h / 10))) {
            $px = $bmp.GetPixel($sx, $sy)
            if (($px.R + $px.G + $px.B) -gt 15) { $nonBlack = $true; break }
        }
        if ($nonBlack) { break }
    }
    if (-not $pwOk -or -not $nonBlack) {
        [WinCapture]::SetForegroundWindow($hwnd) | Out-Null
        Start-Sleep -Milliseconds 250
        $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0, (New-Object System.Drawing.Size($w, $h)))
        $method = "CopyFromScreen"
    }
    $g.Dispose()
    $parent = Split-Path -Parent $outPath
    if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    @{ ok = $true; path = $outPath; width = $w; height = $h; method = $method } | ConvertTo-Json -Compress
} elseif ($Action -eq "sim_log") {
    $openedHere = $false
    $logWin = Find-ByTypeAndName $main ([System.Windows.Automation.ControlType]::Window) "Simulation Log"
    if (-not $logWin) {
        $allBtns = $main.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::Button
        )))
        $msgBtn = $null
        foreach ($mb in $allBtns) {
            if ($mb.Current.Name -match "Message") { $msgBtn = $mb; break }
        }
        if (-not $msgBtn) {
            @{ ok = $false; error = "Simulation Log button not found" } | ConvertTo-Json -Compress
            exit 0
        }
        $msgBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $openedHere = $true
        for ($t = 0; $t -lt 20; $t++) {
            Start-Sleep -Milliseconds 150
            $logWin = Find-ByTypeAndName $main ([System.Windows.Automation.ControlType]::Window) "Simulation Log"
            if ($logWin) { break }
        }
    }
    if (-not $logWin) {
        @{ ok = $false; error = "Simulation Log window did not open" } | ConvertTo-Json -Compress
        exit 0
    }
    $tbl = Find-ByTypeAndName $logWin ([System.Windows.Automation.ControlType]::Table) "Log message table"
    $rows = @()
    if ($tbl) {
        $items = $tbl.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::DataItem
        )))
        $cells = @()
        foreach ($it in $items) { $cells += [string]$it.Current.Name }
        for ($i = 0; $i -lt $cells.Count; $i += 2) {
            $msg = $cells[$i]
            $ts = if ($i + 1 -lt $cells.Count) { $cells[$i + 1] } else { "" }
            if ($ts -and $ts -ne "N/A") {
                $rows += ($msg + " @" + $ts)
            } elseif ($msg) {
                $rows += $msg
            }
        }
    }
    if ($openedHere) {
        try {
            $wp = $logWin.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)
            $wp.Close()
        } catch {
            $closeBtn = Find-ByTypeAndName $logWin ([System.Windows.Automation.ControlType]::Button) "Close"
            if ($closeBtn) { try { $closeBtn.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() } catch {} }
        }
        Start-Sleep -Milliseconds 150
    }
    @{ ok = $true; lines = $rows; count = $rows.Count } | ConvertTo-Json -Compress
} else {
    @{ ok = $false; error = "Unknown action: $Action" } | ConvertTo-Json -Compress
}
"""


def _run_uia(pid, action, arg1="", timeout=15):
    cmd = [
        "powershell", "-NoProfile", "-NonInteractive", "-Command",
        "& { " + _PS_HELPER + " } -TargetPid " + str(int(pid))
        + " -Action " + json.dumps(action)
        + " -Arg1 " + json.dumps(arg1),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError(f"Proteus 9 UIA returned empty output: {proc.stderr.strip()}")
    return json.loads(out)


def status(pid):
    return _run_uia(pid, "status")


def click_button(pid, name):
    result = _run_uia(pid, "click_button", name)
    if not result.get("ok"):
        raise RuntimeError(result.get("error", f"Failed to invoke UIA button {name!r}"))
    return result


def screenshot(pid, destination, *, zoom_to_sheet=True, overwrite=False):
    """Capture the Proteus window as a PNG image (optionally zooming to view entire sheet)."""
    target = Path(destination).resolve()
    if target.suffix.lower() != ".png":
        raise ValueError("Screenshot destination must end with .png")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} exists; pass overwrite=True to replace it")
    arg = f"{target}|{'1' if zoom_to_sheet else '0'}"
    result = _run_uia(pid, "screenshot", arg, timeout=25)
    if not result.get("ok"):
        raise RuntimeError(result.get("error", "Screenshot capture failed"))
    return {
        "path": str(target),
        "width": int(result["width"]),
        "height": int(result["height"]),
        "method": result.get("method", "unknown"),
    }


def simulation_log(pid):
    """Read Proteus 9's Simulation Log table via UIA without touching the clipboard."""
    result = _run_uia(pid, "sim_log", timeout=20)
    if not result.get("ok"):
        raise RuntimeError(result.get("error", "Could not read Proteus 9 Simulation Log"))
    lines = result.get("lines") or []
    if isinstance(lines, str):
        lines = [lines]
    return "\n".join(lines)
