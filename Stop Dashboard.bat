@echo off
rem Closes the dashboard window and stops the helper.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -eq 'msedge.exe' -and $_.CommandLine -like '*HettysHideout*') -or ($_.Name -like 'python*' -and $_.CommandLine -like '*server.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Dashboard stopped.
timeout /t 2 >nul
