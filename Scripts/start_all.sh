#!/bin/bash
# ============================================================
# ElderGuard 一键启动脚本 - 部署于龙芯 2K3000
# 路径：/home/loongson/Desktop/ElderGuard/start_all.sh
# 功能：QT面板 + YOLOv8n检测 + 手机网页 + llama大模型 + UVC摄像头
# ============================================================

set -e

# ---------- 颜色 ----------
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; NC='\033[0m'

echo() { builtin echo -e "$@"; }

# ---------- 配置 ----------
HOME_DIR="/home/loongson"
APP_DIR="${HOME_DIR}/Desktop/ElderGuard"          # 应用主目录
LOG_DIR="/tmp/elderguard"
mkdir -p "${LOG_DIR}"

LOG_FILE="${LOG_DIR}/start_all.log"
exec > >(tee -a "${LOG_FILE}") 2>&1

# 模块配置
QT_BIN="${APP_DIR}/ElderGuard"                    # C++ Qt 桌面程序
DASHBOARD_SCRIPT="${APP_DIR}/mobile_dashboard_v3.py"  # 手机网页服务
DASHBOARD_PORT=5000

LLAMA_DIR="${HOME_DIR}/qwen-loongson-deploy"
LLAMA_BIN="${LLAMA_DIR}/bin/llama-server"
LLAMA_MODEL="${LLAMA_DIR}/models/qwen2.5-0.5b-instruct-q4_k_m.gguf"
LLAMA_PORT=8080

# ---------- 日志函数 ----------
log() { echo "[$(date '+%H:%M:%S')] $1"; }
info() { echo "${BLUE}[INFO]${NC} $1"; log "[INFO] $1"; }
ok()   { echo "${GREEN}[ OK ]${NC} $1"; log "[OK] $1"; }
warn() { echo "${YELLOW}[WARN]${NC} $1"; log "[WARN] $1"; }
err()  { echo "${RED}[ERR]${NC} $1"; log "[ERR] $1"; }
banner() {
    echo ""
    echo "${GREEN}╔════════════════════════════════════════════╗${NC}"
    echo "${GREEN}║     ElderGuard 独居老人智慧守护系统        ║${NC}"
    echo "${GREEN}║     龙芯 2K3000 · 一键启动                ║${NC}"
    echo "${GREEN}╚════════════════════════════════════════════╝${NC}"
    echo ""
}

# ============================================================
# 0. 清理旧进程
# ============================================================
banner
info "=============================================="
info "  Step 0: 清理旧进程 & 释放资源"
info "=============================================="

# 停止旧的 QT 进程（精确匹配 ElderGuard 二进制，避免误杀本脚本）
QT_OLD_PID=$(ps aux | grep -E '/ElderGuard$' | grep -v grep | awk '{print $2}')
if [ -n "${QT_OLD_PID}" ]; then
    warn "  发现旧的 ElderGuard 进程 (PID: ${QT_OLD_PID})，正在停止..."
    kill ${QT_OLD_PID} 2>/dev/null || true
    sleep 2
fi

# 停止旧的 mobile_dashboard
DASH_OLD_PID=$(ps aux | grep 'mobile_dashboard' | grep -v grep | awk '{print $2}')
if [ -n "${DASH_OLD_PID}" ]; then
    warn "  发现旧的 mobile_dashboard 进程 (PID: ${DASH_OLD_PID})，正在停止..."
    kill ${DASH_OLD_PID} 2>/dev/null || true
    sleep 1
fi

# 停止旧的 ffmpeg 摄像头采集
pkill -f "ffmpeg.*video0" 2>/dev/null || true
sleep 1

# 强制释放摄像头设备
if [ -e /dev/video0 ]; then
    echo "loongson" | sudo -S fuser -k /dev/video0 2>/dev/null || true
    sleep 1
fi

# 清理旧的 snap 文件
rm -f /tmp/camera_snap.jpg /tmp/camera_snap.tmp /tmp/mobile_camera_snap.jpg 2>/dev/null

ok "  旧进程已清理，资源已释放"

# ============================================================
# 1. 修复 X11 授权（QT 显示需要）
# ============================================================
echo ""
info "=============================================="
info "  Step 1: 修复 X11 显示授权"
info "=============================================="

