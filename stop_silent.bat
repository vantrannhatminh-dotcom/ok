@echo off
chcp 65001 >nul
powershell -NoProfile -Command "$procs = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*main_app.py*' }; if (-not $procs) { Write-Host 'Khong co tien trinh chay ngam nao dang hoat dong.' } else { foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Host ('Da tat tien trinh pythonw.exe (PID ' + $p.ProcessId + ').') } }; Start-Sleep -Seconds 1"
