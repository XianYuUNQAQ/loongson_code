# ============================================================
# CMakeLists.txt - Qt 应用构建配置 (龙芯 LoongArch64)
# ============================================================
# 依赖:
#   - Qt5 >= 5.15 (Widgets, Network, Sql)
#   - CMake >= 3.16
#   - C++17 编译器
#
# 构建:
#   mkdir build && cd build
#   cmake ..
#   make -j$(nproc)
# ============================================================

cmake_minimum_required(VERSION 3.16)
project(QwenDataAnalyzer VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)

# ---------- 查找 Qt5 ----------
find_package(Qt5 REQUIRED COMPONENTS Widgets Network Sql)

# ---------- 编译选项 ----------
# 龙芯 LA364E 优化: 启用 LSX/LASX 向量指令
add_compile_options(-O2 -march=loongarch64)

# ---------- 源文件 ----------
set(SOURCES
    main.cpp
    chatwindow.cpp
    llmclient.cpp
    dbmanager.cpp
    dataanalyzer.cpp
)

set(HEADERS
    chatwindow.h
    llmclient.h
    dbmanager.h
    dataanalyzer.h
)

# ---------- 可执行文件 ----------
add_executable(qwen-analyzer ${SOURCES} ${HEADERS})

target_link_libraries(qwen-analyzer PRIVATE
    Qt5::Widgets
    Qt5::Network
    Qt5::Sql
)

# ---------- 安装 ----------
install(TARGETS qwen-analyzer DESTINATION bin)
