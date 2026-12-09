# Start agent-hub-mcp in foreground Streamable HTTP mode with live progress logs.
param(
    [int]$Port = 8765,
    [string]$BindHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Exe = Join-Path $RepoRoot ".venv\Scripts\agent-hub-mcp.exe"
$Config = Join-Path $RepoRoot "agents.yaml"

if (-not (Test-Path $Exe)) {
    Write-Error "Virtual environment executable not found: $Exe"
    exit 1
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host "Starting agent-hub-mcp (HTTP) on http://${BindHost}:${Port}/mcp ..." -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop. Live agent & meeting progress will stream below:" -ForegroundColor DarkGray
& $Exe --transport http --host $BindHost --port $Port --config $Config
