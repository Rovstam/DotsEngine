@echo off
setlocal

set "SCRIPT=%~dp0make_shortcut.ps1"

if not exist "%SCRIPT%" (
    echo [DotsEngine] Shortcut script not found:
    echo   "%SCRIPT%"
    echo.
    echo Please check your repository checkout or see desktop\README.txt.
    echo %CMDCMDLINE% | find /i "/c" >nul && pause
    exit /b 1
)

if not "%~1"=="" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" %*
    exit /b %ERRORLEVEL%
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%"
if errorlevel 1 (
    echo.
    echo [DotsEngine] Failed to create the shortcut.
    echo %CMDCMDLINE% | find /i "/c" >nul && pause
    exit /b 1
)

echo.
echo Done! Created DotsEngine.lnk in this folder.
echo %CMDCMDLINE% | find /i "/c" >nul && pause
exit /b 0
