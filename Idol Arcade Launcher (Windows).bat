@echo off
rem Idol Arcade Launcher - start script for Windows. Double-click it.
cd /d "%~dp0"

where pyw >nul 2>nul && (
    pyw -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && (
        start "" pyw -3 -m idolarcade %*
        exit /b 0
    )
)
where pythonw >nul 2>nul && (
    python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && (
        start "" pythonw -m idolarcade %*
        exit /b 0
    )
)

echo Idol Arcade Launcher needs Python 3.8 or newer.
echo.
echo Install it from https://www.python.org/downloads/windows/
echo   (tick "Add python.exe to PATH" and keep "tcl/tk and IDLE" selected)
echo or run:  winget install Python.Python.3.12
echo.
pause
exit /b 1
