# Stops Freddy from starting at sign-in. Freddy's files and data stay as they are.
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "Freddy" -ErrorAction SilentlyContinue
Write-Host "Sign-in entry removed. To stop the running copy too, run tools\stop-freddy.ps1"
