# vi-scripter agent: runs on the Windows machine that has LabVIEW, as the logged-in user.
# It reads requests from <Dir>\rpc\req.txt and drives LabVIEW through COM.
# Keep this file ASCII: Windows PowerShell reads BOM-less files as ANSI.
param([string]$Dir = $PSScriptRoot, [int]$IdleSeconds = 300)

Add-Type -AssemblyName Microsoft.VisualBasic
$ErrorActionPreference = 'Stop'
$viDir = Join-Path $Dir 'vi'
$rpc = Join-Path $Dir 'rpc'
$refs = @{}
$lv = $null
$visible = Test-Path -LiteralPath (Join-Path $Dir 'visible')
$shown = @{}
$created = $false
$mutex = New-Object System.Threading.Mutex($true, ('vi-scripter' + ($Dir.ToLower() -replace '[^a-z0-9]', '_')), [ref]$created)
if (-not $created) { exit }

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ViScripterWindows {
    delegate bool Each(IntPtr window, IntPtr extra);
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern bool EnumWindows(Each each, IntPtr extra);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr window, System.Text.StringBuilder text, int max);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")] static extern void SwitchToThisWindow(IntPtr window, bool altTab);
    [DllImport("user32.dll")] static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);

    // Windows of a VI, found by file name so that any LabVIEW language works.
    public static IntPtr[] OfVi(int target, string name) {
        var found = new System.Collections.Generic.List<IntPtr>();
        EnumWindows((window, extra) => {
            uint process;
            GetWindowThreadProcessId(window, out process);
            if (process == (uint)target && IsWindowVisible(window)) {
                var text = new System.Text.StringBuilder(512);
                GetWindowText(window, text, 512);
                var title = text.ToString();
                if (title.StartsWith(name + " ") || title.Contains(":" + name + " ")) found.Add(window);
            }
            return true;
        }, IntPtr.Zero);
        return found.ToArray();
    }

    // Ctrl+E switches from the front panel to the block diagram. Keys are only sent if the
    // window really got the focus, so they can never land in another program.
    public static bool CtrlE(IntPtr window) {
        ShowWindow(window, 9);
        // Injecting an unassigned key lets a background process take focus and does nothing else.
        // (A tap on Alt would open the menu, and then Ctrl+E would pick Edit.)
        keybd_event(0xE8, 0, 0, UIntPtr.Zero);
        keybd_event(0xE8, 0, 2, UIntPtr.Zero);
        SetForegroundWindow(window);
        if (GetForegroundWindow() != window) SwitchToThisWindow(window, true);
        System.Threading.Thread.Sleep(400);
        if (GetForegroundWindow() != window) return false;
        keybd_event(0x11, 0, 0, UIntPtr.Zero);
        keybd_event(0x45, 0, 0, UIntPtr.Zero);
        keybd_event(0x45, 0, 2, UIntPtr.Zero);
        keybd_event(0x11, 0, 2, UIntPtr.Zero);
        return true;
    }

    // A hidden LabVIEW still owns a "visible" 0x0 window, so only windows with a size count.
    public static int Visible(int target) {
        int count = 0;
        EnumWindows((window, extra) => {
            uint process;
            GetWindowThreadProcessId(window, out process);
            Rect rect;
            if (process == (uint)target && IsWindowVisible(window) && GetWindowRect(window, out rect)
                && rect.Right > rect.Left && rect.Bottom > rect.Top) count++;
            return true;
        }, IntPtr.Zero);
        return count;
    }
}
'@

# The leading comma stops PowerShell from unrolling one-element arrays.
function Call($o, $n, $a) { $r = [Microsoft.VisualBasic.Interaction]::CallByName($o, $n, [Microsoft.VisualBasic.CallType]::Method, [object[]]$a); , $r }
function Prop($o, $n) { [Microsoft.VisualBasic.Interaction]::CallByName($o, $n, [Microsoft.VisualBasic.CallType]::Get, [object[]]@()) }

function App {
    if ($script:lv) {
        try { [void](Prop $script:lv 'Version'); return $script:lv } catch { $script:refs.Clear() }
    }
    $script:lv = [Activator]::CreateInstance([Type]::GetTypeFromProgID('LabVIEW.Application'))
    return $script:lv
}

# [string] strips the PSObject wrapper that cmdlets add; COM rejects it.
function Vi([string]$path) {
    $app = App
    if ($refs.ContainsKey($path)) {
        try { [void](Prop $refs[$path] 'ExecState'); return $refs[$path] } catch { $refs.Remove($path) }
    }
    if (-not (Test-Path -LiteralPath $path)) { throw "file not found: $path" }
    # Holding the reference keeps the VI, and its unsaved edits, in memory.
    $refs[$path] = Call $app 'GetVIReference' @($path)
    return $refs[$path]
}

