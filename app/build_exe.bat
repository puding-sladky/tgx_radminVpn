@echo off
pip install pyinstaller customtkinter sounddevice numpy pillow mss
pyinstaller --noconfirm --onefile --windowed --name tgx --collect-all customtkinter --collect-all sounddevice client.py
echo.
echo Готово: файл dist\tgx.exe — отправьте его другу.
pause
