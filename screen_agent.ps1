# Jarvis's eyes and hands on the screen, for screen.py. Reads one command per line, answers in JSON.
#   list <jarvis pid>     clickable things in the window you are using (name, kind, rectangle), in screen pixels
#   click <x> <y> <kind> <jarvis pid>  moves the pointer there and clicks (kind: click, dclick, rclick)
#   cursor                where the pointer is now
# It never looks into or clicks on the Claude app: approvals there stay with you.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -Namespace S -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint c);
[DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint f);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr h);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
[DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
[DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
[DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
[DllImport("user32.dll")] public static extern void mouse_event(uint f, int x, int y, int d, IntPtr e);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[StructLayout(LayoutKind.Sequential)] public struct POINT { public int X; public int Y; }
'@
$AE = [System.Windows.Automation.AutomationElement]
$CT = [System.Windows.Automation.ControlType]
$kinds = @{ }
foreach ($k in 'Button','SplitButton','MenuItem','Hyperlink','ListItem','TabItem','CheckBox','RadioButton','TreeItem',
                'ComboBox','Edit','DataItem','MenuBarItem') {
  try { $kinds[$CT::$k.Id] = $k.ToLower() } catch {}
}
# Weak kinds: only when they have a name and are smaller than half the window. Some apps report real buttons
# as plain panes, text or images; screen.py uses these for "click <name>" but gives them no number badge.
$weak = @{ }
foreach ($k in 'Pane','Text','Image','Custom','Group') { try { $weak[$CT::$k.Id] = $k.ToLower() } catch {} }
# Filtering by control type inside UI Automation misses things in some apps (it found no WinForms buttons),
# so every element in the control view is fetched with its properties cached and filtered here.
$cond = [System.Windows.Automation.Automation]::ControlViewCondition
$cache = New-Object System.Windows.Automation.CacheRequest
foreach ($p in $AE::NameProperty, $AE::ControlTypeProperty, $AE::BoundingRectangleProperty, $AE::IsEnabledProperty, $AE::IsOffscreenProperty) { $cache.Add($p) }
$cache.AutomationElementMode = [System.Windows.Automation.AutomationElementMode]::None

function Get-ProcInfo($h) {
  $id = 0; [void][S.W]::GetWindowThreadProcessId($h, [ref]$id)
  $path = ''; $name = ''
  try { $p = Get-Process -Id $id; $name = $p.ProcessName; $path = $p.Path } catch {}
  @{ id = [int]$id; name = $name; path = "$path" }
}
function Test-Claude($info) { $info.path -like '*\WindowsApps\Claude_*' -or $info.name -eq 'claude' }
function Get-Title($h) { $n = [S.W]::GetWindowTextLength($h); $b = New-Object Text.StringBuilder ($n + 1); [void][S.W]::GetWindowText($h, $b, $n + 1); $b.ToString() }

function Get-Target($skip) {
  # The window you are using. Jarvis's own orb and overlays are stepped over (they can briefly take focus).
  $h = [S.W]::GetForegroundWindow()
  for ($i = 0; $i -lt 200 -and $h -ne [IntPtr]::Zero; $i++) {
    $info = Get-ProcInfo $h
    $ex = [S.W]::GetWindowLong($h, -20)
    $usable = [S.W]::IsWindowVisible($h) -and -not [S.W]::IsIconic($h) -and ([S.W]::GetWindowTextLength($h) -gt 0) -and
              -not ($ex -band 0x80) -and $info.id -ne $skip
    if ($usable) { return @{ h = $h; info = $info } }
    $h = [S.W]::GetWindow($h, 2)    # next window down
  }
  $null
}

function Get-List($skip) {
  $t = Get-Target $skip
  if (-not $t) { return @{ ok = $false; error = 'no window' } }
  $root = $AE::RootElement.Current.BoundingRectangle
  $base = @{ ok = $true; window = (Get-Title $t.h); app = $t.info.name; screen = @([int]$root.X, [int]$root.Y, [int]$root.Width, [int]$root.Height) }
  if (Test-Claude $t.info) { $base.ok = $false; $base.claude = $true; $base.error = 'claude'; return $base }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $el = $AE::FromHandle($t.h)
  $wr = $el.Current.BoundingRectangle
  $cache.Push()
  try { $found = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond) } finally { $cache.Pop() }
  $items = New-Object System.Collections.ArrayList
  foreach ($e in $found) {
    try {
      $c = $e.Cached
      $kind = $kinds[$c.ControlType.Id]
      $r = $c.BoundingRectangle
      if (-not $kind -and $weak[$c.ControlType.Id] -and "$($c.Name)".Trim() -and
          $r.Width * $r.Height -lt $wr.Width * $wr.Height / 2) { $kind = $weak[$c.ControlType.Id] }
      if (-not $kind -or -not $c.IsEnabled -or $c.IsOffscreen) { continue }
      if ($r.IsEmpty -or $r.Width -lt 4 -or $r.Height -lt 4) { continue }
      # Only what is really inside the window (tabs scrolled away can still report a rectangle)
      $cx = $r.X + $r.Width / 2; $cy = $r.Y + $r.Height / 2
      if ($cx -lt $wr.Left -or $cx -gt $wr.Right -or $cy -lt $wr.Top -or $cy -gt $wr.Bottom) { continue }
      $n = "$($c.Name)".Trim(); if ($n.Length -gt 80) { $n = $n.Substring(0, 80) }
      [void]$items.Add(@{ n = $n; t = $kind; r = @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height) })
      if ($items.Count -ge 600) { break }
    } catch {}
  }
  $base.items = @($items); $base.ms = [int]$sw.ElapsedMilliseconds; $base.hwnd = [int64]$t.h
  $base
}

function Invoke-Click($x, $y, $kind, $skip) {
  $pt = New-Object S.W+POINT; $pt.X = $x; $pt.Y = $y
  $w = [S.W]::GetAncestor([S.W]::WindowFromPoint($pt), 2)
  $info = Get-ProcInfo $w
  # Checked at the moment of the click: if Claude has popped up over the spot (an approval), nothing is pressed.
  if (Test-Claude $info) { return @{ ok = $false; claude = $true; error = 'claude is under that spot' } }
  if ($info.id -eq $skip) { return @{ ok = $false; orb = $true; error = 'jarvis orb is over that spot' } }
  [void][S.W]::SetCursorPos($x, $y); Start-Sleep -Milliseconds 40
  $down, $up = 0x0002, 0x0004
  if ($kind -eq 'rclick') { $down, $up = 0x0008, 0x0010 }
  $times = 1; if ($kind -eq 'dclick') { $times = 2 }
  for ($i = 0; $i -lt $times; $i++) { [S.W]::mouse_event($down, 0, 0, 0, [IntPtr]::Zero); [S.W]::mouse_event($up, 0, 0, 0, [IntPtr]::Zero); Start-Sleep -Milliseconds 60 }
  @{ ok = $true; app = $info.name }
}

while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $a = $line.Trim() -split '\s+'
    switch ($a[0]) {
      'list'   { $r = Get-List ([int]$a[1]) }
      'click'  { $r = Invoke-Click ([int]$a[1]) ([int]$a[2]) $a[3] ([int]$a[4]) }
      'cursor' { $p = New-Object S.W+POINT; [void][S.W]::GetCursorPos([ref]$p); $r = @{ ok = $true; x = $p.X; y = $p.Y } }
      default  { $r = @{ ok = $false; error = 'unknown command' } }
    }
  } catch { $r = @{ ok = $false; error = $_.Exception.Message } }
  [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress -Depth 5)); [Console]::Out.Flush()
}
