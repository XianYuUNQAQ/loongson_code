#!/bin/bash
echo "========================================"
echo "  ElderGuard 系统启动"
echo "  龙芯2K3000 + Qwen2.5-0.5B"
echo "========================================"

echo "[1/3] 检查MariaDB..."
sudo systemctl start mariadb 2>/dev/null || true
echo "  ✅ MariaDB: $(systemctl is-active mariadb)"

echo "[2/3] 检查llama-server..."
if pgrep -f "llama-server" > /dev/null 2>&1; then
    echo "  ✅ llama-server已在运行"
else
    nohup /home/loongson/qwen-loongson-deploy/bin/llama-server \
        --model /home/loongson/qwen-loongson-deploy/models/qwen2.5-0.5b-instruct-q4_k_m.gguf \
        --host 0.0.0.0 --port 8080 \
        --ctx-size 2048 \
        --threads 4 \
        > /home/loongson/llama-server.log 2>&1 &
    echo "  等待模型加载..."
    sleep 5
    if pgrep -f "llama-server" > /dev/null 2>&1; then
        echo "  ✅ llama-server已启动 (端口8080)"
    else
        echo "  ❌ llama-server启动失败"
        cat /home/loongson/llama-server.log | tail -10
        exit 1
    fi
fi

echo "[3/3] 启动ElderGuard..."
export DISPLAY=:0

# SDDM X11授权修复
SDDM_AUTH=$(ps -o args= -p $(pgrep -x Xorg 2>/dev/null | head -1) 2>/dev/null | grep -oP '(?<=-auth )[^ ]+')
if [ -n "$SDDM_AUTH" ] && [ -f "$SDDM_AUTH" ]; then
    echo "  修复X11授权 (SDDM)..."
    sudo xauth -f "$SDDM_AUTH" extract - :0 2>/dev/null | xauth merge - 2>/dev/null
    sudo bash -c "export DISPLAY=:0; export XAUTHORITY='$SDDM_AUTH'; xhost +SI:localuser:loongson 2>/dev/null; xhost +local: 2>/dev/null" 2>/dev/null || true
fi
export XAUTHORITY=/home/loongson/.Xauthority

pkill -f ElderGuard 2>/dev/null || true
sleep 1
/home/loongson/Desktop/ElderGuard &
EG_PID=$!
sleep 3
if kill -0 $EG_PID 2>/dev/null; then
    echo "  ✅ ElderGuard已启动 (PID: $EG_PID)"
else
    echo "  ❌ 启动失败, 请在板子桌面终端中运行此脚本"
fi

echo ""
echo "========================================"
echo "  系统已启动!"
echo "  - llama-server: http://127.0.0.1:8080"
echo "  - AI对话设置: http://127.0.0.1:8080"
echo "  - 数据库: elderly_guardian (MariaDB)"
echo "========================================"
