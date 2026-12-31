# Jarvis's eyes and hands on the screen, for screen.py. Reads one command per line, answers in JSON.
#   list <jarvis pid>     clickable things in the window you are using (name, kind, rectangle), in screen pixels
#   click <x> <y> <kind> <jarvis pid>  moves the pointer there and clicks (kind: click, dclick, rclick)
#   cursor                where the pointer is now
#   shot <png path>       a screenshot of the whole screen, in screen pixels
#   type <base64 text> <jarvis pid> [soft]   types the text where the keyboard focus is (never into a password box), stops if
#                         another window comes to the front, and reads the box back. soft: new lines are Shift+Enter, not Enter
#   key <name> <jarvis pid>           one key or shortcut from the fixed list in keys.txt
#   at <x> <y>            what is at that spot (name, kind, password box?), without touching it
#   focused               what has the keyboard focus (name, kind)
#   drag <x1> <y1> <x2> <y2> <jarvis pid>   drags from one spot to another
#   place <spot> <app>    moves or sizes a window: left right top bottom topleft topright bottomleft bottomright center
#                         bigger smaller restore next (the other monitor) monitor1 monitor2 ...
#   scroll <x> <y> <notches>          scrolls at that spot (positive = down)
#   window <min|max|close> <app>   minimises, maximises or closes that app's window (never the Claude app)
#   front                 the app and title of the window in front (quick)
#   focus <app or title words>        brings that app's open window to the front (never the Claude app)
#   dictate <base64 text>  types your own spoken words into the Claude app's message box, and never sends them.
#                         No text: only says whether it could.
# It never looks into, clicks, types or presses keys in the Claude app: approvals there stay with you. The one exception
# is dictate, which you asked for (30 December 2026): letters only, no Enter, only with the cursor in the message box and
# no approval showing. Only quick.py uses it, for "type in Claude ..."; Claude's own tools (jarvis_mcp.py) can't.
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
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, IntPtr p);
  [DllImport("user32.dll")] static extern IntPtr GetKeyboardLayout(uint thread);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern short VkKeyScanEx(char c, IntPtr layout);
  [DllImport("user32.dll")] static extern uint MapVirtualKeyEx(uint code, uint how, IntPtr layout);
  [DllImport("user32.dll")] static extern short GetKeyState(int vk);
  static void Send(ushort vk, ushort scan, uint flags) {
    var i = new IN[1]; i[0].type = 1; i[0].u.k = new KI { vk = vk, scan = scan, flags = flags };
    SendInput(1, i, Marshal.SizeOf(typeof(IN)));
  }
  // Types like a real keyboard. Letters used to go as "Unicode packets"; some apps read those late and take the next
  // letter instead ("send" became "eend"), so only characters this keyboard doesn't have still go that way, slowly.
  // Stops the moment another window comes to the front. Returns how many characters were typed.
  public static int Text(string s, bool soft) {
    IntPtr front = GetForegroundWindow(), lay = GetKeyboardLayout(GetWindowThreadProcessId(front, IntPtr.Zero));
    bool caps = (GetKeyState(0x14) & 1) != 0; int n = 0;
    s = s.Replace("\r\n", "\n").Replace('\r', '\n');
    foreach (char c in s) {
      if (GetForegroundWindow() != front) return n;
      n++;
      if (c == '\n') { if (soft) Down(0x10); Key(0x0D); if (soft) Up(0x10); System.Threading.Thread.Sleep(8); continue; }
      short k = VkKeyScanEx(c, lay); ushort vk = (ushort)(k & 0xFF); int mods = (k >> 8) & 0xFF;
      bool real = k != -1 && mods <= 1 && c < 128 && "^~`".IndexOf(c) < 0 && (MapVirtualKeyEx(vk, 2, lay) & 0x80000000) == 0;
      if (real) {
        bool shift = (mods == 1) != (caps && char.IsLetter(c)); ushort scan = (ushort)MapVirtualKeyEx(vk, 0, lay);
        if (shift) Down(0x10);
        Send(vk, scan, 0); Send(vk, scan, 2);
        if (shift) Up(0x10);
        System.Threading.Thread.Sleep(4);
      } else { Send(0, c, 4); System.Threading.Thread.Sleep(12); Send(0, c, 4 | 2); System.Threading.Thread.Sleep(12); }
    }
    return n;
  }
  static uint Ext(ushort vk) { return (vk >= 0x21 && vk <= 0x28) || vk == 0x2C || vk == 0x2E || vk == 0x5B ? 1u : 0u; }   // the arrow block, not the number pad
  public static void Key(ushort vk) { Down(vk); Up(vk); }
  public static void Down(ushort vk) { Send(vk, 0, Ext(vk)); }
  public static void Up(ushort vk) { Send(vk, 0, 2 | Ext(vk)); }
  public static void Wheel(int notches) {
    var i = new IN[1]; i[0].type = 0; i[0].u.m = new MI { data = (uint)(-120 * notches), flags = 0x0800 };
    SendInput(1, i, Marshal.SizeOf(typeof(IN)));
  }
}
'@
# The only keys and shortcuts Jarvis may press are the ones in keys.txt. Left out on purpose: Alt+F4, Ctrl+Q and
# Ctrl+Shift+W (quit), Shift+Delete and Ctrl+D (delete files), Win+R and Win+X (run commands), Win+L (lock).
$allowed = @{}; foreach ($k in ((Get-Content (Join-Path $PSScriptRoot 'keys.txt')) -split '\s+')) { if ($k) { $allowed[$k] = $true } }
$vk = @{ enter = 0x0D; tab = 0x09; escape = 0x1B; backspace = 0x08; delete = 0x2E; space = 0x20; up = 0x26; down = 0x28
  left = 0x25; right = 0x27; home = 0x24; end = 0x23; pageup = 0x21; pagedown = 0x22; printscreen = 0x2C
  plus = 0xBB; minus = 0xBD; comma = 0xBC; slash = 0xBF; ctrl = 0x11; shift = 0x10; alt = 0x12; win = 0x5B }
