Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

url = "http://127.0.0.1:8766"
healthUrl = url & "/api/health"

' Fast hot-path: check /api/health safely (nested If avoids VBScript non-short-circuiting And bug!)
isRunning = False
On Error Resume Next
Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
If Err.Number = 0 Then
    http.setTimeouts 200, 200, 200, 250
    http.Open "GET", healthUrl, False
    http.Send
    If Err.Number = 0 Then
        statusCode = http.Status
        respBody = http.responseText
        If Err.Number = 0 Then
            If statusCode = 200 And InStr(respBody, "agent-hub-ui") > 0 Then
                isRunning = True
            End If
        End If
    End If
End If
Err.Clear
On Error GoTo 0

If isRunning Then
    shell.Run url, 1, False
    WScript.Quit 0
End If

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
