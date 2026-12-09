@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if not exist ".venv\Scripts\agent-hub-mcp.exe" (
    echo [Error] Virtual environment not found. Please run:
    echo   python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -e .
    pause
    exit /b 1
)

echo Starting Agent Hub MCP Local UI at http://127.0.0.1:8766 ...
echo Close this window anytime to stop the UI server.
".venv\Scripts\agent-hub-mcp.exe" ui --host 127.0.0.1 --port 8766 --config "%~dp0agents.yaml"
pause
