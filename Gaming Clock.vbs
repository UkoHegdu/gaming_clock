Set shell = CreateObject("WScript.Shell")
Set fso   = CreateObject("Scripting.FileSystemObject")
dir       = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "pythonw """ & dir & "\main.py""", 0, False
