@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0frontend\aureus-console" || goto failed
if not exist "node_modules\vite\bin\vite.js" (
    echo 请先在 frontend\aureus-console 目录中运行 npm ci 安装开发依赖。
    goto failed
)
call code.cmd . preview\tune.css || goto failed
echo 保存样式后浏览器会自动更新。在此窗口按 Ctrl+C 停止预览。
call npm.cmd run dev || goto failed
exit /b 0

:failed
echo 预览启动或运行失败，请检查上面的错误信息以及 VS Code 和 Node.js 是否已安装。
pause
exit /b 1
