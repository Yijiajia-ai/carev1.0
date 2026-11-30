@echo off
chcp 65001 >nul
REM 鱼获牌一键解析：双击即可运行，等价于在项目根目录执行 scripts/parse_fish_cards.py
cd /d "%~dp0\.."
set PYTHONPATH=
py -3.12 -X utf8 scripts\parse_fish_cards.py %*
echo.
pause
