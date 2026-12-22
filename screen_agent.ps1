# Jarvis's eyes and hands on the screen, for screen.py. Reads one command per line, answers in JSON.
#   list <jarvis pid>     clickable things in the window you are using (name, kind, rectangle), in screen pixels
#   click <x> <y> <kind> <jarvis pid>  moves the pointer there and clicks (kind: click, dclick, rclick)
#   cursor                where the pointer is now
#   shot <png path>       a screenshot of the whole screen, in screen pixels
#   type <base64 text> <jarvis pid>   types the text where the keyboard focus is (never into a password box)
#   key <name> <jarvis pid>           one key or shortcut from a fixed list (enter, tab, ctrl+l, ...)
#   scroll <x> <y> <notches>          scrolls at that spot (positive = down)
#   window <min|max|close> <app>   minimises, maximises or closes that app's window (never the Claude app)
#   front                 the app and title of the window in front (quick)
#   focus <app or title words>        brings that app's open window to the front (never the Claude app)
# It never looks into, clicks, types or presses keys in the Claude app: approvals there stay with you.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -Namespace S -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint c);
[DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint f);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint f, IntPtr e);
public delegate bool EnumProc(IntPtr h, IntPtr l);
[DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr l);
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
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices;
public static class K {
  [StructLayout(LayoutKind.Sequential)] struct KI { public ushort vk, scan; public uint flags, time; public IntPtr extra; }
  [StructLayout(LayoutKind.Sequential)] struct MI { public int dx, dy; public uint data, flags, time; public IntPtr extra; }
  [StructLayout(LayoutKind.Explicit)] struct U { [FieldOffset(0)] public KI k; [FieldOffset(0)] public MI m; }
  [StructLayout(LayoutKind.Sequential)] struct IN { public uint type; public U u; }
  [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint n, IN[] i, int size);
  static void Send(ushort vk, ushort scan, uint flags) {
    var i = new IN[1]; i[0].type = 1; i[0].u.k = new KI { vk = vk, scan = scan, flags = flags };
    SendInput(1, i, Marshal.SizeOf(typeof(IN)));
  }
  public static void Text(string s) {      // real typing, one character at a time, in any language
    foreach (char c in s) {
      if (c == '\n') { Key(0x0D); continue; }
      Send(0, c, 4); Send(0, c, 4 | 2); System.Threading.Thread.Sleep(4);
    }
  }
  public static void Key(ushort vk) { Send(vk, 0, 0); Send(vk, 0, 2); }
  public static void Down(ushort vk) { Send(vk, 0, 0); }
  public static void Up(ushort vk) { Send(vk, 0, 2); }
  public static void Wheel(int notches) {
    var i = new IN[1]; i[0].type = 0; i[0].u.m = new MI { data = (uint)(-120 * notches), flags = 0x0800 };
    SendInput(1, i, Marshal.SizeOf(typeof(IN)));
  }
}
'@
# The only keys and shortcuts Jarvis may press. Nothing that closes windows (Alt+F4, Ctrl+W) or quits apps.
$keymap = @{ enter = 0x0D; tab = 0x09; escape = 0x1B; esc = 0x1B; backspace = 0x08; delete = 0x2E; space = 0x20
  up = 0x26; down = 0x28; left = 0x25; right = 0x27; home = 0x24; end = 0x23; pageup = 0x21; pagedown = 0x22 }