function RunVi($vi, $seconds) {
    if ((Prop $vi 'ExecState') -eq 0) { throw 'the VI is broken (broken run arrow)' }
    [void](Call $vi 'Run' @($true))
    $end = (Get-Date).AddSeconds($seconds)
    Start-Sleep -Milliseconds 50
    while ((Prop $vi 'ExecState') -gt 1) {
        if ((Get-Date) -gt $end) { [void](Call $vi 'Abort' @()); throw "timeout after ${seconds}s, VI aborted" }
        Start-Sleep -Milliseconds 100
    }
}

# Visible mode: open the block diagram of each VI being edited and highlight what changed.
function Get-ViWindows($target) {
    $name = Split-Path -Leaf $target
    @(Get-LabVIEWProcess | ForEach-Object { [ViScripterWindows]::OfVi($_.Id, $name) })
}

function Open-Diagram($target) {
    if (@(Get-ViWindows $target).Count -ge 2) { return }
    [void](Call (Vi $target) 'OpenFrontPanel' @($true, [int]1))
    Start-Sleep -Milliseconds 500
    $windows = @(Get-ViWindows $target)
    if ($windows.Count -ne 1 -or -not [ViScripterWindows]::CtrlE($windows[0])) { return }
    $end = (Get-Date).AddSeconds(5)
    while (@(Get-ViWindows $target).Count -lt 2 -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
}

function Show-Diagram($target, $at) {
    if (-not $visible -or $target.StartsWith($viDir, [StringComparison]::OrdinalIgnoreCase)) { return }
    try {
        Open-Diagram $target
        $shown[$target] = $true
        if ($at) {
            $list = @(Get-Objects $target)
            for ($i = 0; $i -lt $list.Count; $i++) {
                $f = $list[$i].Split("`t")
                if ([int]$f[2] -eq [int]$at[0] -and [int]$f[3] -eq [int]$at[1] -and $f[1] -notmatch '(Diagram|Terminal|Wire)$') {
                    [void](Server 'Show' $target "$i 0 0")
                    break
                }
            }
        }
        Start-Sleep -Milliseconds 500
    } catch { }  # watching is a convenience: never fail the command because of it
}

function Set-Visible($on) {
    $flag = Join-Path $Dir 'visible'
    if ($on) { Set-Content -LiteralPath $flag -Value 1; $script:visible = $true }
    else {
        Remove-Item -LiteralPath $flag -ErrorAction SilentlyContinue
        $script:visible = $false
        foreach ($path in @($shown.Keys)) { try { [void](Call (Vi $path) 'CloseFrontPanel' @()) } catch { } }
        $shown.Clear()
    }
    'ok'
}

function Test-Unsaved($path) {
    try { return (Prop $refs[$path] 'VIModificationBitSet') -ne 0 } catch { return $false }
}

function Get-LabVIEWProcess {
    $session = (Get-Process -Id $PID).SessionId
    @(Get-Process LabVIEW -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $session })
}

# A LabVIEW started through COM has no window: without this it stays running until killed by hand.
# Returns why it was left running, or nothing when it is closed.
function Close-LabVIEW($force) {
    $running = @(Get-LabVIEWProcess)
    if ($running.Count -eq 0) { $script:lv = $null; $refs.Clear(); return }
    $unsaved = @($refs.Keys | Where-Object { -not $_.StartsWith($viDir, [StringComparison]::OrdinalIgnoreCase) -and (Test-Unsaved $_) })
    if (-not $force) {
        if (@($running | Where-Object { [ViScripterWindows]::Visible($_.Id) -gt 0 }).Count) {
            return 'LabVIEW has open windows'
        }
        if ($unsaved.Count) { return "unsaved changes in $($unsaved -join ', ')" }
    } else {
        # Reverting first avoids the "save changes?" dialog.
        foreach ($path in $unsaved) { try { [void](Call $refs[$path] 'Revert' @()) } catch { } }
    }
    $app = App
    $refs.Clear()
    $shown.Clear()
    try { [void](Call $app 'Quit' @()) } catch { }
    $script:lv = $null
    $app = $null
    [GC]::Collect(); [GC]::WaitForPendingFinalizers()
    $end = (Get-Date).AddSeconds(20)
    while (@(Get-LabVIEWProcess).Count -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 250 }
    if (@(Get-LabVIEWProcess).Count) {
        if (-not $force) { return 'LabVIEW did not close (is it asking to save changes?)' }
        Get-LabVIEWProcess | Stop-Process -Force
    }
}

# Runs one of the scripting VIs against a target VI. $numbers feeds its "input string" control.
function Server($name, $target, $numbers, $inputs = @{}) {
    [void](Vi $target)
    $s = Vi (Join-Path $viDir "viscripter_$name.vi")
    [void](Call $s 'SetControlValue' @('vi path', [string]$target))
    if ($null -ne $numbers) { [void](Call $s 'SetControlValue' @('input string', [string]$numbers)) }
    foreach ($k in $inputs.Keys) { [void](Call $s 'SetControlValue' @($k, $inputs[$k])) }
    RunVi $s 30
    foreach ($n in 'error out', 'error out 2') {
        try { $e = Call $s 'GetControlValue' @($n) } catch { continue }
        if ($e[0]) { throw "$name error $($e[1]): $($e[2] -replace '<[^>]*>|\s+', ' ')" }
    }
    return $s
}

