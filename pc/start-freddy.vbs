' Starts Freddy with no console window, under freddy.supervise (restarts it if it crashes). Used by the Windows sign-in entry (tools\install-autostart.ps1).
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root
sh.Environment("PROCESS")("PYTHONIOENCODING") = "utf-8"
sh.Run """" & root & "\.venv\Scripts\pythonw.exe"" -m freddy.supervise", 0, False
