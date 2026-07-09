# -*- coding: utf-8 -*-
"""
ElderGuard v3 一键部署脚本 -> 龙芯2K3000
部署内容: mobile_dashboard_v3.py（自动拨号版）
目标: 192.168.1.103 (loongson/loongson)

用法: python deploy_to_2k3000.py
"""

import paramiko
import os
import time
import sys

HOST = "192.168.1.103"
USER = "loongson"
PASS = "loongson"
PORT = 22

# 源文件路径
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
# 目标路径 - 与原有系统一致
TARGET_DIR = "/home/loongson/ElderGuard/scripts"

# 需要部署的文件列表: (本地文件名, 远程文件名)
FILES_TO_DEPLOY = [
    ("mobile_dashboard_v3.py", "mobile_dashboard.py"),  # v3 替换原 v2
]


def log(msg):
    line = msg + "\n"
    log_file = os.path.join(SRC_DIR, "deploy.log")
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(line)
    sys.stderr.write(line)


def ssh_exec(ssh, cmd, desc=""):
    label = f"[{desc}]" if desc else ""
    log(f"{label} >>> {cmd}")
    _, stdout, stderr = ssh.exec_command(cmd)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    if out.strip():
        log(f"{label} stdout: {out.strip()}")
    if err.strip():
        log(f"{label} stderr: {err.strip()}")
    return out, err


def main():
    # 初始化日志
    log_file = os.path.join(SRC_DIR, "deploy.log")
    with open(log_file, "w", encoding="utf-8") as f:
        f.write("=== ElderGuard v3 Deploy Started ===\n")

    log("=" * 60)
    log("  ElderGuard v3 自动拨号版部署 -> 龙芯2K3000")
    log(f"  目标: {USER}@{HOST}:{PORT}")
    log(f"  时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    log("=" * 60)

    # Step 1: 检查本地文件
    log("\n[Step 1] 检查本地文件...")
    missing = []
    for local_name, _ in FILES_TO_DEPLOY:
        path = os.path.join(SRC_DIR, local_name)
        if os.path.exists(path):
            log(f"  [OK] {local_name} ({os.path.getsize(path)} bytes)")
        else:
            log(f"  [MISS] {local_name} 未找到!")
            missing.append(local_name)
    if missing:
        log(f"  [FAIL] 缺少文件: {missing}")
        return

    # Step 2: SSH 连接
    log("\n[Step 2] SSH 连接...")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        ssh.connect(HOST, port=PORT, username=USER, password=PASS, timeout=10)
        log("  [OK] SSH 连接成功")
    except Exception as e:
        log(f"  [FAIL] SSH 连接失败: {e}")
        return

    try:
        # Step 3: 检查目标目录
        log("\n[Step 3] 确保目标目录存在...")
        ssh_exec(ssh, f"mkdir -p {TARGET_DIR}", "mkdir")

        # Step 4: 停止旧版 mobile_dashboard 服务
        log("\n[Step 4] 停止旧版服务...")
        ssh_exec(ssh, "pkill -f mobile_dashboard.py 2>/dev/null; sleep 1; echo 'stopped'", "stop dashboard")
        time.sleep(2)

        # Step 5: SFTP 上传文件
        log("\n[Step 5] 上传文件...")
        sftp = ssh.open_sftp()
        for local_name, remote_name in FILES_TO_DEPLOY:
            src = os.path.join(SRC_DIR, local_name)
            dst = f"{TARGET_DIR}/{remote_name}"
            try:
                sftp.put(src, dst)
                size = os.path.getsize(src)
                log(f"  [OK] {local_name} -> {dst} ({size} bytes)")
            except Exception as e:
                log(f"  [FAIL] 上传 {local_name} 失败: {e}")
        sftp.close()

        # Step 6: 设置权限
        log("\n[Step 6] 设置执行权限...")
        ssh_exec(ssh, f"chmod +x {TARGET_DIR}/mobile_dashboard.py", "chmod")

        # Step 7: 验证 Python 环境
        log("\n[Step 7] 检查 Python 环境...")
        ssh_exec(ssh, "python3 --version 2>&1", "python3 version")
        ssh_exec(ssh, "which python3", "python3 path")

        # Step 8: 检查依赖
        log("\n[Step 8] 检查 Python 依赖...")
        ssh_exec(ssh, "python3 -c 'import pymysql; print(\"pymysql: OK\")' 2>&1 || echo 'pymysql: MISSING'", "pymysql")

        # Step 9: 验证上传文件
        log("\n[Step 9] 验证远程文件...")
        ssh_exec(ssh, f"ls -la {TARGET_DIR}/mobile_dashboard.py", "list file")
        ssh_exec(ssh, f"head -5 {TARGET_DIR}/mobile_dashboard.py", "preview file header")

        # Step 10: 启动 v3 服务
        log("\n[Step 10] 启动 mobile_dashboard v3...")
        ssh_exec(ssh,
            f"cd {TARGET_DIR} && nohup python3 mobile_dashboard.py > /tmp/mobile_dashboard.log 2>&1 &",
            "start dashboard v3")
        time.sleep(3)

        # Step 11: 检查进程
        log("\n[Step 11] 检查进程状态...")
        ssh_exec(ssh,
            "ps aux | grep -E 'mobile_dashboard' | grep -v grep",
            "dashboard process")

        # Step 12: 检查端口
        log("\n[Step 12] 检查端口监听...")
        ssh_exec(ssh, "ss -tlnp 2>/dev/null | grep 5000 || netstat -tlnp 2>/dev/null | grep 5000", "port 5000")

        # Step 13: 检查启动日志
        log("\n[Step 13] 检查启动日志...")
        ssh_exec(ssh, "tail -10 /tmp/mobile_dashboard.log 2>/dev/null || echo '(无日志)'", "dashboard log")

        # Step 14: 测试 API 响应
        log("\n[Step 14] 测试 API 响应...")
        ssh_exec(ssh, "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5000/ 2>/dev/null || echo 'API 无响应'", "HTTP test")

        log("\n" + "=" * 60)
        log("  ✅ 部署完成!")
        log(f"  📱 手机访问: http://{HOST}:5000")
        log("  📋 日志文件: /tmp/mobile_dashboard.log")
        log("=" * 60)

    finally:
        ssh.close()

    # 输出完整日志
    with open(log_file, "r", encoding="utf-8") as f:
        sys.stderr.write(f.read())


if __name__ == "__main__":
    main()
