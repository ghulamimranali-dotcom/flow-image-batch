@echo off
setlocal
set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE="
if not defined PYTHON_EXE for /f "delims=" %%P in ('where python.exe 2^>nul') do if not defined PYTHON_EXE set "PYTHON_EXE=%%P"
if not exist "%PYTHON_EXE%" (
  echo Python 3.10 or newer was not found. Install it, then run this file again.
  pause
  exit /b 1
)
"%PYTHON_EXE%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --windowed --name FlowImageBatch --distpath dist_flow_autosubmit_fix2 --workpath build_flow_autosubmit_fix2 --specpath build_flow_autosubmit_fix2 --collect-all playwright --collect-all imageio_ffmpeg --collect-all faster_whisper flow_app.py
if errorlevel 1 goto failed
if not exist dist_flow_autosubmit_fix2\FlowImageBatch\FlowImageBatch.exe goto failed
echo.
echo Built: dist_flow_autosubmit_fix2\FlowImageBatch\FlowImageBatch.exe
pause
exit /b 0
:failed
echo Build failed. Install Python 3.10 or newer, then run this file again.
pause
exit /b 1

