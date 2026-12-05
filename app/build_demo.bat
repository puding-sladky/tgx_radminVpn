@echo off
chcp 65001 >nul
python -m pip install pyinstaller customtkinter sounddevice numpy pillow mss
python -m PyInstaller --noconfirm --onefile --windowed --name tgx_demo --collect-all customtkinter --collect-all sounddevice --hidden-import server --hidden-import database --hidden-import protocol --hidden-import client demo.py
echo.
echo Proverte: dist\tgx_demo.exe
pause