$combos = @{ 'ctrl+l' = @(0x11, 0x4C); 'ctrl+f' = @(0x11, 0x46); 'ctrl+t' = @(0x11, 0x54); 'ctrl+a' = @(0x11, 0x41)
  'ctrl+c' = @(0x11, 0x43); 'ctrl+v' = @(0x11, 0x56); 'ctrl+z' = @(0x11, 0x5A); 'alt+left' = @(0x12, 0x25); 'alt+right' = @(0x12, 0x27)
  'ctrl+tab' = @(0x11, 0x09); 'ctrl+shift+tab' = @(0x11, 0x10, 0x09); 'shift+enter' = @(0x10, 0x0D); 'f5' = @(0x74)
  # instant voice commands (quick.py): tabs, zoom, redo, top and bottom, windows
  'ctrl+w' = @(0x11, 0x57); 'ctrl+shift+t' = @(0x11, 0x10, 0x54); 'ctrl+plus' = @(0x11, 0xBB); 'ctrl+minus' = @(0x11, 0xBD)
  'ctrl+0' = @(0x11, 0x30); 'ctrl+y' = @(0x11, 0x59); 'ctrl+home' = @(0x11, 0x24); 'ctrl+end' = @(0x11, 0x23)
  'ctrl+s' = @(0x11, 0x53); 'alt+tab' = @(0x12, 0x09); 'win+up' = @(0x5B, 0x26); 'win+down' = @(0x5B, 0x28)
  'win+left' = @(0x5B, 0x25); 'win+right' = @(0x5B, 0x27); 'win+d' = @(0x5B, 0x44); 'win+printscreen' = @(0x5B, 0x2C)
  'f11' = @(0x7A) }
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
foreach ($p in $AE::NameProperty, $AE::ControlTypeProperty, $AE::BoundingRectangleProperty, $AE::IsEnabledProperty, $AE::IsOffscreenProperty, $AE::IsPasswordProperty) { $cache.Add($p) }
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
      $it = @{ n = $n; t = $kind; r = @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height) }
      if ($c.IsPassword) { $it.p = $true }       # a password box: Jarvis never types into it
      [void]$items.Add($it)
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

function Test-Keyboard($skip) {
  # Where key presses would land now: never the Claude app, never Jarvis itself, never a password box.
  $info = Get-ProcInfo ([S.W]::GetForegroundWindow())
  if (Test-Claude $info) { return 'claude' }
  if ($info.id -eq $skip) { return 'jarvis' }
  try { if ($AE::FocusedElement.Current.IsPassword) { return 'password' } } catch {}
  $null
}

function Find-AppWindow($want) {
  # The most recently used top-level window of that app (by process name or title words). Never the Claude app.
  $want = $want.ToLower().Trim(); $best = $null
  $wins = New-Object System.Collections.ArrayList
  [void][S.W]::EnumWindows({ param($h, $l) if ([S.W]::IsWindowVisible($h) -and [S.W]::GetWindowTextLength($h) -gt 0) { [void]$wins.Add($h) }; $true }, [IntPtr]::Zero)
  foreach ($h in $wins) {                    # top of the stack first: the most recently used window wins
    if (([S.W]::GetWindowLong($h, -20) -band 0x80) -ne 0) { continue }    # tool windows
    $info = Get-ProcInfo $h
    if (Test-Claude $info) { continue }
    $title = (Get-Title $h).ToLower()
    if ($info.name.ToLower() -eq $want -or $info.name.ToLower() -like "$want*" -or $title -like "*$want*") { $best = $h; break }
  }
  $best
}

function Set-Window($how, $want) {
  # min: minimise it; max: maximise it; close: ask it to close, like its X button (it can still ask to save work).
  $h = if ($want -in @('this', 'it', '')) { $f = [S.W]::GetForegroundWindow(); if (Test-Claude (Get-ProcInfo $f)) { $null } else { $f } } else { Find-AppWindow $want }
  if (-not $h) { return @{ ok = $false; found = $false } }
  $title = Get-Title $h
  switch ($how) {
    'min'   { [void][S.W]::ShowWindow($h, 6) }
    'max'   { [void][S.W]::ShowWindow($h, 3) }
    'close' { [void][S.W]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }
  }
  @{ ok = $true; found = $true; window = $title }
}

