Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

url = "http://127.0.0.1:8766"
healthUrl = url & "/api/health"

' Fast hot-path: if Agent Hub UI is already running, open browser immediately (<50ms, no Python launch)
On Error Resume Next
Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
http.setTimeouts 200, 200, 200, 250
http.Open "GET", healthUrl, False
http.Send
If Err.Number = 0 And http.Status = 200 And InStr(http.responseText, "agent-hub-ui") > 0 Then
    shell.Run url, 1, False
    WScript.Quit 0
End If
Err.Clear
On Error GoTo 0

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
