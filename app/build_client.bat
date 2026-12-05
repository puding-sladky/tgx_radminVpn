@echo off
chcp 65001 >nul
python -m pip install --upgrade pip
python -m pip install pyinstaller customtkinter sounddevice numpy pillow mss
python -m PyInstaller --noconfirm --onefile --windowed --name tgx --collect-all customtkinter --collect-all sounddevice --add-data "sounds;sounds" client.py
echo.
echo Gotovo: dist\tgx.exe
pause
