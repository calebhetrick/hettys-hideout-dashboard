@echo off
rem Shows the idle screen now. Move the mouse or press a key (after a few seconds) to close it.
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:8787/api/idle/preview' -Method Post -UseBasicParsing | Out-Null } catch { Write-Host 'The dashboard helper is not running. Run Start Dashboard first.'; pause }"
