@echo off
chcp 65001 >nul
echo ========================================
echo   ElderGuard v3 一键部署 -> 龙芯2K3000
echo   目标: 192.168.1.103
echo ========================================
echo.

REM 检查 paramiko 是否安装
python -c "import paramiko" 2>nul
if errorlevel 1 (
    echo [提示] 正在安装 paramiko...
    pip install paramiko
    echo.
)

echo 正在部署...
python deploy_to_2k3000.py

echo.
echo ========================================
echo   部署日志已保存到 deploy.log
echo   按任意键退出...
echo ========================================
pause >nul
