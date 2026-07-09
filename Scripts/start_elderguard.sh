#!/bin/bash
# ============================================================
# ElderGuard 一键启动脚本
# 目标：龙芯 2K3000 (loongson)
# 部署路径：/home/loongson/Desktop/start_elderguard.sh
# 功能：启动 QT 面板 + 手机页面 + llama-server + 健康分析
# v2: 摄像头双通道 - QT写snap + mobile_dashboard独立ffmpeg
# ============================================================

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 配置
HOME_DIR="/home/loongson"
QT_DIR="${HOME_DIR}/Desktop/ElderGuard"
QT_BIN="${QT_DIR}/ElderGuard"
SCRIPT_DIR="${HOME_DIR}/ElderGuard/scripts"
LOG_DIR="/tmp/elderguard"
LOG_FILE="${LOG_DIR}/start_elderguard.log"

DASHBOARD_PORT=5000
LLAMA_PORT=8080

# 模块开关
START_QT=true
START_LLAMA=true
START_DASHBOARD=true

mkdir -p "${LOG_DIR}"

echo() { builtin echo -e "$@"; }

log() {
    local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $1"
    echo "${msg}" >> "${LOG_FILE}"
}

info() { echo "${BLUE}[INFO]${NC} $1"; log "[INFO] $1"; }
ok()   { echo "${GREEN}[OK]${NC} $1"; log "[OK] $1"; }
warn() { echo "${YELLOW}[WARN]${NC} $1"; log "[WARN] $1"; }
err()  { echo "${RED}[ERR]${NC} $1"; log "[ERR] $1"; }

# ============================================================
# 0. 清理环境 + 释放摄像头
# ============================================================
info "[0/4] 清理旧进程 & 释放摄像头..."
# 停止所有可能占用摄像头的进程
pkill -f "ElderGuard" 2>/dev/null || true
pkill -f "mobile_dashboard" 2>/dev/null || true
pkill -f "ffmpeg.*video0" 2>/dev/null || true
sleep 2

# 强制释放摄像头设备
if [ -e /dev/video0 ]; then
    echo "loongson" | sudo -S fuser -k /dev/video0 2>/dev/null || true
    sleep 1
fi

# 清理旧的 snap 文件，避免读到过期数据
rm -f /tmp/camera_snap.jpg /tmp/camera_snap.tmp /tmp/mobile_camera_snap.jpg 2>/dev/null

ok "  环境已清理"

# ============================================================
# 1. 检查/启动 llama-server
# ============================================================
if [ "${START_LLAMA}" = true ]; then
    info "[1/4] 检查 llama-server..."
    if ! curl -s http://127.0.0.1:${LLAMA_PORT}/health > /dev/null 2>&1; then
        info "  llama-server 未运行，尝试 systemctl 启动..."
        sudo systemctl start llama-server.service 2>/dev/null || true
        sleep 8
    fi
    if curl -s http://127.0.0.1:${LLAMA_PORT}/health > /dev/null 2>&1; then
        ok "  llama-server 正常 (端口 ${LLAMA_PORT})"
    else
        warn "  llama-server 未就绪，尝试手动启动..."
        if [ -f "${HOME_DIR}/qwen-loongson-deploy/bin/llama-server" ]; then
            nohup ${HOME_DIR}/qwen-loongson-deploy/bin/llama-server \
                -m ${HOME_DIR}/qwen-loongson-deploy/models/qwen2.5-0.5b-instruct-q4_k_m.gguf \
                -c 2048 -t 8 --port ${LLAMA_PORT} > /tmp/llama.log 2>&1 &
            sleep 5
            curl -s http://127.0.0.1:${LLAMA_PORT}/health > /dev/null 2>&1 && \
                ok "  llama-server 已手动启动" || \
                warn "  llama-server 启动失败，QT AI对话可能不可用"
        else
            warn "  llama-server 二进制不存在，跳过"
        fi
    fi
fi

