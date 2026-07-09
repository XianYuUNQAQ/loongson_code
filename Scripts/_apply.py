import paramiko, time

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('192.168.1.103', port=22, username='loongson', password='loongson', timeout=15)

def run_cmd(cmd):
    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=15)
    out = stdout.read().decode(errors='replace')
    err = stderr.read().decode(errors='replace')
    return out, err

SRC = "/home/loongson/ElderGuard/src"

# Check current .cpp around emit frameCaptured
out, _ = run_cmd(f"grep -n 'emit frameCaptured' {SRC}/videowidget.cpp")
print("emit frameCaptured at line:", out.strip())

out, _ = run_cmd(f"sed -n '269,278p' {SRC}/videowidget.cpp")
print("=== lines 269-278 ===")
print(out)

# 用 sed 在 emit frameCaptured(rawImg); 之后插入 snap 代码
# 使用 sed 插入方式
sed_cmd = f"""sed -i '/emit frameCaptured(rawImg);/a\\
\\
    // 轻量 snap: 每3帧写一次 camera_snap.jpg（供手机端查看）\\
    if (++m_snapCounter >= 3) {{\\
        m_snapCounter = 0;\\
        cv::imwrite("/tmp/camera_snap.jpg", frame);\\
    }}' {SRC}/videowidget.cpp"""

out, err = run_cmd(sed_cmd)
print("sed result:", out, err)

# Verify
out, _ = run_cmd(f"sed -n '269,285p' {SRC}/videowidget.cpp")
print("=== lines 269-285 after ===")
print(out)

# Build
print("\n=== Building ===")
out, err = run_cmd(f"cd /home/loongson/ElderGuard && make -j2 2>&1")
print(out[-1500:] if len(out) > 1500 else out)
if err:
    print("STDERR:", err[-500:])

# Deploy
print("\n=== Deploying ===")
run_cmd("pkill -f ElderGuard 2>/dev/null; sleep 1")
out, _ = run_cmd(f"cp -fv /home/loongson/ElderGuard/bin/ElderGuard /home/loongson/Desktop/ElderGuard/ElderGuard")
print(out)

# Check binary
out, _ = run_cmd("ls -la /home/loongson/Desktop/ElderGuard/ElderGuard")
print(out)
out, _ = run_cmd("strings /home/loongson/Desktop/ElderGuard/ElderGuard | grep camera_snap")
print("strings camera_snap:", out if out else "NOT FOUND (still old binary?)")

# Start
print("\n=== Starting ElderGuard ===")
run_cmd("rm -f /tmp/camera_snap.jpg")
run_cmd("cd /home/loongson/Desktop/ElderGuard && DISPLAY=:0 nohup ./ElderGuard > /tmp/elderguard/elderguard_qt.log 2>&1 &")
time.sleep(5)

out, _ = run_cmd("pgrep -a ElderGuard")
print(f"ElderGuard: {out.strip()}")

# Wait for snap
time.sleep(5)
out, _ = run_cmd("ls -la /tmp/camera_snap.jpg 2>/dev/null || echo 'NO SNAP'")
print(f"Snap: {out.strip()}")

# Check port 5000
out, _ = run_cmd("ss -tlnp 2>/dev/null | grep 5000")
print(f"Port 5000: {out.strip() if out else 'NOT LISTENING'}")

ssh.close()
print("\n=== DONE ===")