function Get-Objects($target) {
    $s = Server 'Objects' $target $null
    $c = Call $s 'GetControlValue' @('Array'); $p = Call $s 'GetControlValue' @('Array 2')
    if ($c.Length -eq 0) { throw "cannot read $target" }
    $u = Call $s 'GetControlValue' @('Array 3')
    for ($i = 0; $i -lt $c.Length; $i++) { "$i`t$($c[$i])`t$($p[$i][0])`t$($p[$i][1])`t$($u[$i])" }
}

function Get-Terms($target) {
    $s = Server 'Terms' $target $null
    $c = Call $s 'GetControlValue' @('Array'); $p = Call $s 'GetControlValue' @('Array 2'); $n = Call $s 'GetControlValue' @('Nombre')
    $src = Call $s 'GetControlValue' @('Array 3'); $wire = Call $s 'GetControlValue' @('Array 4')
    $u = Call $s 'GetControlValue' @('Array 6')
    for ($i = 0; $i -lt $c.Length; $i++) {
        $way = if ($src[$i]) { 'out' } else { 'in' }
        $w = if ($wire[$i]) { "w$($wire[$i])" } else { '-' }
        "$i`t$($c[$i])`t$($p[$i][0])`t$($p[$i][1])`t$way`t$w`t$($n[$i])`t$($u[$i])"
    }
}

# What the 'objects' command prints. Terminals and wires are most of a diagram: only with 'all'.
function Show-Objects($target, $mode) {
    if ($mode -and $mode -ne 'all') { throw "unknown option: $mode (only 'all')" }
    foreach ($line in @(Get-Objects $target)) {
        $f = $line.Split("`t")
        if ($mode -ne 'all' -and ($f[1] -eq 'Wire' -or ($f[1] -like '*Terminal' -and $f[1] -ne 'ControlTerminal'))) { continue }
        "#$($f[4])`t$($f[1])`t$($f[2]),$($f[3])"
    }
}

# What the 'terms' command prints. $filter is 'free' (unwired) or a terminal name.
function Show-Terms($target, $filter) {
    @(Get-Terms $target) | ForEach-Object {
        $f = $_.Split("`t")
        if (-not $filter -or ($filter -ceq 'free' -and $f[5] -eq '-') -or $f[6] -ceq $filter) {
            "#$($f[7])`t$($f[4])`t$($f[5])`t$($f[2]),$($f[3])`t$($f[6])"
        }
    } | Select-Object -Unique
}

# Id of the first object that is in $after but was not in $before and matches $kind.
function Get-NewId($before, $after, $kind) {
    $old = @{}
    foreach ($line in $before) { $old[$line.Split("`t")[4]] = $true }
    foreach ($line in $after) {
        $f = $line.Split("`t")
        if (-not $old.ContainsKey($f[4]) -and $f[1] -match $kind) { return "#$($f[4])" }
    }
    return 'ok'
}

function Assert-Index($list, $idx, $what) {
    if ([int]$idx -lt 0 -or [int]$idx -ge $list.Count) { throw "$what $idx out of range (0..$($list.Count-1))" }
}

# Class of object $idx, as listed by Get-Objects.
function Get-Kind($list, $idx) {
    Assert-Index $list $idx 'object'
    return $list[[int]$idx].Split("`t")[1]
}

function Move-Object($target, $idx, $x, $y) {
    $wx = [int]$x; $wy = [int]$y
    Assert-Index @(Get-Objects $target) $idx 'object'
    for ($try = 1; $try -le 4; $try++) {
        [void](Server 'Move' $target "$idx $wx $wy")
        $f = @(Get-Objects $target)[[int]$idx].Split("`t")
        if ([int]$f[2] -eq [int]$x -and [int]$f[3] -eq [int]$y) { return 'ok' }
        # Control terminals land short on the first write; repeating the same value fixes it.
        if ($try -ge 2) { $wx += [int]$x - [int]$f[2]; $wy += [int]$y - [int]$f[3] }
    }
    throw "object $idx ended at ($($f[2]),$($f[3])), wanted ($x,$y)"
}

function Remove-Object($target, $idx) {
    $o = @(Get-Objects $target)
    if ((Get-Kind $o $idx) -like '*Diagram') { throw 'a diagram cannot be deleted' }
    [void](Server 'Delete' $target "$idx 0 0")
    $after = @(Get-Objects $target).Count
    if ($after -ge $o.Count) { throw "nothing was deleted ($after objects)" }
    'ok'
}