foreach ($i in 1..12) { $vk["f$i"] = 0x6F + $i }
foreach ($c in [char[]]'abcdefghijklmnopqrstuvwxyz0123456789') { $vk["$c"] = [int][char]"$c".ToUpper() }

function Send-Key($name) {
  $codes = @($name -split '\+' | ForEach-Object { [uint16]$vk[$_] })
  foreach ($v in $codes) { [K]::Down($v) }
  [array]::Reverse($codes); foreach ($v in $codes) { [K]::Up($v) }
}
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

function Get-FocusEl {
  # What has the keyboard focus. Windows sometimes answers "the desktop" here; then the window in front is searched for it.
  $h = [S.W]::GetForegroundWindow(); $id = (Get-ProcInfo $h).id
  try { $e = $AE::FocusedElement; if ($e.Current.ProcessId -eq $id -and $e.Current.ControlType.Id -ne $CT::Window.Id) { return $e } } catch {}
  try { return $AE::FromHandle($h).FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition $AE::HasKeyboardFocusProperty, $true)) } catch {}
  $null
}

function Test-Keyboard($skip) {
  # Where key presses would land now: never the Claude app, never Jarvis itself, never a password box.
  $info = Get-ProcInfo ([S.W]::GetForegroundWindow())
  if (Test-Claude $info) { return 'claude' }
  if ($info.id -eq $skip) { return 'jarvis' }
  try { if ((Get-FocusEl).Current.IsPassword) { return 'password' } } catch {}
  $null
}

function Test-ClaudeBox {
  # $null when the cursor is in Claude's message box; else why not. Any doubt counts as no.
  try {
    if (-not (Test-Claude (Get-ProcInfo ([S.W]::GetForegroundWindow())))) { return 'not in front' }
    $script:box = Get-FocusEl; $c = $script:box.Current
    if ($c.ControlType.Id -ne $CT::Edit.Id -or $c.IsPassword -or $c.ClassName -notmatch 'ProseMirror' -or
        $c.Name -notmatch 'prompt|message|reply|write' -or -not (Test-Claude @{ name = (Get-Process -Id $c.ProcessId).ProcessName; path = '' })) { return 'not in the box' }
    $null
  } catch { 'not in the box' }
}

function Test-ClaudeApproval {
  # True when Claude is asking you to allow something (or when that can't be told).
  try {
    $b = New-Object System.Windows.Automation.PropertyCondition $AE::ControlTypeProperty, $CT::Button
    $yes = $false; $no = $false
    foreach ($e in $AE::FromHandle([S.W]::GetForegroundWindow()).FindAll([System.Windows.Automation.TreeScope]::Descendants, $b)) {
      $n = "$($e.Current.Name)".Trim()
      if ($n.Length -ge 60 -or $n -eq 'Approve apps from phone' -or $n -like 'Accept edits*') { continue }
      if ($n -match '^(Allow|Deny)\b') { return $true }
      if ($n -match '^(Approve|Accept|Yes)\b') { $yes = $true }
      if ($n -match '^(Reject|Decline|No)\b') { $no = $true }
    }
    $yes -and $no
  } catch { $true }
}