export DISPLAY=:0
export QT_QPA_PLATFORM=xcb

SDDM_AUTH=$(ps aux | grep 'Xorg.*-auth' | grep -v grep | sed 's/.*-auth *//' | awk '{print $1}' | head -1)
if [ -n "$SDDM_AUTH" ] && [ -f "$SDDM_AUTH" ]; then
    sudo xauth -f "$SDDM_AUTH" extract - :0 2>/dev/null | xauth merge - 2>/dev/null && \
        ok "  X11 授权已修复 (SDDM)" || \
        warn "  X11 授权修复失败，尝试 xhost..."
else
    xhost +local: 2>/dev/null && \
        ok "  X11 授权已修复 (xhost)" || \
        warn "  X11 授权修复失败，QT 可能无法显示"
fi

# ============================================================
# 2. 启动 Qwen 大模型 (llama.cpp)
# ============================================================
echo ""
info "=============================================="
info "  Step 2: 启动 Qwen 大模型 (llama.cpp)"
info "=============================================="

LLAMA_STARTED=false

# 先尝试 systemd 服务
if systemctl is-active --quiet llama-server.service 2>/dev/null; then
    ok "  llama-server 已通过 systemd 运行"
    LLAMA_STARTED=true
elif curl -s http://127.0.0.1:${LLAMA_PORT}/health 2>/dev/null | grep -q "ok"; then
    ok "  llama-server 已在运行 (端口 ${LLAMA_PORT})"
    LLAMA_STARTED=true
elif [ -f "${LLAMA_BIN}" ] && [ -f "${LLAMA_MODEL}" ]; then
    info "  启动 llama-server..."
    nohup "${LLAMA_BIN}" \
        -m "${LLAMA_MODEL}" \
        --host 0.0.0.0 \
        --port ${LLAMA_PORT} \
        -c 2048 \
        -t 8 \
        -b 256 \
        --metrics \
        > "${LOG_DIR}/llama.log" 2>&1 &
    LLAMA_PID=$!
    sleep 8

    if kill -0 ${LLAMA_PID} 2>/dev/null; then
        ok "  llama-server 已启动 (PID: ${LLAMA_PID})"
        LLAMA_STARTED=true
    else
        err "  llama-server 启动失败，请检查日志: ${LOG_DIR}/llama.log"
    fi
else
    warn "  llama-server 或模型文件不存在，跳过"
    warn "    二进制: ${LLAMA_BIN}"
    warn "    模型:   ${LLAMA_MODEL}"
fi

if [ "${LLAMA_STARTED}" = true ]; then
    # 等待模型加载完成
    info "  等待模型加载..."
    for i in $(seq 1 20); do
        if curl -s http://127.0.0.1:${LLAMA_PORT}/health 2>/dev/null | grep -q "ok"; then
            ok "  Qwen2.5-0.5B 模型已就绪 (端口 ${LLAMA_PORT})"
            break
        fi
        sleep 2
    done
fi

# ============================================================
# 3. 检查 UVC 摄像头
# ============================================================
echo ""
info "=============================================="
info "  Step 3: 检查 UVC 摄像头"
info "=============================================="

if [ -e /dev/video0 ]; then
    CAM_INFO=$(v4l2-ctl --device=/dev/video0 --info 2>/dev/null | grep -i "Card\|Driver" | head -2 || echo "UVC Camera")
    ok "  摄像头 /dev/video0 就绪"
    echo "     ${CAM_INFO}"
else
    warn "  摄像头 /dev/video0 不存在，请检查 USB 连接"
fi

if [ -e /dev/video1 ]; then
    ok "  摄像头 /dev/video1 就绪 (备用)"
fi

# ============================================================
# 4. 启动 QT 桌面面板 (ElderGuard)
# ============================================================
echo ""
info "=============================================="
info "  Step 4: 启动 QT 桌面面板 (YOLOv8n 检测)"
info "=============================================="

