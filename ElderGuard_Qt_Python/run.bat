@echo off
chcp 65001 >nul
echo ==========================================
echo   ElderGuard QT - YOLOv8n 跌倒检测
echo   安装依赖 & 启动
echo ==========================================
echo.

echo [1/3] 检查 Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.8+
    pause
    exit /b 1
)
python --version
echo.

echo [2/3] 安装依赖...
pip install PyQt5 opencv-python numpy ultralytics --quiet
echo 依赖安装完成！
echo.

echo [3/3] 启动 ElderGuard...
echo.
python elderguard_qt.py

pause