function Send-Dictation($s) {
  $why = Test-ClaudeBox
  if (-not $why -and (Test-ClaudeApproval)) { $why = 'approval' }
  if ($why) { return @{ ok = $false; refused = $why } }
  $s = ($s -replace '[\x00-\x1f\x7f\u0085\u2028\u2029]+', ' ').Trim() -replace '^[/!#@\s]+', ''     # never Enter or Tab, never a command
  if (-not $s) { return @{ ok = $true; typed = 0 } }
  try {                                       # after words already in the box, start with a space
    $p = $null
    if ($script:box.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p) -and "$($p.Current.Value)" -match '\S$') { $s = " $s" }
  } catch {}
  $n = 0
  foreach ($w in [regex]::Matches($s, '\s*\S+')) {      # word by word: an approval popping up takes the cursor, and that stops it
    $here = $false; try { $here = $script:box.Current.HasKeyboardFocus -and (Test-Claude (Get-ProcInfo ([S.W]::GetForegroundWindow()))) } catch {}
    if (-not $here) { return @{ ok = $false; refused = 'interrupted'; typed = $n } }
    $n += [K]::Text($w.Value, $false)
  }
  @{ ok = ($n -eq $s.Length); typed = $n; refused = $(if ($n -ne $s.Length) { 'interrupted' }) }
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

Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class M {
  [StructLayout(LayoutKind.Sequential)] public struct R { public int L, T, Rt, B; }
  [StructLayout(LayoutKind.Sequential)] struct MI { public int size; public R mon, work; public uint flags; }
  delegate bool P(IntPtr m, IntPtr dc, IntPtr r, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc, IntPtr clip, P f, IntPtr l);
  [DllImport("user32.dll")] static extern bool GetMonitorInfo(IntPtr m, ref MI i);
  [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr h, uint f);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out R r);
  [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int w, int hh, uint f);
  [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h, int a, out R r, int size);
  static R Work(IntPtr m) { var i = new MI(); i.size = Marshal.SizeOf(typeof(MI)); GetMonitorInfo(m, ref i); return i.work; }
  static List<IntPtr> All() {      // left to right
    var a = new List<IntPtr>(); P f = (m, d, r, l) => { a.Add(m); return true; };
    EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, f, IntPtr.Zero); GC.KeepAlive(f);
    a.Sort((x, y) => { R p = Work(x), q = Work(y); return p.L != q.L ? p.L.CompareTo(q.L) : p.T.CompareTo(q.T); });
    return a;
  }
  public static string Place(IntPtr h, string spot) {     // "" when done, else why not
    var mons = All(); IntPtr cur = MonitorFromWindow(h, 2), to = cur; bool max = IsZoomed(h);
    if (spot == "restore") { ShowWindow(h, 9); return ""; }
    bool move = spot == "next" || spot.StartsWith("monitor");
    if (move) {
      if (mons.Count < 2) return "only one monitor is connected";
      int n = spot == "next" ? (mons.IndexOf(cur) + 1) % mons.Count : int.Parse(spot.Substring(7)) - 1;
      if (n < 0 || n >= mons.Count) return "there are only " + mons.Count + " monitors";
      to = mons[n];
    }
    if (IsIconic(h) || max) ShowWindow(h, 9);
    R w = Work(to), old = Work(cur), o, v; GetWindowRect(h, out o);
    if (DwmGetWindowAttribute(h, 9, out v, Marshal.SizeOf(typeof(R))) != 0) v = o;   // the visible edge, without the shadow
    int W = w.Rt - w.L, H = w.B - w.T, x = w.L, y = w.T, cw = v.Rt - v.L, ch = v.B - v.T;
    if (move) {
      double fx = (double)W / (old.Rt - old.L), fy = (double)H / (old.B - old.T);
      x = w.L + (int)((v.L - old.L) * fx); y = w.T + (int)((v.T - old.T) * fy); cw = (int)(cw * fx); ch = (int)(ch * fy);
    } else if (spot == "center") { x = w.L + (W - Math.Min(cw, W)) / 2; y = w.T + (H - Math.Min(ch, H)) / 2; }
    else if (spot == "bigger" || spot == "smaller") {
      double k = spot == "bigger" ? 1.25 : 0.8; int nw = Math.Max(320, (int)(cw * k)), nh = Math.Max(240, (int)(ch * k));
      x = v.L + (cw - nw) / 2; y = v.T + (ch - nh) / 2; cw = nw; ch = nh;
    } else {
      cw = W; ch = H;
      if (spot.Contains("left") || spot.Contains("right")) cw = W / 2;
      if (spot.Contains("top") || spot.Contains("bottom")) ch = H / 2;
      if (spot.Contains("right")) x = w.L + W - cw;
      if (spot.Contains("bottom")) y = w.T + H - ch;
    }
    cw = Math.Min(cw, W); ch = Math.Min(ch, H);
    x = Math.Max(w.L, Math.Min(x, w.Rt - cw)); y = Math.Max(w.T, Math.Min(y, w.B - ch));
    int l = v.L - o.L, t = v.T - o.T, r = o.Rt - v.Rt, b = o.B - v.B;
    if (!SetWindowPos(h, IntPtr.Zero, x - l, y - t, cw + l + r, ch + t + b, 0x0014)) return "Windows didn't let me move that window";
    if (max && move) ShowWindow(h, 3);
    return "";
  }
}
'@