function Add-SubVi($target, $sub, $x, $y) {
    # A VI inside an .llb is not a file of its own: check the library instead.
    if (-not (Test-Path -LiteralPath ($sub -replace '(?<=\.llb)\\.*$', ''))) { throw "file not found: $sub" }
    if ($sub -eq $target) { throw 'a VI cannot contain itself' }
    $isSub = { $_.Split("`t")[1] -eq 'SubVI' }
    $old = @(Get-Objects $target)
    $before = @($old | Where-Object $isSub).Count
    [void](Server 'SubVi' $target '0 0 0' @{ path = [string]$sub; style = [uint32]0; location = [object[]]@([int]$x, [int]$y) })
    $now = @(Get-Objects $target)
    if (@($now | Where-Object $isSub).Count -le $before) { throw 'the SubVI was not created' }
    Get-NewId $old $now '^SubVI$'
}

# Duplicates (or moves) object $idx of $source into diagram $diag of $target.
function Put-Object($source, $idx, $target, $diag, $x, $y, $duplicate) {
    $o = @(Get-Objects $source)
    $kind = Get-Kind $o $idx
    if ($kind -like '*Diagram') { throw 'a diagram cannot be copied' }
    $before = @(Get-Objects $target)
    $diagrams = @($before | Where-Object { $_.Split("`t")[1] -like '*Diagram' }).Count
    if ([int]$diag -lt 0 -or [int]$diag -ge $diagrams) { throw "diagram $diag out of range (0..$($diagrams-1))" }
    $key = { $f = $_.Split("`t"); "$($f[1])`t$($f[2])`t$($f[3])" }
    $old = @($before | ForEach-Object $key)
    [void](Server 'Copy' $source "$idx $diag 0" @{
        'vi path 2' = [string]$target
        'position' = [object[]]@([int]$x, [int]$y)
        'Duplicate? (F)' = [bool]$duplicate })
    $after = @(Get-Objects $target)
    if ($duplicate -and $after.Count -le $before.Count) { throw 'nothing was copied' }
    $new = @($after | Where-Object { $f = $_.Split("`t"); $f[1] -eq $kind -and $old -notcontains "$($f[1])`t$($f[2])`t$($f[3])" })
    if ($new.Count -eq 0) { return 'ok' }
    $n = $new[0].Split("`t")
    if ([int]$n[2] -ne [int]$x -or [int]$n[3] -ne [int]$y) { [void](Move-Object $target $n[0] $x $y) }
    "#$($n[4])"
}

# Position of each piece on the block diagram of viscripter_Templates.vi.
$pieces = @{
    add = '121,198'; subtract = '255,198'; multiply = '388,198'; divide = '521,198'; increment = '655,198'
    greater = '788,198'; less = '922,198'; equal = '1055,198'
    and = '119,301'; not = '255,301'; select = '384,295'; 'index-array' = '515,296'; 'build-array' = '649,305'
    'array-size' = '782,298'; wait = '916,293'; concat = '1049,301'
    number = '125,393'; string = '258,393'; boolean = '390,395'; bundle = '515,394'; unbundle = '649,394'
    while = '131,495'; for = '398,495'; case = '665,495'
    label = '1118,835'
    'decrement' = '1162,138'; 'abs' = '1262,138'; 'sqrt' = '1362,138'; 'negate' = '1462,138'
    'round' = '1162,219'; 'quotient' = '1261,218'; 'or' = '1362,221'; 'xor' = '1460,221'
    'not-equal' = '1162,299'; 'greater-equal' = '1262,299'; 'less-equal' = '1362,299'; 'equal-zero' = '1462,299'
    'random' = '1164,378'; 'tick-count' = '1256,373'; 'string-length' = '1356,380'; 'string-subset' = '1456,373'
    'search-replace' = '1156,453'; 'match-pattern' = '1256,453'; 'number-to-string' = '1356,453'; 'string-to-number' = '1456,453'
    'format-fraction' = '1156,533'; 'format-string' = '1256,535'; 'scan-string' = '1356,531'; 'replace-subset' = '1456,541'
    'array-insert' = '1156,613'; 'array-delete' = '1256,613'; 'array-init' = '1356,616'; 'array-search' = '1456,613'
    'array-sort' = '129,686'; 'array-reverse' = '235,691'; 'array-sum' = '346,690'; 'merge-errors' = '449,693'
    'dialog' = '556,686'; 'build-path' = '662,686'; 'to-double' = '772,697'; 'to-int32' = '880,697'
}

function Add-Piece($target, $name, $x, $y, $diag) {
    if (-not $pieces.ContainsKey($name)) { throw "unknown piece: $name. Available: $(($pieces.Keys | Sort-Object) -join ' ')" }
    $source = Join-Path $viDir 'viscripter_Templates.vi'
    $hit = @(Get-Objects $source | Where-Object { $f = $_.Split("`t"); "$($f[2]),$($f[3])" -eq $pieces[$name] -and $f[1] -notmatch '(Terminal|Diagram|Tunnel)$' })
    if ($hit.Count -ne 1) { throw "viscripter_Templates.vi changed: $($hit.Count) objects at $($pieces[$name])" }
    Put-Object $source $hit[0].Split("`t")[0] $target $diag $x $y $true
}

