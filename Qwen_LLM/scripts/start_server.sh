#!/bin/bash
# ============================================================
# start_server.sh - 启动 llama-server (OpenAI 兼容 API)
# ============================================================
# 启动后提供以下 API 端点:
#   POST /v1/chat/completions  - 对话补全 (Qt 应用调用)
#   POST /v1/completions       - 文本补全
#   GET  /v1/models            - 模型列表
#   GET  /health               - 健康检查
#
# Qt 应用通过 HTTP 调用:
#   POST http://localhost:8080/v1/chat/completions
#   Body: {"messages": [...], "stream": false}
# ============================================================

# ---------- 配置 ----------
MODEL_DIR="/opt/qwen-models"

# 默认使用 0.5B 模型 (可通过参数切换)
MODEL_NAME="${1:-Qwen2.5-0.5B-Instruct-Q4_K_M.gguf}"
MODEL_PATH="${MODEL_DIR}/${MODEL_NAME}"

# llama.cpp 二进制路径 (build_llama.sh 编译产物)
LLAMA_BIN_DIR="${LLAMA_BIN_DIR:-./llama.cpp-b8763/build/bin}"
LLAMA_SERVER="${LLAMA_BIN_DIR}/llama-server"

# 服务器配置
HOST="0.0.0.0"
PORT=8080

# 2K3000 优化参数
THREADS=8              # 2K3000 有 8 个 LA364E 核
CTX_SIZE=4096          # 上下文窗口 (0.5B模型建议4096)
BATCH_SIZE=512         # 批处理大小
N_GPU_LAYERS=0         # CPU-only (2K3000 的 LG200 GPGPU 暂不被 llama.cpp 支持)

# ---------- 检查 ----------
echo "========================================"
echo "  llama-server 启动脚本"
echo "  平台: 龙芯 2K3000 (LoongArch64)"
echo "  系统: Loongnix Desktop 20.7"
echo "========================================"

if [ ! -f "$MODEL_PATH" ]; then
    echo "错误: 模型文件不存在: $MODEL_PATH"
    echo "请先运行 ./download_model.sh"
    exit 1
fi

if [ ! -f "$LLAMA_SERVER" ]; then
    echo "错误: llama-server 不存在: $LLAMA_SERVER"
    echo "请先运行 ./build_llama.sh"
    echo "或设置 LLAMA_BIN_DIR 环境变量指向编译产物目录"
    exit 1
fi

echo ""
echo "  模型:     $MODEL_NAME"
echo "  路径:     $MODEL_PATH"
echo "  线程数:   $THREADS"
echo "  上下文:   $CTX_SIZE tokens"
echo "  监听:     ${HOST}:${PORT}"
echo ""

# ---------- 启动 ----------
# 关键参数说明:
#   -m  : 模型文件路径
#   -t  : CPU线程数 (2K3000 = 8核)
#   -c  : 上下文窗口大小
#   -b  : 逻辑批处理大小
#   -tb : 物理批处理大小 (减少首token延迟)
#   --host : 监听地址
#   --port : 监听端口
#   -np : 并行请求数 (内存允许时设为2-4)
#   --temp : 温度参数 (0.7 适合对话)
#   -sm : slot 管理模式 (一行一个会话)

exec "$LLAMA_SERVER" \
    -m "$MODEL_PATH" \
    -t "$THREADS" \
    -c "$CTX_SIZE" \
    -b "$BATCH_SIZE" \
    -tb 128 \
    --host "$HOST" \
    --port "$PORT" \
    -np 2 \
    --temp 0.7 \
    --top-p 0.8 \
    --repeat-penalty 1.1 \
    -sm row \
    --no-context-shift \
    2>&1

# ============================================================
# 启动后验证 (在另一个终端执行):
#   curl http://localhost:8080/health
#   curl http://localhost:8080/v1/chat/completions \
#     -H "Content-Type: application/json" \
#     -d '{"messages":[{"role":"user","content":"你好"}]}'
# ============================================================
