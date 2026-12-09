Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

repoDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = repoDir & "\.venv\Scripts\pythonw.exe"
configPath = repoDir & "\agents.yaml"

If Not fso.FileExists(pythonw) Then
    MsgBox "Virtual environment not found:" & vbCrLf & pythonw, vbCritical, "Agent Hub MCP"
    WScript.Quit 1
End If

shell.CurrentDirectory = repoDir
Set env = shell.Environment("Process")
env("PYTHONUTF8") = "1"
env("PYTHONIOENCODING") = "utf-8"

cmd = """" & pythonw & """ -m agent_hub_mcp.cli ui --host 127.0.0.1 --port 8766 --config """ & configPath & """"
' 0 = hidden window (zero black console box), False = do not wait
shell.Run cmd, 0, False