# ============================================================
# 2. 修复 X11 授权
# ============================================================
info "[2/4] 修复 X11 授权..."
SDDM_AUTH=$(ps aux | grep 'Xorg.*-auth' | grep -v grep | sed 's/.*-auth *//' | awk '{print $1}' | head -1)
if [ -n "$SDDM_AUTH" ] && [ -f "$SDDM_AUTH" ]; then
    sudo xauth -f "$SDDM_AUTH" extract - :0 2>/dev/null | xauth merge - 2>/dev/null
    ok "  X11 授权已修复 (SDDM)"
else
    xhost +local: 2>/dev/null
    ok "  X11 授权已修复 (xhost)"
fi

# ============================================================
# 3. 启动 QT 面板 (ElderGuard) - 先启动，因为它独占摄像头
# ============================================================
if [ "${START_QT}" = true ]; then
    info "[3/4] 启动 QT 面板 (ElderGuard)..."

    if [ -f "${QT_BIN}" ]; then
        export DISPLAY=:0
        cd "${QT_DIR}"
        nohup ./ElderGuard > "${LOG_DIR}/elderguard_qt.log" 2>&1 &
        sleep 4
        
        if pgrep -f "ElderGuard" > /dev/null; then
            QT_PID=$(pgrep -f "ElderGuard")
            ok "  QT 面板已启动 (PID: ${QT_PID})"
            # 等待 QT 写出第一帧 camera_snap.jpg
            for i in $(seq 1 10); do
                if [ -f /tmp/camera_snap.jpg ] && [ "$(stat -c%s /tmp/camera_snap.jpg 2>/dev/null || echo 0)" -gt 100 ]; then
                    ok "  QT 摄像头 snap 已就绪"
                    break
                fi
                sleep 1
            done
        else
            err "  QT 面板启动失败，请检查日志: ${LOG_DIR}/elderguard_qt.log"
        fi
    else
        err "  QT 程序不存在: ${QT_BIN}"
    fi
fi

# ============================================================
# 4. 启动手机页面服务 (mobile_dashboard.py)
# ============================================================
if [ "${START_DASHBOARD}" = true ]; then
    info "[4/4] 启动手机页面服务 (mobile_dashboard.py)..."

    if [ -f "${SCRIPT_DIR}/mobile_dashboard.py" ]; then
        # 检查 pymysql
        python3 -c "import pymysql" 2>/dev/null || {
            warn "  pymysql 未安装，正在安装..."
            python3 -m pip install pymysql -q 2>/dev/null || pip3 install pymysql -q 2>/dev/null
        }
        
        cd "${SCRIPT_DIR}"
        nohup python3 mobile_dashboard.py > "${LOG_DIR}/mobile_dashboard.log" 2>&1 &
        sleep 3
        
        if pgrep -f "mobile_dashboard.py" > /dev/null; then
            ok "  手机页面已启动 (端口 ${DASHBOARD_PORT})"
            # 检查摄像头状态
            sleep 2
            CAM_STATUS=$(curl -s http://127.0.0.1:${DASHBOARD_PORT}/api/camera/status 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('source','?'))" 2>/dev/null)
            ok "  摄像头来源: ${CAM_STATUS:-未知}"
        else
            err "  手机页面启动失败，请检查日志: ${LOG_DIR}/mobile_dashboard.log"
        fi
    else
        err "  mobile_dashboard.py 不存在: ${SCRIPT_DIR}/mobile_dashboard.py"
    fi
fi

# ============================================================
# 最终状态汇总
# ============================================================
IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "127.0.0.1")

echo ""
info "=============================================="
info "  ElderGuard 启动完成"
info "  - QT 面板:   显示器 :0"
info "  - 手机页面:  http://${IP}:${DASHBOARD_PORT}"
info "  - AI 服务:   http://127.0.0.1:${LLAMA_PORT}"
info "  - 日志目录:  ${LOG_DIR}"
info "  - 摄像头:    双通道 (QT + mobile ffmpeg)"
info "=============================================="
echo ""

info "当前运行进程:"
ps aux | grep -E 'ElderGuard|mobile_dashboard' | grep -v grep || warn "  无相关进程"

exit 0
