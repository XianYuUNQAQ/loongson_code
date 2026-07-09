#!/bin/bash
# ============================================================
# ElderGuard 独居老人智慧守护系统 v1.0 启动脚本
# 目标：龙芯 2K3000 (loongson)
# 部署路径：/home/loongson/Desktop/start_elderguard_yolo.sh
# 功能：QT 面板 + YOLOv8n-pose 跌倒检测 + 体征仪表盘 + 报警
# UI布局：左(视频+仪表盘) | 中(折线图) | 右(报警+AI+设置)
# 注意：与 start_elderguard.sh 独立共存，互不影响
# ============================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 配置
HOME_DIR="/home/loongson"
YOLO_DIR="${HOME_DIR}/Desktop/elderguard_qt_yolo"
YOLO_SCRIPT="${YOLO_DIR}/elderguard_qt.py"
VENV_DIR="${YOLO_DIR}/venv"
LOG_DIR="/tmp/elderguard"
LOG_FILE="${LOG_DIR}/yolo_elderguard.log"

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

echo ""
info "=============================================="
info "  ElderGuard YOLOv8n 跌倒检测"
info "  启动时间: $(date '+%Y-%m-%d %H:%M:%S')"
info "=============================================="
echo ""

# ============================================================
# 0. 环境检查
# ============================================================
info "[0/5] 环境检查..."

# 检查 Python3
if ! command -v python3 &> /dev/null; then
    err "  Python3 未安装，请先安装 Python 3.8+"
    exit 1
fi
PYTHON_VER=$(python3 --version 2>&1)
ok "  Python: ${PYTHON_VER}"

# 检查 QT 库
if ! python3 -c "from PyQt5.QtWidgets import QApplication" 2>/dev/null; then
    warn "  PyQt5 未安装，将在后续步骤安装"
fi

# 检查摄像头
if [ -e /dev/video0 ]; then
    ok "  摄像头 /dev/video0 可用"
else
    warn "  摄像头 /dev/video0 不存在，将尝试使用默认设备"
fi

# ============================================================
# 1. 修复 X11 授权（QT 显示需要）
# ============================================================
info "[1/5] 修复 X11 授权..."
SDDM_AUTH=$(ps aux | grep 'Xorg.*-auth' | grep -v grep | sed 's/.*-auth *//' | awk '{print $1}' | head -1)
if [ -n "$SDDM_AUTH" ] && [ -f "$SDDM_AUTH" ]; then
    sudo xauth -f "$SDDM_AUTH" extract - :0 2>/dev/null | xauth merge - 2>/dev/null
    ok "  X11 授权已修复 (SDDM)"
else
    xhost +local: 2>/dev/null
    ok "  X11 授权已修复 (xhost)"
fi

# ============================================================
# 2. 创建/激活 Python 虚拟环境
# ============================================================
info "[2/5] 准备 Python 虚拟环境..."

if [ ! -d "${VENV_DIR}" ]; then
    info "  创建虚拟环境 ${VENV_DIR}..."
    python3 -m venv "${VENV_DIR}" 2>/dev/null || {
        warn "  venv 创建失败，使用系统 Python"
        VENV_DIR=""
    }
fi

if [ -n "${VENV_DIR}" ] && [ -f "${VENV_DIR}/bin/activate" ]; then
    source "${VENV_DIR}/bin/activate"
    ok "  虚拟环境已激活"
    PYTHON="${VENV_DIR}/bin/python3"
    PIP="${VENV_DIR}/bin/pip3"
else
    warn "  使用系统 Python"
    PYTHON="python3"
    PIP="pip3"
fi

# ============================================================
# 3. 安装依赖
# ============================================================
info "[3/5] 安装 Python 依赖..."

# 龙芯架构 pip 源可能较慢，使用国内镜像
PIP_MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"

install_pkg() {
    local pkg=$1
    if ! ${PYTHON} -c "import ${pkg}" 2>/dev/null; then
        info "  安装 ${pkg}..."
        ${PIP} install "${pkg}" -i "${PIP_MIRROR}" -q 2>/dev/null || \
        ${PIP} install "${pkg}" -q 2>/dev/null || \
        warn "  ${pkg} 安装失败，尝试继续..."
    else
        ok "  ${pkg} 已安装"
    fi
}

# 基础依赖
install_pkg "numpy"
install_pkg "cv2"        # opencv-python (import cv2)
install_pkg "PyQt5"

