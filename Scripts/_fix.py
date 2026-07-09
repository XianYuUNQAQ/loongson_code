import paramiko
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

# 检查 videowidget.cpp 中的 snap 相关代码
_, out, _ = ssh.exec_command('grep -n "m_snapCounter\|camera_snap\|imencode\|frameCaptured\|snap" /home/loongson/ElderGuard/videowidget.cpp 2>/dev/null')
print("=== videowidget.cpp snap ===")
print(out.read().decode())

# 检查 videowidget.h 中的 snap 相关代码
_, out, _ = ssh.exec_command('grep -n "m_snapCounter\|snap" /home/loongson/ElderGuard/videowidget.h 2>/dev/null')
print("=== videowidget.h snap ===")
print(out.read().decode())

# 杀掉残留的 ffmpeg
_, out, _ = ssh.exec_command('fuser -k /dev/video0 2>/dev/null; sleep 1; fuser /dev/video0 2>/dev/null || echo "video0 is free"')
print("=== /dev/video0 after kill ===")
print(out.read().decode())

# 重启 ElderGuard（让它独占摄像头）
_, out, _ = ssh.exec_command('pkill -f ElderGuard 2>/dev/null; sleep 2; cd /home/loongson/Desktop/ElderGuard && DISPLAY=:0 nohup ./ElderGuard > /tmp/elderguard/elderguard_qt.log 2>&1 & sleep 4; pgrep -a ElderGuard')
print("=== ElderGuard restart ===")
print(out.read().decode())

# 检查摄像头状态
_, out, _ = ssh.exec_command('fuser /dev/video0 2>/dev/null; ls -la /tmp/camera_snap.jpg 2>/dev/null || echo "no qt snap"')
print("=== camera status ===")
print(out.read().decode())

ssh.close()
