#!/bin/bash
# ============================================================
# build_llama.sh - 在龙芯2K3000 (LoongArch64) 上编译 llama.cpp
# ============================================================
# 前提条件:
#   - 操作系统: Loongnix Desktop 20.7 (Debian-based, apt)
#   - 已运行 setup_system.sh 安装编译依赖
#   - GCC >= 8.3, G++, CMake >= 3.16, make, wget
#
# 用法:
#   chmod +x build_llama.sh
#   ./build_llama.sh
#   ./build_llama.sh --install  # 编译后安装到 /opt/llama.cpp
# ============================================================

set -e

LLAMA_VERSION="b8763"
LLAMA_DIR="llama.cpp-${LLAMA_VERSION}"
LLAMA_TARBALL="llama.cpp-${LLAMA_VERSION}.tar.gz"
INSTALL_DIR="/opt/llama.cpp"

echo "========================================"
echo "  llama.cpp LoongArch 编译脚本"
echo "  目标平台: 龙芯 2K3000 (LA364E / LoongArch64)"
echo "  操作系统: Loongnix Desktop 20.7"
echo "  版本: ${LLAMA_VERSION}"
echo "========================================"

# ---------- 1. 检查依赖 ----------
echo ""
echo "[1/6] 检查编译依赖..."
for cmd in gcc g++ cmake make wget; do
    if ! command -v $cmd &>/dev/null; then
        echo "  错误: 未找到 $cmd"
        echo "  请先运行: sudo ./setup_system.sh"
        echo "  或手动安装: sudo apt-get install gcc g++ cmake make wget"
        exit 1
    fi
done
echo "  GCC 版本:  $(gcc -dumpversion)"
echo "  G++ 版本:  $(g++ -dumpversion)"
echo "  CMake 版本: $(cmake --version | head -1)"

# ---------- 2. 下载源码 ----------
echo ""
echo "[2/6] 下载 llama.cpp 源码 (版本 ${LLAMA_VERSION})..."
if [ -d "$LLAMA_DIR" ]; then
    echo "  目录已存在，跳过下载"
else
    echo "  正在下载..."
    wget -q --show-progress "https://github.com/ggml-org/llama.cpp/archive/refs/tags/${LLAMA_VERSION}.tar.gz" -O "$LLAMA_TARBALL"
    tar xzf "$LLAMA_TARBALL"
    echo "  下载完成"
fi

cd "$LLAMA_DIR"

# ---------- 3. 修复 GCC < 9 的 std::filesystem 链接问题 ----------
# Loongnix 20 基于 Debian 10 (DaoXiangHu), 自带 GCC 8.3
# GCC < 9 需要显式链接 stdc++fs 库
echo ""
echo "[3/6] 检查 GCC std::filesystem 兼容性..."

GCC_VERSION=$(gcc -dumpversion | cut -d. -f1)
echo "  检测到 GCC 主版本: ${GCC_VERSION}"

if [ "$GCC_VERSION" -lt 9 ]; then
    echo "  GCC < 9, 需要链接 stdc++fs"

    CMAKE_FILE="CMakeLists.txt"
    PATCH_MARKER="# LoongArch GCC<9 std::filesystem fix"

    if ! grep -q "$PATCH_MARKER" "$CMAKE_FILE"; then
        # 在 add_subdirectory(ggml) 之后插入修复代码
        sed -i '/add_subdirectory(ggml)/a\
\
    '"$PATCH_MARKER"'\
    if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU" AND CMAKE_CXX_COMPILER_VERSION VERSION_LESS "9.0")\
        message(STATUS "Linking stdc++fs to ggml targets for GCC < 9.0 (LoongArch)")\
        foreach(target IN ITEMS ggml ggml-base ggml-cpu)\
            if(TARGET ${target})\
                target_link_libraries(${target} PUBLIC stdc++fs)\
            endif()\
        endforeach()\
    endif()' "$CMAKE_FILE"
        echo "  补丁已应用"
    else
        echo "  补丁已存在，跳过"
    fi
else
    echo "  GCC >= 9, 无需 stdc++fs 补丁"
fi

# ---------- 4. 配置 CMake ----------
echo ""
echo "[4/6] 配置 CMake (纯CPU模式, 无GPU加速)..."
mkdir -p build
cd build
rm -rf *

# 龙芯2K3000 关键编译参数:
#   - GGML_NATIVE=ON: 自动检测 LA364E 的 LSX/LASX 向量指令
#   - LLAMA_CURL=OFF: 避免curl依赖问题
#   - GGML_BLAS=OFF: 龙芯平台暂无优化BLAS库
#   - 线程数设为8 (2K3000有8个LA364E核)
cmake .. \
    -DCMAKE_BUILD_TYPE=Release \
    -DGGML_NATIVE=ON \
    -DGGML_BLAS=OFF \
    -DGGML_CUDA=OFF \
    -DGGML_METAL=OFF \
    -DGGML_VULKAN=OFF \
    -DLLAMA_CURL=OFF \
    -DLLAMA_BUILD_TESTS=OFF \
    -DLLAMA_BUILD_EXAMPLES=ON \
    -DLLAMA_BUILD_SERVER=ON

echo "  CMake 配置完成"

# ---------- 5. 编译 ----------
echo ""
echo "[5/6] 编译中 (使用 $(nproc) 线程)..."
echo "  预计耗时 10-30 分钟..."
make -j$(nproc)

echo "  编译完成"

# ---------- 6. 验证 ----------
echo ""
echo "[6/6] 验证编译结果..."
echo ""
echo "  --- llama-server ---"
./bin/llama-server --version 2>&1 || echo "  (版本参数不可用，尝试 -h)"
echo ""
echo "  --- llama-cli ---"
./bin/llama-cli --version 2>&1 || echo "  (版本参数不可用，尝试 -h)"

echo ""
echo "========================================"
echo "  编译成功!"
echo "  二进制位置: $(pwd)/bin/"
echo "  - llama-server: $(pwd)/bin/llama-server"
echo "  - llama-cli:    $(pwd)/bin/llama-cli"
echo ""
echo "  下一步: 运行 ./download_model.sh 下载模型"
echo "========================================"

# 可选: 安装到系统路径
if [ "$1" = "--install" ]; then
    echo ""
    echo "  安装到 ${INSTALL_DIR}..."
    mkdir -p "$INSTALL_DIR"
    cp -r bin/ "$INSTALL_DIR/"
    echo "  安装完成: ${INSTALL_DIR}/bin/llama-server"
fi
