@echo off
chcp 65001 >nul
if "%BOT_TOKEN%"=="" (
  echo [!] Ne zadan BOT_TOKEN. Poluchite token u @BotFather.
  echo     set BOT_TOKEN=123456:AA...
  echo     set ADMIN_IDS=123456789
  pause
  exit /b 1
)
python -m pip install -r requirements.txt
python bot.py
pause