function Add-Comment($target, $text, $x, $y, $diag) {
    $made = Add-Piece $target 'label' $x $y $diag
    if ("$made" -notmatch '#(\d+)') { throw 'the comment was not created' }
    $uid = $matches[1]
    $idx = Resolve-Object $target "#$uid"
    [void](Server 'Comment' $target "$idx 0 0" @{ Text = [string]$text })
    "#$uid"
}

function Set-Constant($target, $idx, $text) {
    $kind = Get-Kind @(Get-Objects $target) $idx
    if ($kind -notlike '*Constant') { throw "object $idx is a $kind, not a constant" }
    if ($kind -like '*String*') { $v = [string]$text }
    elseif ($kind -like '*Boolean*') { $v = [bool]::Parse($text) }
    elseif ($kind -like '*Numeric*') { $v = [double]::Parse($text, [Globalization.CultureInfo]::InvariantCulture) }
    else { throw "unsupported constant type: $kind" }
    [void](Server 'Value' $target "$idx 0 0" @{ Value = $v })
    'ok'
}

function Rename-Control($target, $idx, $name) {
    $kind = Get-Kind @(Get-Objects $target) $idx
    if ($kind -ne 'ControlTerminal') { throw "object $idx is a $kind; only controls and indicators can be renamed" }
    [void](Server 'Rename' $target "$idx 0 0" @{ 'Label.Text' = [string]$name })
    if (-not (@(Get-Terms $target) | Where-Object { $_.Split("`t")[6] -ceq $name })) { throw 'the label did not change' }
    'ok'
}

# "#UID" stays valid while indices change; anything else is returned untouched.
function Resolve-Object($target, $spec) {
    if ($spec -notmatch '^#(\d+)$') { return $spec }
    $uid = $matches[1]
    $row = @(Get-Objects $target | Where-Object { $_.Split("`t")[4] -eq $uid })
    if ($row.Count -ne 1) { throw "no object with id #$uid" }
    return $row[0].Split("`t")[0]
}

# A terminal is given as its index, #UID, its name, or name@X,Y (the closest match; the name may be empty).
function Find-Terminal($t, $spec, $way, $free) {
    if ($spec -match '^#(\d+)$') {
        $uid = $matches[1]
        $row = @($t | Where-Object { $_.Split("`t")[7] -eq $uid })
        if ($row.Count -ne 1) { throw "no terminal with id #$uid" }
        return [int]$row[0].Split("`t")[0]
    }
    if ($spec -match '^\d+$') { Assert-Index $t $spec 'terminal'; return [int]$spec }
    $name = $spec; $at = $null
    if ($spec -match '^(.*)@(-?\d+),(-?\d+)$') { $name = $matches[1]; $at = @([int]$matches[2], [int]$matches[3]) }
    $found = @($t | Where-Object { $f = $_.Split("`t"); $f[6] -ceq $name -and $f[4] -eq $way -and (-not $free -or $f[5] -eq '-') })
    $kind = if ($free) { "free $way" } else { $way }
    if ($found.Count -eq 0) { throw "no $kind terminal named '$name'" }
    if ($at) {
        $found = @($found | Sort-Object { $f = $_.Split("`t"); [math]::Pow([int]$f[2] - $at[0], 2) + [math]::Pow([int]$f[3] - $at[1], 2) })
    } elseif ($found.Count -gt 1) {
        $list = ($found | ForEach-Object { $f = $_.Split("`t"); "$($f[0]) at $($f[2]),$($f[3])" }) -join '; '
        throw "'$name' is ambiguous ($list): use an index or $name@LEFT,TOP"
    }
    return [int]$found[0].Split("`t")[0]
}

function Set-PaneTerminal($target, $idx, $slot) {
    $kind = Get-Kind @(Get-Objects $target) $idx
    if ($kind -ne 'ControlTerminal') { throw "object $idx is a $kind; only controls and indicators go on the connector pane" }
    if ($slot -notmatch '^\d+$') { throw 'the connector pane terminal must be a number' }
    [void](Server 'Connect' $target "$idx 0 0" @{ 'Terminal Index' = [uint32]$slot })
    'ok'
}

function Connect-Terminals($target, $src, $sink) {
    $t = @(Get-Terms $target)
    $src = Find-Terminal $t $src 'out' $false
    $sink = Find-Terminal $t $sink 'in' $true
    $a = $t[[int]$src].Split("`t"); $b = $t[[int]$sink].Split("`t")
    if ($a[4] -ne 'out') { throw "terminal $src is not an output" }
    if ($b[4] -ne 'in') { throw "terminal $sink is not an input" }
    if ($b[5] -ne '-') { throw "input $sink already has wire $($b[5])" }
    # A tunnel adds terminals and shifts the indices: find both ends again by position and name.
    $id = { $f = $_.Split("`t"); "$($f[2]),$($f[3]),$($f[4]),$($f[6])" }
    $ends = @($a, $b | ForEach-Object { "$($_[2]),$($_[3]),$($_[4]),$($_[6])" })
    [void](Server 'Wire' $target "$src $sink 0")
    $t = @(Get-Terms $target)
    $a = @($t | Where-Object { (& $id) -ceq $ends[0] })[0].Split("`t")
    $b = @($t | Where-Object { (& $id) -ceq $ends[1] })[0].Split("`t")
    if ($a[5] -eq '-' -or $b[5] -eq '-') { throw 'no wire was created (incompatible types?)' }
    'ok'
}

