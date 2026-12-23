# Makes Freddy start when you sign in to Windows, and starts it now.
# Undo with tools\uninstall-autostart.ps1.
$root = Split-Path -Parent $PSScriptRoot
$vbs = Join-Path $root "start-freddy.vbs"
$cmd = "wscript.exe `"$vbs`""
Set-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "Freddy" -Value $cmd
Write-Host "Sign-in entry added: $cmd"

$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*-m freddy*" }
if ($running) {
    Write-Host "Freddy is already running (process $($running.ProcessId -join ', '))."
} else {
    Start-Process wscript.exe -ArgumentList "`"$vbs`""
    Start-Sleep -Seconds 6
    try {
        $s = Invoke-RestMethod http://127.0.0.1:8765/api/state -TimeoutSec 5
        Write-Host "Freddy started. Dashboard: http://127.0.0.1:8765"
    } catch {
        Write-Host "Freddy did not answer yet. Check $root\data\freddy.log"
    }
}
