@echo off
setlocal
cd /d "%~dp0"

:: 需要读取 cs2.exe 的内存，必须管理员权限
net session >nul 2>&1
if not errorlevel 1 goto run

echo [*] 正在以管理员身份重新启动...
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
exit /b 0

:run
python -V >nul 2>&1
if errorlevel 1 (
    echo [ERROR] 找不到 python，请把 Python 加入 PATH
    pause
    exit /b 1
)

python run.py %*
pause