function New-Terminal($kind, $target, $idx) {
    $map = @{ control = 'CreateControl'; constant = 'CreateConstant'; indicator = 'CreateIndicator' }
    if (-not $map.ContainsKey($kind)) { throw 'kind must be control, constant or indicator' }
    # Indicators read outputs; controls and constants feed unwired inputs.
    $way = if ($kind -eq 'indicator') { 'out' } else { 'in' }
    $idx = Find-Terminal @(Get-Terms $target) $idx $way ($way -eq 'in')
    $before = @(Get-Objects $target)
    [void](Server $map[$kind] $target "$idx 0 0")
    $after = @(Get-Objects $target)
    if ($after.Count -le $before.Count) { throw 'nothing was created' }
    Get-NewId $before $after '(ControlTerminal|Constant)$'
}

# Converts parsed JSON to the types LabVIEW returned for the control.
function ConvertTo-Like($old, $new) {
    $inv = [Globalization.CultureInfo]::InvariantCulture
    if ($old -is [array]) {
        if ($old.Rank -ne 1) { throw 'multidimensional arrays are not supported' }
        $items = @($new)
        $like = for ($i = 0; $i -lt $items.Count; $i++) {
            $model = if ($old.Length -eq 0) { $items[$i] } else { $old[[math]::Min($i, $old.Length - 1)] }
            , (ConvertTo-Like $model $items[$i])
        }
        return , ([object[]]@($like))
    }
    if ($old -is [string]) { return [string]$new }
    if ($old -is [bool]) { return [bool]::Parse([string]$new) }
    if ($new -is [string]) { $new = [double]::Parse($new, $inv) }
    return [Convert]::ChangeType($new, $old.GetType(), $inv)
}

function Set-Control($target, $name, $text) {
    $vi = Vi $target
    $old = Call $vi 'GetControlValue' @([string]$name)
    if ($old -is [array]) {
        if ($text -notmatch '^\s*\[') { throw 'arrays and clusters are set with a JSON list, e.g. [1,2,3]' }
        $parsed = ConvertFrom-Json $text
        $new = ConvertTo-Like $old @($parsed)
    } else {
        $new = ConvertTo-Like $old ([string]$text)
    }
    [void](Call $vi 'SetControlValue' @([string]$name, $new))
    'ok'
}

function Format-Value($v) {
    if ($v -is [array]) { return (ConvertTo-Json -InputObject $v -Compress -Depth 8) }
    return [Convert]::ToString($v, [Globalization.CultureInfo]::InvariantCulture)
}

# Fresh folder under <Dir>\out for the files exported from one VI.
function New-OutFolder($target) {
    $md5 = [Security.Cryptography.MD5]::Create()
    $hash = [BitConverter]::ToString($md5.ComputeHash([Text.Encoding]::UTF8.GetBytes($target.ToLower())))
    $key = [IO.Path]::GetFileNameWithoutExtension($target) + '_' + $hash.Replace('-', '').Substring(0, 8)
    $folder = Join-Path (Join-Path $Dir 'out') $key
    if (Test-Path -LiteralPath $folder) { Remove-Item -Recurse -Force -LiteralPath $folder }
    [void](New-Item -ItemType Directory -Path $folder)
    return $key, $folder
}

# '@out/...' lines are turned into local paths by the client.
function Export-Image($target, $what) {
    $letters = @{ diagram = 'd'; panel = 'p' }
    if (-not $letters.ContainsKey($what)) { throw 'choose diagram or panel' }
    $vi = Vi $target
    $key, $folder = New-OutFolder $target
    [void](Call $vi 'PrintVIToHTML' @([string](Join-Path $folder 'vi.html'), $false, [int]5, [int]0, [int]24, [string]$folder))
    # Case and sequence structures add one image per hidden frame: vid1.png, vid2.png...
    $files = @(Get-ChildItem -LiteralPath $folder | Where-Object { $_.Name -match "^vi$($letters[$what])\d*[a-z]?\.png$" } | Sort-Object Name)
    if ($files.Count -eq 0) { throw 'LabVIEW exported no image' }
    foreach ($f in $files) { "@out/$key/$($f.Name)" }
}

