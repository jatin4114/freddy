# Stops the running Freddy and its supervisor (Python processes started with "-m freddy" or "-m freddy.supervise").
$procs = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*-m freddy*" }
if (-not $procs) { Write-Host "Freddy is not running."; return }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host "Stopped process $($p.ProcessId)" }