function Set-Place($spot, $want) {
  if ($spot -notmatch '^(left|right|top|bottom|topleft|topright|bottomleft|bottomright|center|bigger|smaller|restore|next|monitor[1-9])$') { return @{ ok = $false; error = 'unknown spot' } }
  if ($want -in @('this', 'it', '')) { $f = [S.W]::GetForegroundWindow(); $h = if (Test-Claude (Get-ProcInfo $f)) { $null } else { $f } } else { $h = Find-AppWindow $want }
  if (-not $h) { return @{ ok = $false; found = $false } }
  $why = [M]::Place($h, $spot)
  @{ ok = -not $why; found = $true; window = (Get-Title $h); error = $why }
}

function Get-Spot($x, $y) {
  # What is under that spot, for a click on something without a number. The first name found going outwards counts.
  $pt = New-Object S.W+POINT; $pt.X = $x; $pt.Y = $y
  $info = Get-ProcInfo ([S.W]::GetAncestor([S.W]::WindowFromPoint($pt), 2))
  if (Test-Claude $info) { return @{ ok = $false; claude = $true; error = 'claude' } }
  $r = @{ ok = $true; app = $info.name; n = ''; t = ''; w = 0; h = 0; p = $false }
  try {
    $e = $AE::FromPoint((New-Object System.Windows.Point $x, $y)); $c = $e.Current; $b = $c.BoundingRectangle
    $r.n = "$($c.Name)".Trim(); $r.t = $c.ControlType.ProgrammaticName -replace '^ControlType\.', ''; $r.p = [bool]$c.IsPassword
    if (-not $b.IsEmpty) { $r.w = [int]$b.Width; $r.h = [int]$b.Height }
    $walk = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    for ($i = 0; $i -lt 4; $i++) {       # an icon inside a button: the button's name matters too
      $e = $walk.GetParent($e); if (-not $e) { break }
      if ($e.Current.ControlType.Id -in $CT::Button.Id, $CT::Hyperlink.Id, $CT::MenuItem.Id, $CT::ListItem.Id, $CT::SplitButton.Id) { $r.n = ("$($r.n) $($e.Current.Name)").Trim(); break }
    }
  } catch {}
  if ($r.n.Length -gt 120) { $r.n = $r.n.Substring(0, 120) }
  $r
}

function Get-Focused {
  $r = @{ ok = $true; n = ''; t = '' }
  try { $c = (Get-FocusEl).Current; $r.n = "$($c.Name)"; $r.t = $c.ControlType.ProgrammaticName -replace '^ControlType\.', '' } catch {}
  $r
}

function Invoke-Drag($x1, $y1, $x2, $y2, $skip) {
  foreach ($s in @(@($x1, $y1), @($x2, $y2))) {
    $pt = New-Object S.W+POINT; $pt.X = $s[0]; $pt.Y = $s[1]
    $info = Get-ProcInfo ([S.W]::GetAncestor([S.W]::WindowFromPoint($pt), 2))
    if (Test-Claude $info) { return @{ ok = $false; claude = $true; error = 'claude is there' } }
    if ($info.id -eq $skip) { return @{ ok = $false; orb = $true; error = 'jarvis is over that spot' } }
  }
  [void][S.W]::SetCursorPos($x1, $y1); Start-Sleep -Milliseconds 60
  [S.W]::mouse_event(0x0002, 0, 0, 0, [IntPtr]::Zero)
  try {
    Start-Sleep -Milliseconds 120
    foreach ($i in 1..20) { [void][S.W]::SetCursorPos([int]($x1 + ($x2 - $x1) * $i / 20), [int]($y1 + ($y2 - $y1) * $i / 20)); Start-Sleep -Milliseconds 15 }
    Start-Sleep -Milliseconds 150
  } finally { [S.W]::mouse_event(0x0004, 0, 0, 0, [IntPtr]::Zero) }
  @{ ok = $true }
}

