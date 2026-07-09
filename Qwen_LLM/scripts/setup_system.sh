#!/bin/bash
# ============================================================
# setup_system.sh - Loongnix 20.7 系统环境准备脚本
# ============================================================
# 目标平台: 龙芯 2K3000 (LoongArch64)
# 操作系统: Loongnix Desktop 20.7 (Debian-based, apt)
#
# 功能:
#   1. 配置软件源
#   2. 安装编译工具链 (gcc, g++, cmake, make)
#   3. 安装 MariaDB 数据库
#   4. 安装 Qt5 开发包
#   5. 启动并配置数据库服务
#
# 用法:
#   chmod +x setup_system.sh
#   ./setup_system.sh
# ============================================================

set -e

echo "============================================"
echo "  Loongnix 20.7 系统环境准备"
echo "  平台: 龙芯 2K3000 (LoongArch64)"
echo "============================================"
echo ""

# ---------- 0. 确认 root / sudo ----------
if [ "$EUID" -ne 0 ]; then
    echo "请使用 sudo 运行此脚本: sudo ./setup_system.sh"
    exit 1
fi

# ---------- 1. 配置软件源 ----------
echo "[1/7] 配置 Loongnix 软件源..."

SOURCES_LIST="/etc/apt/sources.list"

# 备份原文件
if [ ! -f "${SOURCES_LIST}.bak" ]; then
    cp "$SOURCES_LIST" "${SOURCES_LIST}.bak"
    echo "  原文件已备份: ${SOURCES_LIST}.bak"
fi

# 写入 Loongnix 官方源
cat > "$SOURCES_LIST" << 'EOF'
# Loongnix Desktop 20 官方源 (DaoXiangHu-stable)
deb http://pkg.loongnix.cn/loongnix DaoXiangHu-stable main contrib non-free
deb-src http://pkg.loongnix.cn/loongnix DaoXiangHu-stable main contrib non-free
EOF

echo "  软件源已配置"
echo ""

# ---------- 2. 更新软件包列表 ----------
echo "[2/7] 更新软件包列表..."
apt-get update -y
echo "  软件包列表已更新"
echo ""

# ---------- 3. 安装编译工具链 ----------
echo "[3/7] 安装编译工具链..."
apt-get install -y \
    gcc \
    g++ \
    make \
    cmake \
    pkg-config \
    wget \
    curl \
    git \
    ca-certificates

echo "  编译工具链安装完成:"
echo "    GCC:  $(gcc -dumpversion 2>/dev/null || echo 'unknown')"
echo "    G++:  $(g++ -dumpversion 2>/dev/null || echo 'unknown')"
echo "    CMake: $(cmake --version 2>/dev/null | head -1 || echo 'unknown')"
echo ""

# ---------- 4. 安装 MariaDB (MySQL 兼容) ----------
echo "[4/7] 安装 MariaDB 数据库..."
apt-get install -y \
    mariadb-server \
    mariadb-client \
    libmariadb-dev \
    libmariadb-dev-compat

echo "  MariaDB 安装完成"
echo ""

# ---------- 5. 安装 Qt5 开发包 ----------
echo "[5/7] 安装 Qt5 开发包..."
apt-get install -y \
    qtbase5-dev \
    qt5-qmake \
    qttools5-dev \
    libqt5sql5-mysql \
    libqt5sql5 \
    libqt5network5

echo "  Qt5 开发包安装完成"
# 检查 Qt5 版本
QMAKE_PATH=$(which qmake-qt5 2>/dev/null || which qmake 2>/dev/null || echo "")
if [ -n "$QMAKE_PATH" ]; then
    echo "    qmake: $($QMAKE_PATH --version 2>/dev/null | head -1 || echo 'unknown')"
fi
echo ""

# ---------- 6. 启动 MariaDB 服务 ----------
echo "[6/7] 启动 MariaDB 服务..."

# Loongnix 20 使用 systemd 管理服务
if command -v systemctl &>/dev/null; then
    systemctl enable mariadb
    systemctl start mariadb
    echo "  MariaDB 服务已启动 (systemd)"
    systemctl status mariadb --no-pager 2>/dev/null | head -5 || true
else
    # 回退: 使用 service 命令
    service mysql start 2>/dev/null || service mariadb start 2>/dev/null || true
    echo "  MariaDB 服务已启动 (service)"
fi

# 安全初始化 (设置 root 密码)
echo ""
echo "  提示: MariaDB root 用户默认无密码"
echo "  建议执行安全初始化: mysql_secure_installation"
echo ""

# ---------- 7. 验证安装 ----------
echo "[7/7] 验证安装结果..."
echo ""

echo "  === 编译工具 ==="
gcc --version | head -1
g++ --version | head -1
cmake --version | head -1
make --version | head -1

echo ""
echo "  === 数据库 ==="
mysql --version 2>/dev/null || mariadb --version 2>/dev/null || echo "  (mysql 客户端未找到)"

echo ""
echo "  === Qt5 ==="
if [ -n "$QMAKE_PATH" ]; then
    $QMAKE_PATH --version | head -1
else
    echo "  (qmake 未找到，请检查 qtbase5-dev 是否安装成功)"
fi

echo ""
echo "  === MariaDB 服务状态 ==="
if command -v systemctl &>/dev/null; then
    systemctl is-active mariadb 2>/dev/null && echo "  MariaDB: 运行中" || echo "  MariaDB: 未运行"
else
    service mysql status 2>/dev/null || service mariadb status 2>/dev/null || true
fi

echo ""
echo "============================================"
echo "  系统环境准备完成!"
echo ""
echo "  下一步操作:"
echo "    1. 初始化数据库: mysql -u root < setup_mysql.sql"
echo "    2. 编译 llama.cpp: ./build_llama.sh"
echo "    3. 下载模型: ./download_model.sh"
echo "    4. 启动服务: ./start_server.sh"
echo "    5. 编译Qt应用: cd qt-app && mkdir build && cd build && cmake .. && make -j8"
echo "============================================"
