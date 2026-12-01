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
$dialogs = @()
foreach ($w in $wins) {
    $cls = $w.Current.ClassName
    $nm = $w.Current.Name
    if ($cls -eq "Appln::FrameWindow" -and $nm -match "Proteus") {
        $main = $w
    } elseif ($nm) {
        $dialogs += @{ name = $nm; cls = $cls }
    }
}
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
    return @{ ok = $true; ready = $true; title = $win.Current.Name; status_text = $statusText; buttons = $btns; dialogs = $dialogs }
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
