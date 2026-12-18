# Adds a shortcut to the Windows Startup folder so the dashboard opens when you sign in.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) "Hettys Hideout dashboard.lnk"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = "powershell.exe"
$s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $here 'launch.ps1')`""
$s.WorkingDirectory = $here
$s.WindowStyle = 7
$s.Save()
Write-Host "  Startup shortcut added."
