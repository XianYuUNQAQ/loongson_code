#!/usr/bin/env python3
"""部署 mobile_dashboard_v3.py 到龙芯并重启"""
import paramiko, time

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

# 1. 上传 mobile_dashboard_v3.py
print("=== Uploading mobile_dashboard_v3.py ===")
sftp = ssh.open_sftp()
sftp.put(
    'c:/Users/13540/Desktop/codebuddy/mobile_dashboard_v3.py',
    '/home/loongson/Desktop/ElderGuard/mobile_dashboard_v3.py'
)
sftp.chmod('/home/loongson/Desktop/ElderGuard/mobile_dashboard_v3.py', 0o755)
sftp.close()
print("Upload OK")

# 2. 停止旧的 mobile_dashboard
print("=== Stopping old mobile_dashboard ===")
_, out, _ = ssh.exec_command('pkill -f "python3 mobile_dashboard" 2>/dev/null; sleep 1; pgrep -af mobile_dashboard || echo "stopped"')
print(out.read().decode())

# 3. 确保 /tmp/camera_snap.jpg 不存在（清掉 QT 残留）
_, out, _ = ssh.exec_command('rm -f /tmp/camera_snap.jpg /tmp/mobile_camera_snap.jpg; echo "cleaned snaps"')
print(out.read().decode())

# 4. 启动 mobile_dashboard_v3
print("=== Starting mobile_dashboard_v3 ===")
ssh.exec_command('cd /home/loongson/Desktop/ElderGuard && nohup python3 mobile_dashboard_v3.py > /tmp/mobile_dashboard_v3.log 2>&1 &')
time.sleep(3)

# 5. 验证
_, out, _ = ssh.exec_command('pgrep -af mobile_dashboard; echo "---"; ss -tlnp 2>/dev/null | grep 5000; echo "---"; ls -la /tmp/mobile_camera_snap.jpg 2>/dev/null || echo "no mobile snap yet"; ls -la /tmp/camera_snap.jpg 2>/dev/null || echo "no qt snap"')
print(out.read().decode())

# 6. 等摄像头启动
print("=== Waiting for camera (5s) ===")
time.sleep(5)
_, out, _ = ssh.exec_command('ls -la /tmp/mobile_camera_snap.jpg 2>/dev/null || echo "no mobile snap"; ls -la /tmp/camera_snap.jpg 2>/dev/null || echo "no qt snap"')
print(out.read().decode())

# 7. 检查日志
print("=== Log tail ===")
_, out, _ = ssh.exec_command('tail -20 /tmp/mobile_dashboard_v3.log 2>/dev/null || echo "no log"')
print(out.read().decode())

ssh.close()
print("=== DONE ===")
