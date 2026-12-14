@echo off
rem Build GitHubDirect.exe (single-file console app)
rem Requires: Python 3.9+ with PyInstaller (pip install pyinstaller pillow)
cd /d "%~dp0"

if not exist gh_direct.ico (
    echo [build] generating icon...
    python make_icon.py || goto :err
)

echo [build] running PyInstaller...
python -m PyInstaller --onefile --console --clean --noconfirm ^
    --name GitHubDirect ^
    --icon gh_direct.ico ^
    --version-file version_info.txt ^
    github_direct.py
if errorlevel 1 goto :err

echo.
echo [build] OK: dist\GitHubDirect.exe
dir dist\GitHubDirect.exe
goto :eof

:err
echo.
echo [build] FAILED
exit /b 1