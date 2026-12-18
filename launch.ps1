# Starts the dashboard helper and opens the dashboard full-screen on the Lian Li 8.8" screen.
$ErrorActionPreference = 'SilentlyContinue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$cfg = Get-Content (Join-Path $here 'config.json') -Raw | ConvertFrom-Json
$port = if ($cfg.port) { $cfg.port } else { 8787 }
$url = "http://127.0.0.1:$port/"

function Test-Helper { try { Invoke-WebRequest "$($url)api/state" -UseBasicParsing -TimeoutSec 2 | Out-Null; $true } catch { $false } }

# 1. Start the helper (hidden) unless it's already running
if (-not (Test-Helper)) {
  $py = Get-Content (Join-Path $here 'python_path.txt') -ErrorAction Stop | Select-Object -First 1
  $py = $py.Trim()
  $pyw = $py -replace 'python\.exe$', 'pythonw.exe'
  if (-not (Test-Path $pyw)) { $pyw = $py }
  Start-Process -FilePath $pyw -ArgumentList '"server.py"' -WorkingDirectory $here -WindowStyle Hidden
  for ($i = 0; $i -lt 30 -and -not (Test-Helper); $i++) { Start-Sleep -Milliseconds 500 }
}

# 2. Find the wide 8.8" display (4:1 shape). Works with any Windows scaling setting.
Add-Type -AssemblyName System.Windows.Forms
$screens = [System.Windows.Forms.Screen]::AllScreens
$wide = $screens | Where-Object { $_.Bounds.Height -gt 0 -and [math]::Abs($_.Bounds.Width / $_.Bounds.Height - 4) -lt 0.3 } | Select-Object -First 1
$tall = $screens | Where-Object { $_.Bounds.Width -gt 0 -and [math]::Abs($_.Bounds.Height / $_.Bounds.Width - 4) -lt 0.3 } | Select-Object -First 1
if (-not $wide) {
  $msg = if ($tall) { "The 8.8"" screen is set to portrait. In Windows Settings > System > Display, select it and set Display orientation to Landscape, then run Start Dashboard again." }
         else { "The 8.8"" screen isn't showing up as a display. In L-Connect 3 > Universal Screen, turn on Secondary screen, then run Start Dashboard again." }
  [System.Windows.Forms.MessageBox]::Show($msg, "Hetty's Hideout dashboard") | Out-Null
  exit 1
}

# 3. Open the page full-screen on that display, in its own Edge window
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
$edgeProfile = Join-Path $env:LOCALAPPDATA 'HettysHideout\edge'
Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like "*HettysHideout*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Milliseconds 500
$b = $wide.Bounds
Start-Process -FilePath $edge -ArgumentList @(
  "--kiosk", $url, "--edge-kiosk-type=fullscreen", "--no-first-run", "--disable-features=Translate",
  "--autoplay-policy=no-user-gesture-required", "--user-data-dir=`"$edgeProfile`"",
  "--window-position=$($b.X),$($b.Y)", "--window-size=$($b.Width),$($b.Height)")