function Get-Description($target) {
    $vi = Vi $target
    $key, $folder = New-OutFolder $target
    $file = Join-Path $folder 'vi.txt'
    [void](Call $vi 'PrintVIToText' @([string]$file, $false, [int]5))
    $text = [IO.File]::ReadAllText($file, [Text.Encoding]::Default)
    $about = "$(Prop $vi 'Description')" -replace '\s+', ' '
    if ($about.Trim()) { "description`t$($about.Trim())" }
    foreach ($m in [regex]::Matches($text, '(?m)^(Control|Indicator) #([\d.]+):(.*?)\r?$\s*^Data Type: (.*?)\r?$')) {
        "$($m.Groups[1].Value.ToLower())`t$($m.Groups[2].Value)`t$($m.Groups[3].Value)`t$($m.Groups[4].Value)"
    }
    $subs = [regex]::Match($text, '(?s)List of SubVIs and Express VIs with Configuration\s+Information:\r?\n(.*?)(\r?\n\r?\nVI Revision History|$)')
    if ($subs.Success) {
        # Entries alternate: name, then full path.
        $entries = @($subs.Groups[1].Value -split '\r?\n---\r?\n?' | Where-Object { $_.Trim() })
        for ($i = 0; $i -lt $entries.Count; $i += 2) { $n = $entries[$i].Trim(); if ($n -notlike '*.ctl') { "subvi`t$n" } }
    }
}

