#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ElderGuard YOLOv8n 部署脚本 -> 龙芯2K3000
部署内容: elderguard_qt.py + start_elderguard_yolo.sh
目标: 192.168.1.103 (loongson/loongson)

用法: python deploy_yolo_to_2k3000.py
"""

import paramiko
import os
import time
import sys

HOST = "192.168.1.103"
USER = "loongson"
PASS = "loongson"
PORT = 22

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
YOLO_SRC_DIR = os.path.join(SRC_DIR, "elderguard_qt_yolo")
TARGET_DIR = "/home/loongson/Desktop/elderguard_qt_yolo"

FILES_TO_DEPLOY = [
    ("elderguard_qt_yolo/elderguard_qt.py", "elderguard_qt.py"),
    ("elderguard_qt_yolo/run.bat", "run.bat"),
    ("start_elderguard_yolo.sh", "../start_elderguard_yolo.sh"),
]


def log(msg):
    line = msg + "\n"
    log_file = os.path.join(SRC_DIR, "deploy_yolo.log")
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
    log_file = os.path.join(SRC_DIR, "deploy_yolo.log")
    with open(log_file, "w", encoding="utf-8") as f:
        f.write("=== ElderGuard YOLOv8n Deploy Started ===\n")

    log("=" * 60)
    log("  ElderGuard YOLOv8n 部署 -> 龙芯2K3000")
    log(f"  目标: {USER}@{HOST}:{PORT}")
    log(f"  时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    log("=" * 60)

    # Step 1: 检查本地文件
    log("\n[Step 1] 检查本地文件...")
    missing = []
    for local_rel, _ in FILES_TO_DEPLOY:
        path = os.path.join(SRC_DIR, local_rel)
        if os.path.exists(path):
            log(f"  [OK] {local_rel} ({os.path.getsize(path)} bytes)")
        else:
            log(f"  [MISS] {local_rel} 未找到!")
            missing.append(local_rel)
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
        # Step 3: 创建目标目录
        log("\n[Step 3] 创建目标目录...")
        ssh_exec(ssh, f"mkdir -p {TARGET_DIR}", "mkdir yolo dir")

        # Step 4: 停止旧的 yolo 进程
        log("\n[Step 4] 停止旧的 YOLO 进程...")
        ssh_exec(ssh, "pkill -f 'elderguard_qt.py' 2>/dev/null; sleep 1; echo 'stopped'", "stop yolo")

        # Step 5: SFTP 上传文件
        log("\n[Step 5] 上传文件...")
        sftp = ssh.open_sftp()
        for local_rel, remote_name in FILES_TO_DEPLOY:
            src = os.path.join(SRC_DIR, local_rel)
            if remote_name.startswith("../"):
                # 放到 Desktop 目录
                dst = f"/home/loongson/Desktop/{remote_name[3:]}"
            else:
                dst = f"{TARGET_DIR}/{remote_name}"
            try:
                sftp.put(src, dst)
                size = os.path.getsize(src)
                log(f"  [OK] {local_rel} -> {dst} ({size} bytes)")
            except Exception as e:
                log(f"  [FAIL] 上传 {local_rel} 失败: {e}")
        sftp.close()

        # Step 6: 设置权限
        log("\n[Step 6] 设置执行权限...")
        ssh_exec(ssh, f"chmod +x {TARGET_DIR}/elderguard_qt.py", "chmod py")
        ssh_exec(ssh, "chmod +x /home/loongson/Desktop/start_elderguard_yolo.sh", "chmod sh")

        # Step 7: 检查 Python 环境
        log("\n[Step 7] 检查 Python 环境...")
        ssh_exec(ssh, "python3 --version 2>&1", "python3 version")
        ssh_exec(ssh, "pip3 --version 2>&1 || pip --version 2>&1", "pip version")

        # Step 8: 检查摄像头
        log("\n[Step 8] 检查摄像头...")
        ssh_exec(ssh, "ls -la /dev/video* 2>/dev/null || echo '无摄像头设备'", "camera devices")

        # Step 9: 安装依赖
        log("\n[Step 9] 安装 Python 依赖...")
        ssh_exec(ssh,
            "pip3 install numpy opencv-python PyQt5 ultralytics -i https://pypi.tuna.tsinghua.edu.cn/simple -q 2>&1 | tail -5",
            "pip install deps")

        # Step 10: 验证远程文件
        log("\n[Step 10] 验证远程文件...")
        ssh_exec(ssh, f"ls -la {TARGET_DIR}/", "list yolo dir")
        ssh_exec(ssh, "ls -la /home/loongson/Desktop/start_elderguard_yolo.sh", "list start script")

        # Step 11: 启动 YOLO 应用
        log("\n[Step 11] 启动 YOLOv8n 应用...")
        ssh_exec(ssh,
            "bash /home/loongson/Desktop/start_elderguard_yolo.sh > /tmp/yolo_deploy.log 2>&1 &",
            "start yolo script")
        time.sleep(8)

        # Step 12: 检查进程
        log("\n[Step 12] 检查进程状态...")
        ssh_exec(ssh,
            "ps aux | grep -E 'elderguard_qt' | grep -v grep",
            "yolo process")

        # Step 13: 检查启动日志
        log("\n[Step 13] 检查启动日志...")
        ssh_exec(ssh, "tail -30 /tmp/elderguard/yolo_qt.log 2>/dev/null || echo '(无日志)'", "yolo qt log")
        ssh_exec(ssh, "tail -10 /tmp/yolo_deploy.log 2>/dev/null || echo '(无日志)'", "deploy log")

        log("\n" + "=" * 60)
        log("  ✅ YOLOv8n 部署完成!")
        log(f"  📺 QT 面板: 龙芯显示器 :0")
        log("  📋 日志文件: /tmp/elderguard/yolo_qt.log")
        log("  🔧 启动脚本: /home/loongson/Desktop/start_elderguard_yolo.sh")
        log("  ⚠  注意: 与 start_elderguard.sh 独立运行，互不影响")
        log("=" * 60)

    finally:
        ssh.close()

    # 输出完整日志
    with open(log_file, "r", encoding="utf-8") as f:
        sys.stderr.write(f.read())


if __name__ == "__main__":
    main()
