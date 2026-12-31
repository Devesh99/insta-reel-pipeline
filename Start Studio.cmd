@echo off
setlocal
cd /d "%~dp0"
title Reel Studio
echo Opening Reel Studio. Keep this window open while you work.
set "PYTHONPATH=%CD%\src"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "from insta_reel_pipeline.webapp import create_app; from insta_reel_pipeline.render import media_status; import uvicorn" >nul 2>&1
  if not errorlevel 1 goto local
)
where uv >nul 2>&1
if errorlevel 1 (
  echo Install uv from https://docs.astral.sh/uv/getting-started/installation/ and open this file again.
  pause
  exit /b 1
)
set "UV_PROJECT_ENVIRONMENT=.venv-studio"
uv run --locked --no-dev insta-reel-pipeline studio
goto done
:local
".venv\Scripts\python.exe" -m insta_reel_pipeline studio
:done
if errorlevel 1 pause
