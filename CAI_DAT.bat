@echo off
cd /d "%~dp0"
rem Cai moi truong Python (.venv trong thu muc nay). Can Python 3.11+ va Google Chrome.
where python >nul 2>nul || (echo Chua co Python. Cai tu python.org, nho tick "Add python.exe to PATH". & pause & exit /b 1)
if not exist "8_DangYouTube\kenh.json" copy "8_DangYouTube\kenh.mau.json" "8_DangYouTube\kenh.json" >nul
if not exist "kho_video" mkdir "kho_video"
python -m venv .venv || goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
echo Da cai xong. Sua 8_DangYouTube\kenh.json, roi bam dup 8_DangYouTube\chay.bat de mo app.
pause
exit /b 0
:fail
echo Cai dat chua thanh cong. Chup man hinh thong bao nay gui lai.
pause
exit /b 1
