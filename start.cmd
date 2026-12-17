@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1
where uv >nul 2>&1 || goto missing
where ollama >nul 2>&1 || goto missing
ollama list >nul 2>&1
if errorlevel 1 (
  start "Ollama" /min ollama serve
  timeout /t 5 /nobreak >nul
)
ollama show qwen2.5:3b >nul 2>&1
if errorlevel 1 (
  ollama pull qwen2.5:3b
  if errorlevel 1 goto failed
)
uv run --python 3.12 --script server.py
if errorlevel 1 goto failed
exit /b
:missing
echo Install uv and Ollama then reopen the terminal. See README.md.
:failed
pause
exit /b 1
