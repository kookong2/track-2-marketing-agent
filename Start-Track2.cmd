@echo off
setlocal
set "TRACK2_PYTHON=%~dp0runtime\python\python.exe"
if not exist "%TRACK2_PYTHON%" set "TRACK2_PYTHON=python.exe"
if exist "%~dp0runtime\node\node.exe" set "TRACK2_NODE_EXE=%~dp0runtime\node\node.exe"
"%TRACK2_PYTHON%" -B "%~dp0outputs\track-2-agent\preview_server.py" --port 0 --open-browser --prompt-keys
if errorlevel 1 pause
