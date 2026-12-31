@echo off
setlocal
set "PYTHONPATH="
set "PYTHONHOME="
set "MANANBOT_HOME=%~dp0.mananbot"
set "TEMP=%MANANBOT_HOME%\tmp"
set "TMP=%TEMP%"
if not exist "%TEMP%" mkdir "%TEMP%" || exit /b 1
set "CUDA_CACHE_PATH=%MANANBOT_HOME%\cuda"
set "HF_HOME=%MANANBOT_HOME%\hf"
set "XDG_CACHE_HOME=%MANANBOT_HOME%\cache"
set "PATH=%~dp0.tools\python;%PATH%"
if not exist "%~dp0.tools\python\python.exe" (
    echo Bundled interpreter missing. See PORTABLE.md.
    exit /b 1
)
"%~dp0.tools\python\python.exe" -I -X utf8 "%~dp0scripts\launch.py" %*
exit /b %errorlevel%
