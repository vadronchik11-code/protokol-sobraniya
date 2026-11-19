@echo off
rem Запуск из исходников. Модели скачивает сама программа при первом запуске,
rem поэтому здесь ничего качать не нужно. pythonw - чтобы не открывалось
rem чёрное окно консоли: всё, что пойдёт не так, попадёт в log.txt.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo Не найдено окружение .venv - создайте его:
    echo     python -m venv .venv
    echo     .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0
