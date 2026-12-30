@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto failed
uv run --no-sync python -m scripts.launch_live_console || goto failed
exit /b 0

:failed
echo 实页预览未能正常运行，请检查上面的错误信息。
pause
exit /b 1
