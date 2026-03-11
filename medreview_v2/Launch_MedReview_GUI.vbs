Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
command = "cmd.exe /c cd /d """ & scriptDir & """ && set ""PYTHONPATH=" & scriptDir & "\src"" && ""C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe"" -m medreview_v2.cli gui --port 0"
shell.Run command, 0, False

