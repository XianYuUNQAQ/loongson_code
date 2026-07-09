#!/bin/bash
# ============================================================
# download_model.sh - 下载 Qwen GGUF 量化模型
# ============================================================
# 模型选择说明:
#   - Qwen2.5-0.5B-Instruct Q4_K_M  ~400MB  推荐首选 (推理快, 适合实时对话)
#   - Qwen2.5-1.5B-Instruct Q4_K_M  ~1.0GB  备选 (质量更好, 速度较慢)
#   - Qwen2.5-0.5B-Instruct Q5_K_M  ~500MB  精度略高
#
# 2K3000 性能预估 (基于3A5000基准推算):
#   - 0.5B Q4_K_M: 约 5-8 tokens/s (可接受实时对话)
#   - 1.5B Q4_K_M: 约 2-4 tokens/s (略慢但可用)
# ============================================================

set -e

MODEL_DIR="/opt/qwen-models"
MODEL_NAME="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"
MODEL_URL="https://modelscope.cn/models/qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/master/${MODEL_NAME}"
# 备用镜像 (HuggingFace):
# MODEL_URL="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/${MODEL_NAME}"

ALT_MODEL_NAME="Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"
ALT_MODEL_URL="https://modelscope.cn/models/qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/${ALT_MODEL_NAME}"

echo "========================================"
echo "  Qwen GGUF 模型下载"
echo "  目标平台: 龙芯 2K3000"
echo "========================================"

# 创建模型目录
sudo mkdir -p "$MODEL_DIR"
sudo chown $(whoami) "$MODEL_DIR"

# ---------- 下载主模型 ----------
echo ""
echo "[1/2] 下载主模型: ${MODEL_NAME}"
echo "  大小: ~400MB"
echo "  来源: ModelScope"

MODEL_PATH="${MODEL_DIR}/${MODEL_NAME}"

if [ -f "$MODEL_PATH" ]; then
    echo "  模型已存在，跳过下载"
    echo "  路径: $MODEL_PATH"
else
    echo "  下载中..."
    wget -c "$MODEL_URL" -O "$MODEL_PATH" --progress=bar:force
    echo "  下载完成: $MODEL_PATH"
fi

# 验证文件大小
FILE_SIZE=$(stat -c%s "$MODEL_PATH" 2>/dev/null || stat -f%z "$MODEL_PATH" 2>/dev/null || echo 0)
echo "  文件大小: $((FILE_SIZE / 1024 / 1024)) MB"

# ---------- 询问是否下载备选模型 ----------
echo ""
echo "[2/2] 是否下载备选模型 (1.5B, 质量更好但较慢)?"
echo "  备选模型: ${ALT_MODEL_NAME} (~1.0GB)"
read -p "  下载? [y/N]: " DOWNLOAD_ALT

if [[ "$DOWNLOAD_ALT" =~ ^[Yy]$ ]]; then
    ALT_MODEL_PATH="${MODEL_DIR}/${ALT_MODEL_NAME}"
    if [ -f "$ALT_MODEL_PATH" ]; then
        echo "  备选模型已存在，跳过下载"
    else
        echo "  下载备选模型..."
        wget -c "$ALT_MODEL_URL" -O "$ALT_MODEL_PATH" --progress=bar:force
        echo "  下载完成: $ALT_MODEL_PATH"
    fi
fi

# ---------- 完成 ----------
echo ""
echo "========================================"
echo "  模型下载完成!"
echo "  模型目录: ${MODEL_DIR}"
echo "  ls -lh ${MODEL_DIR}"
echo ""
echo "  主模型:   ${MODEL_NAME}"
echo "  启动命令: ./start_server.sh"
echo "========================================"
ls -lh "$MODEL_DIR"
