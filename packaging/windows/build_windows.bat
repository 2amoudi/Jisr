@echo off
REM Builds the Windows installer on any Windows 10/11 PC.
REM Needs: Python 3.12 (python.org, tick "Add to PATH") and Inno Setup 6 (jrsoftware.org).
cd /d "%~dp0\..\.."
python -m pip install --upgrade pip || goto :err
python -m pip install -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean jisr.spec || goto :err
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
%ISCC% packaging\windows\installer.iss || goto :err
echo.
echo Done:  dist\Jisr-Setup-1.0.0.exe
pause
exit /b 0
:err
echo Build failed.
pause
exit /b 1
