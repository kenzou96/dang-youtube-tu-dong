@echo off
cd /d "%~dp0"
set "VENV=%~dp0..\.venv\Scripts"
if not exist "%VENV%\pythonw.exe" (
 echo Chua cai dat: bam dup CAI_DAT.bat o thu muc goc truoc.
 pause
 exit /b 1
)
start "" "%VENV%\pythonw.exe" dang_youtube.py