if [ -f "${QT_BIN}" ]; then
    cd "${APP_DIR}"
    nohup "${QT_BIN}" > "${LOG_DIR}/qt.log" 2>&1 &
    QT_PID=$!
    sleep 4

    if kill -0 ${QT_PID} 2>/dev/null; then
        ok "  QT 面板已启动 (PID: ${QT_PID})"
        ok "  功能: 实时视频 + YOLOv8n 跌倒检测 + 姿态估计"

        # 等待 QT 写出摄像头 snap（供手机页面使用）
        info "  等待摄像头 snap..."
        for i in $(seq 1 15); do
            if [ -f /tmp/camera_snap.jpg ] && [ "$(stat -c%s /tmp/camera_snap.jpg 2>/dev/null || echo 0)" -gt 100 ]; then
                ok "  摄像头 snap 已就绪"
                break
            fi
            sleep 1
        done
    else
        err "  QT 面板启动失败，请检查日志: ${LOG_DIR}/qt.log"
        tail -5 "${LOG_DIR}/qt.log" 2>/dev/null
    fi
else
    err "  QT 程序不存在: ${QT_BIN}"
    warn "  请先编译 ElderGuard C++ 项目"
fi

# ============================================================
# 5. 启动手机网页服务
# ============================================================
echo ""
info "=============================================="
info "  Step 5: 启动手机网页服务"
info "=============================================="

if [ -f "${DASHBOARD_SCRIPT}" ]; then
    # 检查 pymysql 依赖
    python3 -c "import pymysql" 2>/dev/null || {
        info "  安装 pymysql..."
        pip3 install pymysql -q 2>/dev/null || true
    }

    cd "${APP_DIR}"
    nohup python3 "${DASHBOARD_SCRIPT}" > "${LOG_DIR}/dashboard.log" 2>&1 &
    DASH_PID=$!
    sleep 3

    if kill -0 ${DASH_PID} 2>/dev/null; then
        ok "  手机网页已启动 (PID: ${DASH_PID}, 端口 ${DASHBOARD_PORT})"

        # 验证服务
        sleep 1
        if curl -s http://127.0.0.1:${DASHBOARD_PORT}/ > /dev/null 2>&1; then
            ok "  网页服务验证通过"
        else
            warn "  网页服务可能未完全就绪，稍后重试"
        fi
    else
        err "  手机网页启动失败，请检查日志: ${LOG_DIR}/dashboard.log"
        tail -5 "${LOG_DIR}/dashboard.log" 2>/dev/null
    fi
else
    err "  手机网页脚本不存在: ${DASHBOARD_SCRIPT}"
fi

# ============================================================
# 6. 最终状态汇总
# ============================================================
IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "127.0.0.1")

echo ""
info "=============================================="
info "  🎉 ElderGuard 系统启动完成！"
info "=============================================="
echo ""
echo "  ${GREEN}📍 访问方式${NC}"
echo "  ┌─────────────────────────────────────────┐"
echo "  │  龙芯显示器:   QT 桌面面板（自动显示）   │"
echo "  │  手机浏览器:   http://${IP}:${DASHBOARD_PORT}        │"
echo "  │  AI 对话:      http://${IP}:${LLAMA_PORT}            │"
echo "  └─────────────────────────────────────────┘"
echo ""
echo "  ${BLUE}📊 运行状态${NC}"
echo "  ┌─────────────────────────────────────────┐"
echo "  │  QT 面板:      YOLOv8n 跌倒检测         │"
echo "  │  手机网页:     传感器 + 报警 + 监控     │"
echo "  │  UVC 摄像头:   /dev/video0              │"
echo "  │  YOLOv8n 模型: yolov8n_v3_416_fp32.onnx │"
echo "  │  Qwen 大模型:  qwen2.5-0.5b (llama.cpp) │"
echo "  │  日志目录:     ${LOG_DIR}                   │"
echo "  └─────────────────────────────────────────┘"
echo ""

info "当前运行进程:"
ps aux | grep -E 'ElderGuard|mobile_dashboard|llama-server' | grep -v grep | while read line; do
    echo "  • ${line}"
done || echo "  (部分进程信息省略)"

echo ""
info "常用命令:"
echo "  停止所有:  pkill -f 'ElderGuard|mobile_dashboard'"
echo "  查看日志:  tail -f ${LOG_DIR}/qt.log"
echo "  查看网页:  tail -f ${LOG_DIR}/dashboard.log"
echo "  重启脚本:  bash ${APP_DIR}/start_all.sh"
echo ""

exit 0
