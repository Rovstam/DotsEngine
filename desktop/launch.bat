@echo off
setlocal

set "DESKTOP_DIR=%~dp0"
if "%DESKTOP_DIR:~-1%"=="\" set "DESKTOP_DIR=%DESKTOP_DIR:~0,-1%"

set "PYTHONW=%DESKTOP_DIR%\.venv\Scripts\pythonw.exe"
set "MAIN_PY=%DESKTOP_DIR%\main.py"

if not exist "%PYTHONW%" (
    echo [DotsEngine] Python environment not found:
    echo   "%PYTHONW%"
    echo.
    echo Please follow the Setup steps in desktop\README.txt.
    echo %CMDCMDLINE% | find /i "/c" >nul && pause
    exit /b 1
)

if not exist "%MAIN_PY%" (
    echo [DotsEngine] Entry point not found:
    echo   "%MAIN_PY%"
    echo.
    echo Please check your repository checkout or see desktop\README.txt.
    echo %CMDCMDLINE% | find /i "/c" >nul && pause
    exit /b 1
)

start "" /D "%DESKTOP_DIR%" "%PYTHONW%" "%MAIN_PY%" %*
exit /b 0