function Set-Focus($want) {
  # Windows only lets the app you last used pull a window forward; a tap of Alt first lifts that lock.
  $best = Find-AppWindow $want
  if (-not $best) { return @{ ok = $false; found = $false } }
  if ([S.W]::IsIconic($best)) { [void][S.W]::ShowWindow($best, 9) }
  [S.W]::keybd_event(0x12, 0, 0, [IntPtr]::Zero); [S.W]::keybd_event(0x12, 0, 2, [IntPtr]::Zero)
  [void][S.W]::BringWindowToTop($best); [void][S.W]::SetForegroundWindow($best)
  Start-Sleep -Milliseconds 300
  $now = [S.W]::GetForegroundWindow()
  @{ ok = ($now -eq $best); found = $true; window = (Get-Title $best) }
}

function Save-Shot($path) {
  $b = $null
  try { $b = $AE::RootElement.Current.BoundingRectangle } catch {}
  if (-not $b -or $b.Width -lt 100) {         # UI Automation busy: the primary screen from Windows Forms instead
    Add-Type -AssemblyName System.Windows.Forms
    $s = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $b = New-Object System.Windows.Rect $s.X, $s.Y, $s.Width, $s.Height
  }
  $bmp = New-Object System.Drawing.Bitmap ([int]$b.Width), ([int]$b.Height)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen([int]$b.X, [int]$b.Y, 0, 0, $bmp.Size)
  $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $bmp.Dispose()
  $t = $null
  try { $t = Get-Target 0 } catch {}         # a busy page can make this fail; the picture itself is what matters
  @{ ok = $true; screen = @([int]$b.X, [int]$b.Y, [int]$b.Width, [int]$b.Height); window = $(if ($t) { Get-Title $t.h } else { '' }); app = $(if ($t) { $t.info.name } else { '' }) }
}

while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $a = $line.Trim() -split '\s+'
    switch ($a[0]) {
      'list'   { $r = Get-List ([int]$a[1]) }
      'click'  { $r = Invoke-Click ([int]$a[1]) ([int]$a[2]) $a[3] ([int]$a[4]) }
      'shot'   { $r = Save-Shot ($line.Trim().Substring(5)) }
      'focus'  { $r = Set-Focus ($line.Trim().Substring(6)) }
      'window' { $r = Set-Window $a[1] (($a | Select-Object -Skip 2) -join ' ') }
      'front'  { $h = [S.W]::GetForegroundWindow(); $i = Get-ProcInfo $h; $r = @{ ok = $true; app = $i.name; title = (Get-Title $h); claude = [bool](Test-Claude $i) } }
      'type'   {
        $why = Test-Keyboard ([int]$a[2])
        if ($why) { $r = @{ ok = $false; refused = $why } }
        else { [K]::Text([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($a[1]))); $r = @{ ok = $true } }
      }
      'key'    {
        $why = Test-Keyboard ([int]$a[2]); $k = $a[1].ToLower()
        if ($why -and $why -ne 'password') { $r = @{ ok = $false; refused = $why } }
        elseif ($keymap.ContainsKey($k)) { [K]::Key([uint16]$keymap[$k]); $r = @{ ok = $true } }
        elseif ($combos.ContainsKey($k)) {
          $c = $combos[$k]; foreach ($v in $c) { [K]::Down([uint16]$v) }; [array]::Reverse($c); foreach ($v in $c) { [K]::Up([uint16]$v) }; [array]::Reverse($c)
          $r = @{ ok = $true }
        } else { $r = @{ ok = $false; refused = 'key not allowed' } }
      }
      'scroll' { [void][S.W]::SetCursorPos([int]$a[1], [int]$a[2]); Start-Sleep -Milliseconds 30; [K]::Wheel([int]$a[3]); $r = @{ ok = $true } }
      'cursor' { $p = New-Object S.W+POINT; [void][S.W]::GetCursorPos([ref]$p); $r = @{ ok = $true; x = $p.X; y = $p.Y } }
      default  { $r = @{ ok = $false; error = 'unknown command' } }
    }
  } catch { $r = @{ ok = $false; error = $_.Exception.Message } }
  [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress -Depth 5)); [Console]::Out.Flush()
}
