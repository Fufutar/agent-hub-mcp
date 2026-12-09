# Open the local Agent Hub MCP Web configuration & meeting viewer UI.
param(
    [int]$Port = 8766,
    [string]$BindHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Exe = Join-Path $RepoRoot ".venv\Scripts\agent-hub-mcp.exe"
$Config = Join-Path $RepoRoot "agents.yaml"

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

Write-Host "Opening Agent Hub MCP Local UI at http://${BindHost}:${Port} ..." -ForegroundColor Cyan
& $Exe ui --host $BindHost --port $Port --config $Config
