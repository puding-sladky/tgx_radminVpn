@echo off
chcp 65001 >nul
python -m pip install pyinstaller pillow
python -m PyInstaller --noconfirm --onefile --name tgx_server --add-data "web;web" server.py
echo.
echo Gotovo: dist\tgx_server.exe. Polozhite ryadom server_data.db
pause
