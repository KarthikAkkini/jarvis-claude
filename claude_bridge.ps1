# Controls the Claude desktop app for jarvis.py. Reads one command per line, answers in JSON.
# It only ever presses "Talk to Claude", "End call", the Claude/Code mode switch, "New chat" and, in Code,
# the sidebar link to Jarvis's own session ("Jarvis voice calls"), so calls never land in another session.
# It never presses an approval button.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -Namespace J -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
public delegate bool CB(IntPtr h, IntPtr l);
[DllImport("user32.dll")] public static extern bool EnumWindows(CB f, IntPtr l);
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
'@
$script:hidden = [IntPtr]::Zero      # Claude's window when it is closed to the tray: calls run there unseen
$AE = [System.Windows.Automation.AutomationElement]
$cond = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)

function Get-ClaudeHandle {
  # Claude's window on screen (also minimised) comes first. The process's "main window" can be a hidden spare
  # window, and looking there made status miss live calls and End call press nothing.
  $v = @(Get-ShownWindows); if ($v.Count) { return $v[0] }
  $p = Get-Process claude -ErrorAction SilentlyContinue |
    Where-Object { $_.MainWindowHandle -ne 0 -and $_.Path -like '*\WindowsApps\Claude_*' } | Select-Object -First 1
  if ($p) { return $p.MainWindowHandle }
  if ($script:hidden -ne [IntPtr]::Zero -and [J.W]::IsWindow($script:hidden)) { return $script:hidden }
  foreach ($h in (Get-HiddenWindows)) { if (Get-ClaudeButtons $h | Where-Object { $_.Current.Name -match '^(Talk to Claude|End call)$' }) { $script:hidden = $h; return $h } }
  [IntPtr]::Zero
}
function Get-ShownWindows {
  # Claude's own top-level windows that are shown (normal, maximised or minimised to the taskbar).
  $ids = @(Get-Process claude -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*\WindowsApps\Claude_*' }).Id
  $list = New-Object System.Collections.ArrayList
  [void][J.W]::EnumWindows({ param($h, $l)
    $id = 0; [void][J.W]::GetWindowThreadProcessId($h, [ref]$id)
    if ($ids -contains $id -and [J.W]::IsWindowVisible($h)) {
      $t = New-Object Text.StringBuilder 256; $c = New-Object Text.StringBuilder 64
      [void][J.W]::GetWindowText($h, $t, 256); [void][J.W]::GetClassName($h, $c, 64)
      if ($c.ToString() -eq 'Chrome_WidgetWin_1' -and $t.ToString() -match 'Claude( Code)?$') { [void]$list.Add($h) }
    }
    $true }, [IntPtr]::Zero)
  @($list)
}
function Get-HiddenWindows {
  # Claude's own windows that exist but are hidden (closed to the tray). Chats first, the plain "Claude" ones after.
  $ids = @(Get-Process claude -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*\WindowsApps\Claude_*' }).Id
  $list = New-Object System.Collections.ArrayList
  [void][J.W]::EnumWindows({ param($h, $l)
    $id = 0; [void][J.W]::GetWindowThreadProcessId($h, [ref]$id)
    if ($ids -contains $id -and -not [J.W]::IsWindowVisible($h)) {
      $t = New-Object Text.StringBuilder 256; $c = New-Object Text.StringBuilder 64
      [void][J.W]::GetWindowText($h, $t, 256); [void][J.W]::GetClassName($h, $c, 64)
      if ($c.ToString() -eq 'Chrome_WidgetWin_1' -and $t.ToString() -match 'Claude$') { [void]$list.Add([pscustomobject]@{ h = $h; plain = ($t.ToString() -eq 'Claude') }) }
    }
    $true }, [IntPtr]::Zero)
  @($list | Sort-Object plain | ForEach-Object h)
}
function Start-Hidden($dry) {
  # The buttons can be pressed while the window stays hidden. If they are not there yet, show it for a moment
  # without taking focus, then hide it again.
  foreach ($h in (Get-HiddenWindows)) {
    for ($i = 0; $i -lt 9; $i++) {
      if ($i -eq 1) { [void][J.W]::ShowWindow($h, 4) }
      $btns = Get-ClaudeButtons $h
      $r = $null
      if (Find-End $btns) { $r = @{ ok = $true; already = $true; hidden = $true } }
      else { $t = Find-Named $btns 'Talk to Claude'; if ($t) { if (-not $dry) { Invoke-Button $t }; $r = @{ ok = $true; dry = [bool]$dry; hidden = $true } } }
      if ($r) { if ($i -ge 1) { Start-Sleep -Milliseconds 600; [void][J.W]::ShowWindow($h, 0) }; $script:hidden = $h; return $r }
      Start-Sleep -Milliseconds 400
    }
    [void][J.W]::ShowWindow($h, 0)
  }
  $null
}
function Get-ClaudeButtons($h) {
  @($AE::FromHandle($h).FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond))
}
function Find-Named($buttons, $name) {
  foreach ($b in $buttons) { try { if ($b.Current.Name -eq $name -and $b.Current.IsEnabled) { return $b } } catch {} }
}
$EndNames = 'End call', 'End voice mode', 'Stop voice mode', 'End voice', 'End conversation', 'Exit voice mode'
$EndPattern = '^(End|Stop|Exit|Leave|Hang up|Close)\b.{0,20}\b(call|voice|conversation)'
function Find-End($buttons) {
  foreach ($n in $EndNames) { $b = Find-Named $buttons $n; if ($b) { return $b } }
  # Chat mode may word its end button differently: any short "End/Stop … call/voice" button counts.
  foreach ($b in $buttons) { try { $n = $b.Current.Name; if ($n.Length -le 40 -and $n -match $EndPattern -and $b.Current.IsEnabled) { return $b } } catch {} }
}
function Get-VoiceNames($h) {
  # Every control (any type, any Claude window) whose name sounds like a call control, to learn Chat mode's names.
  $out = @()
  $ids = @(Get-Process claude -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*\WindowsApps\Claude_*' }).Id
  $wins = @($AE::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition) | Where-Object { $ids -contains $_.Current.ProcessId })
  if ($h -ne [IntPtr]::Zero) { $wins = @($AE::FromHandle($h)) + $wins }
  foreach ($w in $wins) {
    foreach ($e in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
      try { $n = $e.Current.Name; if ($n -and $n.Length -le 60 -and $n -match 'voice|call|micro|mute|listen|speak|hang') { $out += "$($e.Current.ControlType.ProgrammaticName -replace 'ControlType\.','')/$n" } } catch {}
    }
  }
  @($out | Select-Object -Unique)
}
function Invoke-Button($b) {
  $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
function Start-Call($dry) {
  $h = Get-ClaudeHandle
  if ($h -ne [IntPtr]::Zero -and -not [J.W]::IsWindowVisible($h)) { $h = [IntPtr]::Zero }
  if ($h -eq [IntPtr]::Zero) { $r = Start-Hidden $dry; if ($r) { return $r } }
  if ($h -eq [IntPtr]::Zero -and -not (Get-HiddenWindows)) {
    $app = Get-StartApps | Where-Object { $_.AppID -like 'Claude_*' } | Select-Object -First 1
    if (-not $app) { return @{ ok = $false; error = 'Claude app not found' } }
    Start-Process "shell:AppsFolder\$($app.AppID)"
  }
  for ($i = 0; $i -lt 20; $i++) {
    $h = Get-ClaudeHandle
    if ($h -ne [IntPtr]::Zero) {
      $btns = Get-ClaudeButtons $h
      if (Find-End $btns) { return @{ ok = $true; already = $true } }
      $t = Find-Named $btns 'Talk to Claude'
      if ($t) { if (-not $dry) { Invoke-Button $t }; return @{ ok = $true; dry = [bool]$dry } }
      # A minimised window can hide its buttons: restore it without taking focus.
      if ($i -ge 2 -and [J.W]::IsIconic($h)) { [void][J.W]::ShowWindow($h, 4) }
    }
    Start-Sleep -Milliseconds 750
  }
  @{ ok = $false; error = 'Open a Claude chat first' }
}
function Get-Window {
  # Claude's window, visible or closed to the tray; starts the app if it is not running.
  for ($i = 0; $i -lt 20; $i++) {
    $h = Get-ClaudeHandle
    if ($h -eq [IntPtr]::Zero) { $hw = @(Get-HiddenWindows); if ($hw.Count) { $h = $hw[0] } }
    if ($h -ne [IntPtr]::Zero) { return $h }
    if ($i -eq 0) {
      $app = Get-StartApps | Where-Object { $_.AppID -like 'Claude_*' } | Select-Object -First 1
      if (-not $app) { return [IntPtr]::Zero }
      Start-Process "shell:AppsFolder\$($app.AppID)"
    }
    Start-Sleep -Milliseconds 750
  }
  [IntPtr]::Zero
}
function Find-Mode($h, $name) {
  # The "Mode" switch at the top of the sidebar: radio buttons "Claude" (chat) and "Code".
  $c = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::RadioButton)
  foreach ($r in $AE::FromHandle($h).FindAll([System.Windows.Automation.TreeScope]::Descendants, $c)) {
    try { if ($r.Current.Name -eq $name) { return $r } } catch {}
  }
}
function Get-Mode($h) {
  foreach ($m in @(@('Claude', 'chat'), @('Code', 'code'))) {
    $r = Find-Mode $h $m[0]
    try { if ($r -and $r.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Current.IsSelected) { return $m[1] } } catch {}
  }
  'unknown'
}
function Get-JarvisTitle {
  # The Claude Code session Jarvis's calls go to. Change it by writing another title in jarvis_session.txt.
  $f = Join-Path $PSScriptRoot 'jarvis_session.txt'
  if (Test-Path $f) { $t = (Get-Content $f -TotalCount 1).Trim(); if ($t) { return $t } }
  'Jarvis voice calls'
}
function Open-JarvisSession($h) {
  # Opens Jarvis's own Code session from the sidebar. True only once the window shows that session,
  # so a call is never started in some other session that happens to be on screen.
  $title = Get-JarvisTitle
  $on = { ($AE::FromHandle($h).Current.Name) -like "$title*" }
  if (& $on) { return $true }
  if ([J.W]::IsIconic($h)) { [void][J.W]::ShowWindow($h, 4); Start-Sleep -Milliseconds 600 }   # a minimised window ignores clicks
  $c = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Hyperlink)
  $link = $null
  foreach ($e in $AE::FromHandle($h).FindAll([System.Windows.Automation.TreeScope]::Descendants, $c)) {
    try { $n = $e.Current.Name; if ($n -eq $title -or $n -like "$title *") { $link = $e; break } } catch {}
  }
  if (-not $link) { return $false }
  Invoke-Button $link
  for ($i = 0; $i -lt 16; $i++) { Start-Sleep -Milliseconds 400; if (& $on) { Start-Sleep -Milliseconds 800; return $true } }
  $false
}
function Start-InMode($want, $dry, $adopt = $false) {
  # want = 'chat': a fresh chat in Claude mode, then Talk to Claude.
  # want = 'code': end any chat call, switch to Code, open the Jarvis session, then Talk to Claude.
  $h = Get-Window
  if ($h -eq [IntPtr]::Zero) { return @{ ok = $false; error = 'Claude app not found' } }
  $wasHidden = -not [J.W]::IsWindowVisible($h)
  # A call started in a minimised window never shows up to status checks (Claude stops updating a minimised
  # window), so restore it without taking focus first; Jarvis minimises it again once the call is seen.
  if (-not $wasHidden -and [J.W]::IsIconic($h) -and -not $dry) { [void][J.W]::ShowWindow($h, 4); Start-Sleep -Milliseconds 700 }
  $label = @{ chat = 'Claude'; code = 'Code' }[$want]
  try {
    $radio = $null
    for ($i = 0; $i -lt 8 -and -not $radio; $i++) {
      $radio = Find-Mode $h $label
      if (-not $radio) { if ($i -eq 1) { [void][J.W]::ShowWindow($h, 4) }; Start-Sleep -Milliseconds 400 }
    }
    if (-not $radio) { return @{ ok = $false; error = "No $label switch in Claude" } }
    $now = Get-Mode $h
    $btns = Get-ClaudeButtons $h
    if ((Find-End $btns) -and $now -eq $want) { return @{ ok = $true; already = $true; mode = $want } }
    # On a wake (not a switch request) a call that is already open anywhere is kept, never ended.
    if ($adopt -and (Find-End $btns)) { return @{ ok = $true; already = $true; mode = $now } }
    if ($dry) {
      $has = $false
      if ($want -eq 'code') { $t = Get-JarvisTitle; $hc = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Hyperlink)
        foreach ($e in $AE::FromHandle($h).FindAll([System.Windows.Automation.TreeScope]::Descendants, $hc)) { try { $n = $e.Current.Name; if ($n -eq $t -or $n -like "$t *") { $has = $true; break } } catch {} } }
      return @{ ok = $true; dry = $true; mode = $now; would = $want; jarvis_session = $has }
    }
    $end = Find-End $btns
    if ($end) { Invoke-Button $end; Start-Sleep -Milliseconds 1500 }
    if ($now -ne $want) {
      # A minimised window can refuse the selection; try Select, then Invoke, then restore (no focus) and retry.
      $picked = $false
      for ($k = 0; $k -lt 3 -and -not $picked; $k++) {
        if ($k -eq 2) { [void][J.W]::ShowWindow($h, 4); Start-Sleep -Milliseconds 700; $radio = Find-Mode $h $label }
        try { $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select(); $picked = $true } catch {
          try { $radio.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $picked = $true } catch {} }
      }
      if (-not $picked) { return @{ ok = $false; error = "Could not switch Claude to $label mode" } }
      for ($i = 0; $i -lt 12 -and (Get-Mode $h) -ne $want; $i++) { Start-Sleep -Milliseconds 500 }
      Start-Sleep -Milliseconds 800
    }
    if ($want -eq 'chat') {
      $new = $null
      for ($i = 0; $i -lt 6 -and -not $new; $i++) {
        $btns = Get-ClaudeButtons $h
        $new = Find-Named $btns 'New chat'; if (-not $new) { $new = Find-Named $btns 'New' }
        if (-not $new) { Start-Sleep -Milliseconds 500 }
      }
      if ($new) { Invoke-Button $new; Start-Sleep -Milliseconds 1200 }
    }
    for ($i = 0; $i -lt 16; $i++) {
      $btns = Get-ClaudeButtons $h
      if (Find-End $btns) { return @{ ok = $true; already = $true; mode = $want } }
      if ($i -eq 0 -and $want -eq 'code' -and -not (Open-JarvisSession $h)) {
        return @{ ok = $false; no_session = $true; error = "No '$(Get-JarvisTitle)' session in Claude Code" }
      }
      if ($i -eq 0 -and $want -eq 'code') { $btns = Get-ClaudeButtons $h }
      $t = $null
      foreach ($n in 'Talk to Claude', 'Start voice mode', 'Use voice mode', 'Voice mode') { if (-not $t) { $t = Find-Named $btns $n } }
      if ($t) { Invoke-Button $t; return @{ ok = $true; mode = $want; mode_switched = ($now -ne $want) } }
      if ($i -eq 3) { [void][J.W]::ShowWindow($h, 4) }
      Start-Sleep -Milliseconds 600
    }
    @{ ok = $false; error = "No Talk to Claude button in $label mode"; voice = (Get-VoiceNames $h) }
  } finally {
    if ($wasHidden -and [J.W]::IsWindowVisible($h)) { Start-Sleep -Milliseconds 600; [void][J.W]::ShowWindow($h, 0) }
  }
}
function Get-CallStatus {
  $h = Get-ClaudeHandle
  if ($h -eq [IntPtr]::Zero) { return @{ ok = $true; call = $false; approval = $false } }
  $yes = $false; $no = $false; $call = $false
  foreach ($b in (Get-ClaudeButtons $h)) {
    try { $n = $b.Current.Name } catch { continue }
    if ($EndNames -contains $n -or ($n.Length -le 40 -and $n -match $EndPattern) -or $n -match '^Turn (off|on) microphone$') { $call = $true }   # Chat mode shows only the mic button
    if ($n.Length -lt 60 -and $n -ne 'Approve apps from phone') {
      if ($n -match '^(Allow|Approve|Accept|Yes)\b') { $yes = $true }
      if ($n -match '^(Deny|Reject|Decline|No)\b') { $no = $true }
    }
  }
  if (-not $call) {
    # A live call also shows a "Voice mode" panel; Chat mode may only have that, not a named end button.
    $vc = New-Object System.Windows.Automation.AndCondition(
      (New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, 'Voice mode')),
      (New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Group)))
    try { if ($AE::FromHandle($h).FindFirst([System.Windows.Automation.TreeScope]::Descendants, $vc)) { $call = $true } } catch {}
  }
  @{ ok = $true; call = $call; approval = ($yes -and $no) }
}
while ($null -ne ($line = [Console]::In.ReadLine())) {
  try {
    switch ($line.Trim()) {
      'start'  { $r = Start-Call $false }
      'dry'    { $r = Start-Call $true }
      'status' { $r = Get-CallStatus }
      'buttons' {   # short button names only, to learn what the call buttons are called in each mode
        $h = Get-ClaudeHandle; $names = @()
        if ($h -ne [IntPtr]::Zero) { foreach ($b in (Get-ClaudeButtons $h)) { try { $n = $b.Current.Name; if ($n -and $n.Length -le 30) { $names += $n } } catch {} } }
        $r = @{ ok = $true; mode = $(if ($h -ne [IntPtr]::Zero) { Get-Mode $h } else { 'unknown' }); names = @($names | Select-Object -Unique); voice = (Get-VoiceNames $h) }
      }
      'wake'   { $r = Start-InMode 'chat' $false $true }   # Hey Jarvis: fresh chat, unless a call is already open
      'wakechat' { $r = Start-InMode 'chat' $false $true }
      'wakecode' { $r = Start-InMode 'code' $false $true } # Hey Jarvis: straight into Code, unless a call is already open
      'drywakechat' { $r = Start-InMode 'chat' $true $true }
      'drywakecode' { $r = Start-InMode 'code' $true $true }
      'chat'   { $r = Start-InMode 'chat' $false }         # asked on a call: move it to Chat
      'code'   { $r = Start-InMode 'code' $false }         # asked on a call: move it to Code
      'drychat' { $r = Start-InMode 'chat' $true $true }
      'drycode' { $r = Start-InMode 'code' $true }
      'mode'   { $h = Get-ClaudeHandle; $r = @{ ok = $true; mode = $(if ($h -ne [IntPtr]::Zero) { Get-Mode $h } else { 'unknown' }) } }
      'end'    {
        $h = Get-ClaudeHandle; $r = @{ ok = $true }
        if ($h -ne [IntPtr]::Zero) {
          # Minimised, Claude can hide the End call button or ignore the press: restore it without focus first,
          # end the call, wait until the button is gone, then minimise it again.
          $wasMin = [J.W]::IsIconic($h)
          if ($wasMin) { [void][J.W]::ShowWindow($h, 4) }
          $b = $null
          for ($i = 0; $i -lt 8 -and -not $b; $i++) { $b = Find-End (Get-ClaudeButtons $h); if (-not $b) { Start-Sleep -Milliseconds 300 } }
          if ($b) {
            Invoke-Button $b; $r.ended = $true
            for ($i = 0; $i -lt 12 -and (Find-End (Get-ClaudeButtons $h)); $i++) { Start-Sleep -Milliseconds 250 }
          }
          if ($wasMin) { [void][J.W]::ShowWindow($h, 7) }
        }
      }
      'minimize' {   # to the taskbar without taking focus; a hidden (tray) window is left hidden
        $h = Get-ClaudeHandle; $r = @{ ok = $true }
        if ($h -ne [IntPtr]::Zero -and [J.W]::IsWindowVisible($h) -and -not [J.W]::IsIconic($h)) { [void][J.W]::ShowWindow($h, 7); $r.minimized = $true }
      }
      'micoff' {   # Jarvis is about to speak: Claude's call stops listening so it doesn't answer Jarvis's voice
        $h = Get-ClaudeHandle; $r = @{ ok = $true; changed = $false }
        if ($h -ne [IntPtr]::Zero) { $b = Find-Named (Get-ClaudeButtons $h) 'Turn off microphone'; if ($b) { Invoke-Button $b; $r.changed = $true } }
      }
      'micon'  {   # Jarvis finished speaking: Claude listens again
        $h = Get-ClaudeHandle; $r = @{ ok = $true; changed = $false }
        if ($h -ne [IntPtr]::Zero) { $b = Find-Named (Get-ClaudeButtons $h) 'Turn on microphone'; if ($b) { Invoke-Button $b; $r.changed = $true } }
      }
      'show'   {
        $h = Get-ClaudeHandle; $r = @{ ok = $true }
        if ($h -ne [IntPtr]::Zero) { if ([J.W]::IsIconic($h) -or -not [J.W]::IsWindowVisible($h)) { [void][J.W]::ShowWindow($h, 9) }; $r.front = [J.W]::SetForegroundWindow($h) }
      }
      default  { $r = @{ ok = $false; error = 'unknown command' } }
    }
  } catch { $r = @{ ok = $false; error = $_.Exception.Message } }
  [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress)); [Console]::Out.Flush()
}