# YOLO 核心依赖
install_pkg "ultralytics"

# PyTorch（龙芯可能没有官方预编译包，尝试安装）
if ! ${PYTHON} -c "import torch" 2>/dev/null; then
    warn "  PyTorch 未安装，尝试安装..."
    ${PIP} install torch --index-url https://download.pytorch.org/whl/cpu -q 2>/dev/null || \
    ${PIP} install torch -q 2>/dev/null || \
    warn "  PyTorch 安装失败，YOLO 推理将不可用"
else
    ok "  PyTorch 已安装"
fi

# ============================================================
# 4. 下载 YOLOv8n-pose 模型 (ONNX 格式优先)
# ============================================================
info "[4/5] 检查 YOLO 模型..."

ONNX_FILE="${YOLO_DIR}/yolov8n-pose.onnx"
PT_FILE="${YOLO_DIR}/yolov8n-pose.pt"

# ONNX 模型优先（OpenCV DNN 推理，无需 PyTorch）
if [ -f "${ONNX_FILE}" ]; then
    ok "  ONNX 模型已存在: ${ONNX_FILE} ($(du -h "${ONNX_FILE}" | cut -f1))"
elif [ -f "${PT_FILE}" ]; then
    ok "  PT 模型已存在: ${PT_FILE} ($(du -h "${PT_FILE}" | cut -f1))"
else
    warn "  模型文件不存在，尝试在后台下载..."
    # 后台下载 PT 模型（可在 PC 上转换为 ONNX）
    (cd "${YOLO_DIR}" && wget -q --timeout=60 \
        "https://github.com/ultralytics/assets/releases/download/v8.1.0/yolov8n-pose.pt" \
        -O yolov8n-pose.pt 2>/dev/null && \
        ok "  PT 模型下载成功" && \
        # 尝试转换为 ONNX
        ${PYTHON} -c "
import cv2, os
pt='${YOLO_DIR}/yolov8n-pose.pt'
try:
    from ultralytics import YOLO
    m=YOLO(pt)
    m.export(format='onnx', imgsz=320, opset=12, simplify=True)
    print('ONNX export OK')
except Exception as e:
    print('ONNX export failed:', e)
" 2>/dev/null) &
    info "  模型正在后台下载，应用将以纯摄像头模式启动"
    info "  ONNX 模型准备就绪后，重启应用即可启用 AI 检测"
fi

# ============================================================
# 5. 启动 YOLOv8n QT 应用
# ============================================================
info "[5/5] 启动 YOLOv8n 跌倒检测 QT 应用..."

if [ ! -f "${YOLO_SCRIPT}" ]; then
    err "  QT 脚本不存在: ${YOLO_SCRIPT}"
    err "  请先将 elderguard_qt.py 部署到 ${YOLO_DIR}/"
    exit 1
fi

# 停止旧进程
pkill -f "elderguard_qt.py" 2>/dev/null || true
sleep 1

export DISPLAY=:0
export QT_QPA_PLATFORM=xcb

cd "${YOLO_DIR}"

# 后台启动
nohup ${PYTHON} elderguard_qt.py > "${LOG_DIR}/yolo_qt.log" 2>&1 &
YOLO_PID=$!
sleep 5

# 验证启动
if kill -0 ${YOLO_PID} 2>/dev/null; then
    ok "  YOLOv8n QT 应用已启动 (PID: ${YOLO_PID})"
else
    err "  YOLOv8n QT 应用启动失败"
    err "  请检查日志: ${LOG_DIR}/yolo_qt.log"
    tail -20 "${LOG_DIR}/yolo_qt.log" 2>/dev/null
    exit 1
fi

# ============================================================
# 最终状态汇总
# ============================================================
echo ""
info "=============================================="
info "  ElderGuard YOLOv8n 启动完成"
info "  - QT 面板:    显示器 :0"
info "  - 检测模型:   YOLOv8n-pose"
info "  - 日志目录:   ${LOG_DIR}"
info "  - 进程 PID:   ${YOLO_PID}"
info "  - 工作目录:   ${YOLO_DIR}"
info "=============================================="
echo ""
info "运行状态:"
ps aux | grep "elderguard_qt.py" | grep -v grep || warn "  进程未找到"

echo ""
info "提示:"
info "  停止: pkill -f elderguard_qt.py"
info "  日志: tail -f ${LOG_DIR}/yolo_qt.log"
info "  状态: ps aux | grep elderguard_qt"
echo ""

exit 0