function Send-Text($s, $soft) {
  $n = [K]::Text($s, $soft)
  $r = @{ ok = $true }
  if ($n -lt $s.Replace("`r`n", "`n").Length) { $r.ok = $false; $r.refused = "another window came to the front after $n letters"; return $r }
  Start-Sleep -Milliseconds 120
  try {                                       # read the box back, to notice typing that went wrong
    $e = Get-FocusEl; $p = $null; $got = $null
    if ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $got = $p.Current.Value }
    elseif ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $got = $p.DocumentRange.GetText(50000) }
    if ($got) { $r.seen = ($got -replace '\s', '').Contains(($s -replace '\s', '')) }
  } catch {}
  $r
}

function Set-Focus($want) {
  # Windows only lets the app you last used pull a window forward; a tap of Alt first lifts that lock.
  $best = Find-AppWindow $want
  if (-not $best) { return @{ ok = $false; found = $false } }
  if ([S.W]::IsIconic($best)) { [void][S.W]::ShowWindow($best, 9) }
  # An unused key (0xE8) inside the tap keeps Alt from opening the app's menu, which would swallow the next letter typed.
  [S.W]::keybd_event(0x12, 0, 0, [IntPtr]::Zero); [S.W]::keybd_event(0xE8, 0, 0, [IntPtr]::Zero)
  [S.W]::keybd_event(0xE8, 0, 2, [IntPtr]::Zero); [S.W]::keybd_event(0x12, 0, 2, [IntPtr]::Zero)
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

# Plain UTF-8 both ways: a window title with a dot, dash or accent must not break the answer.
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false; [Console]::InputEncoding = New-Object Text.UTF8Encoding $false
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    $a = $line.Trim() -split '\s+'
    switch ($a[0]) {
      'list'   { $r = Get-List ([int]$a[1]) }
      'click'  { $r = Invoke-Click ([int]$a[1]) ([int]$a[2]) $a[3] ([int]$a[4]) }
      'shot'   { $r = Save-Shot ($line.Trim().Substring(5)) }
      'focus'  { $r = Set-Focus ($line.Trim().Substring(6)) }
      'window' { $r = Set-Window $a[1] (($a | Select-Object -Skip 2) -join ' ') }
      'place'  { $r = Set-Place $a[1] (($a | Select-Object -Skip 2) -join ' ') }
      'at'     { $r = Get-Spot ([int]$a[1]) ([int]$a[2]) }
      'focused' { $r = Get-Focused }
      'drag'   { $r = Invoke-Drag ([int]$a[1]) ([int]$a[2]) ([int]$a[3]) ([int]$a[4]) ([int]$a[5]) }
      'front'  { $h = [S.W]::GetForegroundWindow(); $i = Get-ProcInfo $h; $r = @{ ok = $true; app = $i.name; title = (Get-Title $h); claude = [bool](Test-Claude $i) } }
      'type'   {
        $why = Test-Keyboard ([int]$a[2])
        if ($why) { $r = @{ ok = $false; refused = $why } }
        else { $r = Send-Text ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($a[1]))) ($a[3] -eq 'soft') }
      }
      'dictate' { $r = Send-Dictation $(if ($a.Count -gt 1) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($a[1])) } else { '' }) }
      'key'    {
        $why = Test-Keyboard ([int]$a[2]); $k = $a[1].ToLower(); if ($k -eq 'esc') { $k = 'escape' }
        if ($why -and $why -ne 'password') { $r = @{ ok = $false; refused = $why } }
        elseif ($allowed.ContainsKey($k)) { Send-Key $k; $r = @{ ok = $true } }
        else { $r = @{ ok = $false; refused = 'key not allowed' } }
      }
      'scroll' { [void][S.W]::SetCursorPos([int]$a[1], [int]$a[2]); Start-Sleep -Milliseconds 30; [K]::Wheel([int]$a[3]); $r = @{ ok = $true } }
      'cursor' { $p = New-Object S.W+POINT; [void][S.W]::GetCursorPos([ref]$p); $r = @{ ok = $true; x = $p.X; y = $p.Y } }
      default  { $r = @{ ok = $false; error = 'unknown command' } }
    }
  } catch { $r = @{ ok = $false; error = $_.Exception.Message } }
  [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress -Depth 5)); [Console]::Out.Flush()
}
