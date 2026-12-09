# Start agent-hub-mcp silently in the background (Streamable HTTP mode).
param(
    [int]$Port = 8765,
    [string]$BindHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Exe = Join-Path $RepoRoot ".venv\Scripts\agent-hub-mcp.exe"
$Config = Join-Path $RepoRoot "agents.yaml"
$LogOut = Join-Path $RepoRoot "server.stdout.log"
$LogErr = Join-Path $RepoRoot "server.stderr.log"
$PidFile = Join-Path $RepoRoot "server.pid"

if (-not (Test-Path $Exe)) {
    Write-Error "Virtual environment executable not found: $Exe"
    exit 1
}

$proc = Start-Process -FilePath $Exe `
    -ArgumentList @("--transport", "http", "--host", $BindHost, "--port", "$Port", "--config", $Config) `
    -WorkingDirectory $RepoRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $LogOut `
    -RedirectStandardError $LogErr `
    -PassThru

$proc.Id | Set-Content -Path $PidFile -Encoding UTF8
Write-Host "agent-hub-mcp started in background (PID: $($proc.Id))" -ForegroundColor Green
Write-Host "Endpoint: http://${BindHost}:${Port}/mcp"
Write-Host "Logs:     $LogErr"
Write-Host "To stop:  Stop-Process -Id $($proc.Id)"