# Why a VI is broken, as far as the diagram shows it: loose wires and unwired inputs.
function Test-Diagram($target) {
    "state`t$(@('broken', 'ok', 'running (top level)', 'running')[[int](Prop (Vi $target) 'ExecState')])"
    $terms = @(Get-Terms $target)
    $wires = @{}
    foreach ($line in $terms) {
        $f = $line.Split("`t")
        if ($f[5] -eq '-') { continue }
        $id = $f[5].Substring(1)
        if (-not $wires.ContainsKey($id)) { $wires[$id] = @{ out = 0; in = 0 } }
        $wires[$id][$f[4]]++
    }
    $bad = @($wires.Keys | Where-Object { $wires[$_]['out'] -ne 1 -or $wires[$_]['in'] -eq 0 })
    $bad += @(Get-Objects $target | ForEach-Object { $f = $_.Split("`t"); if ($f[1] -eq 'Wire' -and -not $wires.ContainsKey($f[4])) { $f[4] } })
    if ($bad.Count) { "bad wires`t$(($bad | ForEach-Object { "#$_" }) -join ' ')" }
    # LabVIEW lists some structure terminals twice.
    $open = @($terms | ForEach-Object {
        $f = $_.Split("`t")
        if ($f[4] -eq 'in' -and $f[5] -eq '-') { "#$($f[7]) $($f[6])".Trim() }
    } | Select-Object -Unique)
    if ($open.Count) { "unwired inputs`t$($open -join '; ')" }
}

function New-Vi($path) {
    if ($path -notlike '*.vi') { throw 'the new file must end in .vi' }
    if (Test-Path -LiteralPath $path) { throw "file already exists: $path" }
    $folder = Split-Path -Parent $path
    if ($folder -and -not (Test-Path -LiteralPath $folder)) { [void](New-Item -ItemType Directory -Path $folder) }
    Copy-Item -LiteralPath (Join-Path $viDir 'viscripter_Blank.vi') -Destination $path
    'ok'
}

function Test-Setup {
    $app = App
    "LabVIEW $(Prop $app 'Version')"
    $bad = 0
    foreach ($f in Get-ChildItem -LiteralPath $viDir -Filter 'viscripter_*.vi') {
        if ($f.Name -match 'Templates|Blank') { continue }
        try { $state = Prop (Vi $f.FullName) 'ExecState' } catch { $state = 0 }
        if ($state -eq 0) { "broken: $($f.Name)"; $bad++ }
    }
    if ($bad) { throw "$bad scripting VIs do not load or are broken" }
    'ok'
}

function Update-View($a) {
    switch ($a[0]) {
        'new'    { Show-Diagram $a[1] $null }
        'create' { Show-Diagram $a[2] $null }
        'add'    { Show-Diagram $a[1] @($a[3], $a[4]) }
        'comment' { Show-Diagram $a[1] @($a[3], $a[4]) }
        'subvi'  { Show-Diagram $a[1] @($a[3], $a[4]) }
        'copy'   { Show-Diagram $a[3] @($a[4], $a[5]) }
        'into'   { Show-Diagram $a[1] @($a[4], $a[5]) }
        'move'   { Show-Diagram $a[1] @($a[3], $a[4]) }
        { $_ -in 'delete', 'wire', 'value', 'rename', 'cleanup' } { Show-Diagram $a[1] $null }
    }
}

function Invoke-Op($a) {
    if ($a[0] -in 'move', 'delete', 'into', 'value', 'rename', 'copy', 'connect') { $a[2] = Resolve-Object $a[1] $a[2] }
    switch ($a[0]) {
        'new'     { New-Vi $a[1] }
        'objects' { Show-Objects $a[1] $a[2] }
        'terms'   { Show-Terms $a[1] $a[2] }
        'move'    { Move-Object $a[1] $a[2] $a[3] $a[4] }
        'delete'  { Remove-Object $a[1] $a[2] }
        'cleanup' { [void](Server 'Cleanup' $a[1] '0 0 0'); 'ok' }
        'wire'    { Connect-Terminals $a[1] $a[2] $a[3] }
        'connect' { Set-PaneTerminal $a[1] $a[2] $a[3] }
        'create'  { New-Terminal $a[1] $a[2] $a[3] }
        'subvi'   { Add-SubVi $a[1] $a[2] $a[3] $a[4] }
        'add'     { $d = 0; if ($a.Count -gt 5) { $d = $a[5] }; Add-Piece $a[1] $a[2] $a[3] $a[4] $d }
        'copy'    { $d = 0; if ($a.Count -gt 6) { $d = $a[6] }; Put-Object $a[1] $a[2] $a[3] $d $a[4] $a[5] $true }
        'into'    { Put-Object $a[1] $a[2] $a[1] $a[3] $a[4] $a[5] $false }
        'value'   { Set-Constant $a[1] $a[2] $a[3] }
        'comment' { $d = 0; if ($a.Count -gt 5) { $d = $a[5] }; Add-Comment $a[1] $a[2] $a[3] $a[4] $d }
        'rename'  { Rename-Control $a[1] $a[2] $a[3] }
        'open'    { [void](Call (Vi $a[1]) 'OpenFrontPanel' @($true, 1)); 'ok' }
        'close'   {
            try { [void](Call (Vi $a[1]) 'CloseFrontPanel' @()) } catch { }
            # A VI with unsaved changes stays loaded: keep its reference so quit can see it.
            if (-not (Test-Unsaved $a[1])) { $refs.Remove($a[1]) }
            'ok'
        }
        'save'    { [void](Call (Vi $a[1]) 'SaveInstrument' @()); 'ok' }
        'state'   { @('broken', 'ok', 'running (top level)', 'running')[[int](Prop (Vi $a[1]) 'ExecState')] }
        'set'     { Set-Control $a[1] $a[2] $a[3] }
        'get'     { Format-Value (Call (Vi $a[1]) 'GetControlValue' @([string]$a[2])) }
        'run'     { $t = 30; if ($a.Count -gt 2) { $t = [int]$a[2] }; RunVi (Vi $a[1]) $t; 'ok' }
        'image'    { $w = 'diagram'; if ($a.Count -gt 2) { $w = $a[2] }; Export-Image $a[1] $w }
        'describe' { Get-Description $a[1] }
        'check'    { Test-Diagram $a[1] }
        'document' { [Microsoft.VisualBasic.Interaction]::CallByName((Vi $a[1]), 'Description', [Microsoft.VisualBasic.CallType]::Let, [object[]]@([string]$a[2])); 'ok' }
        'revert'   { [void](Call (Vi $a[1]) 'Revert' @()); 'ok' }
        'quit'    {
            $why = Close-LabVIEW ($a.Count -gt 1 -and $a[1] -eq 'force')
            if ($why) { throw "$why. Save, revert or close first, or use: quit force" }
            'ok'
        }
        'show'    { Set-Visible $true; if ($a.Count -gt 1) { Show-Diagram $a[1] $null } }
        'hide'    { Set-Visible $false }
        'doctor'  { Test-Setup }
        default   { throw "unknown command: $($a[0])" }
    }
}

[void](New-Item -ItemType Directory -Force -Path $rpc)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$request = Join-Path $rpc 'req.txt'
$last = Get-Date
$checked = $false
while ($true) {
    if (-not (Test-Path -LiteralPath $request)) {
        if (-not $checked -and $lv -and ((Get-Date) - $last).TotalSeconds -ge $IdleSeconds) {
            try { [void](Close-LabVIEW $false) } catch { }
            $checked = $true
        }
        Start-Sleep -Milliseconds 100
        continue
    }
    try {
        $lines = @([IO.File]::ReadAllLines($request, $utf8))
        Remove-Item -LiteralPath $request
    } catch { Start-Sleep -Milliseconds 100; continue }
    $id = $lines[0]; $out = New-Object System.Collections.ArrayList; $status = 'ok'
    if ($id -eq 'quit') { if ($lv) { try { [void](Close-LabVIEW $false) } catch { } }; break }
    $batch = $lines.Count -gt 2
    foreach ($line in ($lines | Select-Object -Skip 1)) {
        try {
            $words = $line.Split("`t")
            foreach ($r in @(Invoke-Op $words)) {
                if ($null -eq $r -or ($batch -and "$r" -ceq 'ok' -and $words[0] -notin 'state', 'get')) { continue }
                [void]$out.Add([string]$r)
            }
            Update-View $words
        }
        catch {
            $m = $_.Exception; while ($m.InnerException) { $m = $m.InnerException }
            [void]$out.Add("ERROR [$($line -replace "`t", ' ')]: $($m.Message)"); $status = 'fail'; break
        }
    }
    if ($out.Count -eq 0) { [void]$out.Add('ok') }
    [void]$out.Add("END $status $id")
    [IO.File]::WriteAllLines((Join-Path $rpc 'res.tmp'), [string[]]$out.ToArray(), $utf8)
    Move-Item -Force -LiteralPath (Join-Path $rpc 'res.tmp') -Destination (Join-Path $rpc 'res.txt')
    $last = Get-Date
    $checked = $false
}
