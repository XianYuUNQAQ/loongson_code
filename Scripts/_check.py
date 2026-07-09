#!/usr/bin/env python3
"""检查龙芯2K3000上的状态"""
import paramiko

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

commands = [
    "echo '=== mobile_dashboard_v3.py ===' && ls -la /home/loongson/Desktop/ElderGuard/mobile_dashboard_v3.py 2>/dev/null || echo 'NOT FOUND'",
    "echo '=== /tmp/mobile_camera_snap.jpg ===' && ls -la /tmp/mobile_camera_snap.jpg 2>/dev/null || echo 'no mobile snap'",
    "echo '=== /tmp/camera_snap.jpg ===' && ls -la /tmp/camera_snap.jpg 2>/dev/null || echo 'no qt snap'",
    "echo '=== pgrep ElderGuard ===' && pgrep -a ElderGuard || echo 'no ElderGuard'",
    "echo '=== pgrep mobile_dashboard ===' && pgrep -af mobile_dashboard || echo 'no mobile_dashboard'",
    "echo '=== ss -tlnp | grep 5000 ===' && ss -tlnp 2>/dev/null | grep 5000 || netstat -tlnp 2>/dev/null | grep 5000 || echo 'port 5000 not listening'",
]

for cmd in commands:
    _, out, err = ssh.exec_command(cmd)
    print(out.read().decode())
    err_text = err.read().decode()
    if err_text:
        print("STDERR:", err_text)

ssh.close()
