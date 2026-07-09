import paramiko, time
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

# 关键检查：Desktop 上的 ElderGuard 是否是最新编译的（不含 snap 代码）
# 检查二进制文件中的 camera_snap 字符串
_, out, _ = ssh.exec_command('strings /home/loongson/Desktop/ElderGuard/ElderGuard | grep -i "camera_snap\|snapCounter\|m_snap"')
print("=== strings in ElderGuard binary (camera_snap) ===")
result = out.read().decode()
print(result if result else "NOT FOUND (good - no snap code in binary)")

# 检查 bin 目录下的编译产物
_, out, _ = ssh.exec_command('ls -la /home/loongson/ElderGuard/bin/ElderGuard')
print("=== bin/ElderGuard ===")
print(out.read().decode())

# 检查是否 ElderGuard 正在运行
_, out, _ = ssh.exec_command('pgrep -a ElderGuard')
print("=== pgrep ElderGuard ===")
r = out.read().decode()
print(r if r else "NOT RUNNING")

# 如果没运行，检查为什么
if not r.strip():
    _, out, _ = ssh.exec_command('tail -30 /tmp/elderguard/elderguard_qt.log 2>/dev/null')
    print("=== elder guard log ===")
    print(out.read().decode())

# 检查 /dev/video0 谁在用
_, out, _ = ssh.exec_command('fuser /dev/video0 2>/dev/null; lsof /dev/video0 2>/dev/null')
print("=== /dev/video0 ===")
print(out.read().decode())

# 删除旧的 camera_snap.jpg，然后等 ElderGuard 重新生成
_, out, _ = ssh.exec_command('rm -f /tmp/camera_snap.jpg; echo "deleted old snap"')
print(out.read().decode())

# 启动 ElderGuard
_, out, _ = ssh.exec_command('cd /home/loongson/Desktop/ElderGuard && DISPLAY=:0 nohup ./ElderGuard > /tmp/elderguard/elderguard_qt.log 2>&1 & sleep 5; pgrep -a ElderGuard')
print("=== After start ===")
print(out.read().decode())

# 等待5秒后检查 camera_snap.jpg
time.sleep(5)
_, out, _ = ssh.exec_command('ls -la /tmp/camera_snap.jpg 2>/dev/null || echo "NO camera_snap.jpg (expected - QT no longer writes it)"')
print("=== camera_snap.jpg after 5s ===")
print(out.read().decode())

# 检查 mobile_dashboard 状态
_, out, _ = ssh.exec_command('pgrep -af mobile_dashboard')
print("=== mobile_dashboard ===")
print(out.read().decode())

# 检查日志
_, out, _ = ssh.exec_command('tail -20 /tmp/mobile_dashboard_v3.log 2>/dev/null')
print("=== mobile_dashboard log ===")
print(out.read().decode())

ssh.close()
