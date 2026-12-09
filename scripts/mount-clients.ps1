# Register agent-hub-mcp into AGY, Codex CLI, and Claude Code in one go.
param(
    [ValidateSet("http", "stdio")]
    [string]$Mode = "http",
    [int]$Port = 8765,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
if ($env:TERM -eq "dumb") { Remove-Item Env:TERM -ErrorAction SilentlyContinue }
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Exe = Join-Path $RepoRoot ".venv\Scripts\agent-hub-mcp.exe"
$Config = Join-Path $RepoRoot "agents.yaml"
$Url = "http://127.0.0.1:${Port}/mcp"

$Commands = @()
if ($Mode -eq "http") {
    $Commands += @{ Name = "agy"; Cmd = @("agy", "mcp", "add", "--type", "http", "agent-hub", $Url) }
    $Commands += @{ Name = "codex"; Cmd = @("codex", "mcp", "add", "agent-hub", "--url", $Url) }
    $Commands += @{ Name = "claude"; Cmd = @("claude", "mcp", "add", "--transport", "http", "--scope", "user", "agent-hub", $Url) }
} else {
    $Commands += @{ Name = "agy"; Cmd = @("agy", "mcp", "add", "agent-hub", $Exe, "--", "--transport", "stdio", "--config", $Config) }
    $Commands += @{ Name = "codex"; Cmd = @("codex", "mcp", "add", "agent-hub", "--", $Exe, "--transport", "stdio", "--config", $Config) }
    $Commands += @{ Name = "claude"; Cmd = @("claude", "mcp", "add", "--scope", "user", "agent-hub", "--", $Exe, "--transport", "stdio", "--config", $Config) }
}

foreach ($item in $Commands) {
    $tool = $item.Name
    $line = $item.Cmd -join " "
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Host "[SKIP] $tool not found in PATH" -ForegroundColor Yellow
        continue
    }
    if ($DryRun) {
        Write-Host "[DRY-RUN] $line" -ForegroundColor Cyan
    } else {
        Write-Host "[MOUNT] $line" -ForegroundColor Green
        & $item.Cmd[0] $item.Cmd[1..($item.Cmd.Length - 1)]
    }
}
